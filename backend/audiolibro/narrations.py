"""Additive SQLite narration manifests and precise, fenced listening progress."""
import hashlib
import json
import os
import sqlite3
import subprocess
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator
from .tts.providers import PAULINA, VOICES
from .tts.text import passages
from .voice_lab import BACKEND, MODEL, PYTHON, catalog

router = APIRouter()
VERSION = 'book-pcm-1'
DEFAULT = {'engine':'kokoro','voice':'ef_dora','speed':1.05}

def core():
    from . import main
    return main

def stamp():
    return datetime.now(timezone.utc).isoformat()

def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def backup(root):
    source=root/'library.sqlite3'
    target=root/'library.before-narrations.sqlite3'
    if source.exists() and not target.exists():
        with sqlite3.connect(source) as src, sqlite3.connect(target) as dest:
            src.backup(dest)

def migrate():
    with core().db() as con:
        con.executescript('''
        CREATE TABLE IF NOT EXISTS narration_schema(version INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS narrations(
          id TEXT PRIMARY KEY, book_id TEXT NOT NULL, config TEXT NOT NULL,
          snapshot TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS narrations_book ON narrations(book_id);
        CREATE TABLE IF NOT EXISTS audio_clips(
          id TEXT PRIMARY KEY, path TEXT NOT NULL, duration REAL NOT NULL DEFAULT 0,
          status TEXT NOT NULL, error TEXT, config TEXT NOT NULL, metrics TEXT);
        CREATE TABLE IF NOT EXISTS narration_items(
          id TEXT PRIMARY KEY, narration_id TEXT NOT NULL, page_id TEXT NOT NULL,
          page_number INTEGER NOT NULL, ordinal INTEGER NOT NULL, logical_key TEXT NOT NULL,
          text TEXT NOT NULL, pause REAL NOT NULL, clip_id TEXT NOT NULL, position INTEGER NOT NULL,
          UNIQUE(narration_id,position));
        CREATE INDEX IF NOT EXISTS items_narration ON narration_items(narration_id,position);
        CREATE TABLE IF NOT EXISTS book_narration(
          book_id TEXT PRIMARY KEY, active_id TEXT NOT NULL, settings TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS listening_progress(
          book_id TEXT NOT NULL, narration_id TEXT NOT NULL, fragment_id TEXT NOT NULL,
          page_id TEXT NOT NULL, page_number INTEGER NOT NULL, seconds REAL NOT NULL,
          status TEXT NOT NULL, updated_at TEXT NOT NULL,
          PRIMARY KEY(book_id,narration_id));
        CREATE TABLE IF NOT EXISTS listening_sessions(
          book_id TEXT PRIMARY KEY, token TEXT NOT NULL, last_seq INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS book_chapters(
          id TEXT PRIMARY KEY, book_id TEXT NOT NULL, title TEXT NOT NULL,
          start_page TEXT NOT NULL, end_page TEXT NOT NULL);
        INSERT OR IGNORE INTO narration_schema VALUES(1);
        ''')
        con.execute("UPDATE audio_clips SET status='error',error='Generación interrumpida. Reintenta los fragmentos pendientes.' WHERE status IN ('queued','processing')")
        for book in con.execute('SELECT id FROM books').fetchall():
            adopt_legacy(con,book['id'])

def require_book(con,book):
    if not con.execute('SELECT id FROM books WHERE id=?',(book,)).fetchone():
        raise HTTPException(404,'Libro no encontrado')

def source_pages(con,book):
    return [dict(r) for r in con.execute('SELECT * FROM pages WHERE book_id=? ORDER BY position',(book,))]

def snapshot(pages):
    return digest([(p['id'],p['position'],p['text'],bool(p['approved'])) for p in pages])

def items(con,nid):
    return [dict(r) for r in con.execute('''SELECT i.*,c.path,c.duration,c.status,c.error
      FROM narration_items i JOIN audio_clips c ON c.id=i.clip_id
      WHERE narration_id=? ORDER BY position''',(nid,))]

def require_narration(con,nid):
    row=con.execute('SELECT * FROM narrations WHERE id=?',(nid,)).fetchone()
    if not row: raise HTTPException(404,'Narración no encontrada')
    return dict(row)

def adopt_legacy(con,book):
    if con.execute('SELECT 1 FROM book_narration WHERE book_id=?',(book,)).fetchone(): return
    pages=source_pages(con,book)
    old=[(p,path,index) for p in pages for index,path in enumerate(json.loads(p['audio']))]
    if not old: return
    nid=digest(['legacy',book,[(p['id'],path) for p,path,_ in old]])
    cfg=json.dumps({'engine':'legacy','voice':'Voz anterior (sin metadatos)','speed':None})
    con.execute('INSERT OR IGNORE INTO narrations VALUES(?,?,?,?,?)',(nid,book,cfg,snapshot(pages),stamp()))
    for position,(p,path,ordinal) in enumerate(old):
        cid=digest(['legacy',path]); fid=digest([nid,position])
        duration=0; status='error'; error='Archivo antiguo no disponible o WAV inválido.'
        try:
            with wave.open(str(core().ROOT/path)) as wav: duration=wav.getnframes()/wav.getframerate()
            if duration>0: status='ready';error=None
        except (OSError,wave.Error,EOFError): pass
        con.execute('INSERT OR IGNORE INTO audio_clips(id,path,duration,status,error,config) VALUES(?,?,?,?,?,?)',
                    (cid,path,duration,status,error,cfg))
        con.execute('INSERT OR IGNORE INTO narration_items VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (fid,nid,p['id'],p['position'],ordinal,digest([p['id'],'legacy',ordinal]),'',0,cid,position))
    con.execute('INSERT OR IGNORE INTO book_narration VALUES(?,?,?)',(book,nid,json.dumps(DEFAULT)))

class Settings(BaseModel):
    engine: Literal['kokoro','macos']='kokoro'
    voice: str='ef_dora'
    speed: float=Field(default=1.05,ge=.85,le=1.15,allow_inf_nan=False)
    @model_validator(mode='after')
    def valid(self):
        if self.voice not in (VOICES if self.engine=='kokoro' else [PAULINA]):
            raise ValueError('La voz no pertenece al motor seleccionado.')
        return self

def configuration(body):
    config=body.model_dump()
    config['pipeline_version']=VERSION
    if body.engine=='kokoro':
        try: config['model_revision']=json.loads((MODEL/'revision.json').read_text())
        except FileNotFoundError: raise HTTPException(409,'Falta instalar Kokoro. Consulta VOCES.md.')
    return config

def mark_missing(con,rows):
    for r in rows:
        if r['status']=='ready' and not (core().ROOT/r['path']).is_file():
            con.execute("UPDATE audio_clips SET status='error',error='Falta el archivo. Reintenta este fragmento.' WHERE id=?",(r['clip_id'],))

def view(con,nid):
    narration=require_narration(con,nid)
    rows=items(con,nid);mark_missing(con,rows);rows=items(con,nid)
    ready=sum(r['status']=='ready' for r in rows)
    status=('ready' if rows and ready==len(rows) else 'processing' if any(r['status'] in ('queued','processing') for r in rows)
            else 'error' if any(r['status']=='error' for r in rows) else 'pending')
    current_pages=source_pages(con,narration['book_id'])
    current=narration['snapshot']==snapshot(current_pages)
    covered={r['page_id'] for r in rows}
    complete_pages=all(p['id'] in covered for p in current_pages)
    if status=='ready' and not complete_pages and json.loads(narration['config'])['engine']=='legacy':
        status='partial'
    for r in rows: r['url']='/files/'+r['path'] if r['status']=='ready' else None
    return {**narration,'config':json.loads(narration['config']),'items':rows,'status':status,
            'ready_count':ready,'total_count':len(rows),'is_current':current,
            'duration':sum(r['duration'] for r in rows) if status=='ready' else None}

@router.post('/books/{book}/narrations')
def generate(book: str, body: Settings):
    config=configuration(body)
    chosen=next(e for e in catalog()['engines'] if e['id']==body.engine)
    if not chosen['available']: raise HTTPException(409,chosen['message'])
    with core().db() as con:
        require_book(con,book)
        pages=source_pages(con,book)
        if not pages or any(not p['approved'] or not p['text'].strip() or p['status']=='processing' for p in pages):
            raise HTTPException(409,'Revisa y aprueba todas las páginas antes de generar la narración.')
        nid=digest([book,snapshot(pages),config])
        con.execute('INSERT OR IGNORE INTO narrations VALUES(?,?,?,?,?)',
                    (nid,book,json.dumps(config),snapshot(pages),stamp()))
        if not con.execute('SELECT 1 FROM narration_items WHERE narration_id=?',(nid,)).fetchone():
            position=0
            for page in pages:
                occurrences={}
                try: parts=passages(page['text'])
                except ValueError as exc: raise HTTPException(422,str(exc))
                for ordinal,part in enumerate(parts):
                    occurrence=occurrences.get(part.text,0);occurrences[part.text]=occurrence+1
                    logical=digest([page['id'],part.text,occurrence])
                    pause=part.pause if page!=pages[-1] or ordinal!=len(parts)-1 else 0
                    cid=digest([logical,config,pause]);fid=digest([nid,position])
                    con.execute('INSERT OR IGNORE INTO audio_clips(id,path,status,config) VALUES(?,?,?,?)',
                                (cid,f'audio/narrations/{cid}.wav','pending',json.dumps(config)))
                    con.execute('INSERT INTO narration_items VALUES(?,?,?,?,?,?,?,?,?,?)',
                                (fid,nid,page['id'],page['position'],ordinal,logical,part.text,pause,cid,position))
                    position+=1
        con.execute('INSERT INTO book_narration VALUES(?,?,?) ON CONFLICT(book_id) DO UPDATE SET active_id=excluded.active_id,settings=excluded.settings',
                    (book,nid,json.dumps(body.model_dump())))
        # Changing narration fences an old player immediately; its previous progress remains.
        con.execute('DELETE FROM listening_sessions WHERE book_id=?',(book,))
        queued=queue_missing(con,nid)
    if queued: core().POOL.submit(generate_work,nid,queued)
    with core().db() as con: return view(con,nid)

def queue_missing(con,nid,only=None):
    rows=items(con,nid);mark_missing(con,rows);rows=items(con,nid)
    queued=[]
    for r in rows:
        if (only is None or r['id']==only) and r['status'] in ('pending','error'):
            con.execute("UPDATE audio_clips SET status='queued',error=NULL WHERE id=?",(r['clip_id'],))
            queued.append(r['clip_id'])
    return queued

def generate_work(nid,clip_ids):
    # Reuse one model for up to 80 short fragments, then exit to release Metal memory.
    for start in range(0,len(clip_ids),80):
        batch=clip_ids[start:start+80]
        folder=core().ROOT/'jobs'/uuid.uuid4().hex;folder.mkdir(parents=True)
        with core().db() as con:
            n=require_narration(con,nid);cfg=json.loads(n['config'])
            rows=[r for r in items(con,nid) if r['clip_id'] in batch]
            con.executemany("UPDATE audio_clips SET status='processing' WHERE id=? AND status='queued'",[(cid,) for cid in batch])
        request={'config':dict(cfg,model_path=str(MODEL)),
                 'clips':[dict(id=r['clip_id'],text=r['text'],pause=r['pause'],path=r['path']) for r in rows]}
        (folder/'request.json').write_text(json.dumps(request))
        error=None
        try:
            env=dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HOME=str(BACKEND/'models'/'.hf'),TMPDIR=str(folder))
            with (folder/'generation.log').open('w') as log:
                result=subprocess.run([str(PYTHON),'-m','audiolibro.tts.book_worker',str(core().ROOT),str(folder/'request.json')],
                                      cwd=BACKEND,env=env,stdout=log,stderr=log,timeout=1800)
            if result.returncode: error=(folder/'generation.log').read_text(errors='replace')[-1500:]
        except Exception as exc: error=str(exc)
        with core().db() as con:
            con.executemany("UPDATE audio_clips SET status='error',error=? WHERE id=? AND status IN ('queued','processing')",
                            [(error or 'El trabajador no completó el fragmento. Reintenta.',cid) for cid in batch])

@router.get('/narrations/{nid}')
def narration(nid: str):
    with core().db() as con: return view(con,nid)

@router.post('/narrations/{nid}/retry')
def retry(nid: str, fragment_id: str|None=None):
    with core().db() as con:
        n=require_narration(con,nid)
        if json.loads(n['config'])['engine']=='legacy': raise HTTPException(409,'Para reemplazar un archivo antiguo, genera una nueva narración.')
        if fragment_id and not any(r['id']==fragment_id for r in items(con,nid)): raise HTTPException(404,'Fragmento no encontrado')
        queued=queue_missing(con,nid,fragment_id)
    if queued: core().POOL.submit(generate_work,nid,queued)
    return {'queued':len(queued)}

class Activation(BaseModel):
    narration_id: str

@router.put('/books/{book}/narration')
def activate(book: str, body: Activation):
    with core().db() as con:
        n=require_narration(con,body.narration_id)
        if n['book_id']!=book: raise HTTPException(409,'La narración pertenece a otro libro.')
        con.execute('UPDATE book_narration SET active_id=? WHERE book_id=?',(body.narration_id,book))
        con.execute('DELETE FROM listening_sessions WHERE book_id=?',(book,))
    return {'ok':True}

def saved_progress(con,book,n):
    exact=con.execute('SELECT * FROM listening_progress WHERE book_id=? AND narration_id=?',(book,n['id'])).fetchone()
    if exact: return dict(exact, restored=False)
    previous=con.execute('SELECT * FROM listening_progress WHERE book_id=? ORDER BY updated_at DESC LIMIT 1',(book,)).fetchone()
    if not previous: return None
    old=con.execute('SELECT * FROM narration_items WHERE id=?',(previous['fragment_id'],)).fetchone()
    if not old: return None
    match=next((i for i in n['items'] if i['logical_key']==old['logical_key']),None)
    if not match:
        candidates=[i for i in n['items'] if i['page_id']==old['page_id']]
        if candidates: match=min(candidates,key=lambda i:abs(i['ordinal']-old['ordinal']))
    if not match: return None
    same_audio=match['clip_id']==old['clip_id']
    return dict(previous,narration_id=n['id'],fragment_id=match['id'],page_id=match['page_id'],page_number=match['page_number'],
                seconds=previous['seconds'] if same_audio else 0,status='in_progress',restored=True,
                restoration='Mismo fragmento y audio conservado.' if same_audio else 'La voz o el texto cambió. Retomamos desde el inicio del fragmento correspondiente.')

def summary(con,book,n):
    progress=saved_progress(con,book,n) if n else None
    state=progress['status'] if progress else 'not_started'
    if state=='finished' and n and (not n['is_current'] or n['status']!='ready'): state='in_progress'
    percent=None
    if n and n['status']=='ready' and n['is_current'] and n['duration']:
        elapsed=0
        if progress:
            for r in n['items']:
                if r['id']==progress['fragment_id']:
                    elapsed+=min(progress['seconds'],r['duration']);break
                elapsed+=r['duration']
        percent=round(100*elapsed/n['duration'],1)
    return {'state':state,'page_number':progress['page_number'] if progress else None,'percent':percent,
            'updated_at':progress['updated_at'] if progress else None,'progress':progress}

@router.get('/reading/books')
def library():
    with core().db() as con:
        output=[]
        for row in con.execute('SELECT * FROM books ORDER BY rowid DESC').fetchall():
            book=dict(row);adopt_legacy(con,book['id'])
            active=con.execute('SELECT * FROM book_narration WHERE book_id=?',(book['id'],)).fetchone()
            n=view(con,active['active_id']) if active else None
            output.append(dict(book, listening=summary(con,book['id'],n),
                               narration_status=n['status'] if n else None,
                               page_count=con.execute('SELECT COUNT(*) FROM pages WHERE book_id=?',(book['id'],)).fetchone()[0]))
        return output

@router.get('/books/{book}/reading')
def reading(book: str):
    with core().db() as con:
        require_book(con,book);adopt_legacy(con,book)
        active=con.execute('SELECT * FROM book_narration WHERE book_id=?',(book,)).fetchone()
        n=view(con,active['active_id']) if active else None
        versions=[dict(r,config=json.loads(r['config'])) for r in con.execute('SELECT id,config,created_at FROM narrations WHERE book_id=? ORDER BY created_at DESC',(book,))]
        return {'narration':n,'settings':json.loads(active['settings']) if active else DEFAULT,
                'listening':summary(con,book,n),'versions':versions}

@router.get('/books/{book}/progress')
def get_progress(book: str, narration_id: str|None=None):
    with core().db() as con:
        require_book(con,book)
        if narration_id:
            n=view(con,narration_id)
            if n['book_id']!=book: raise HTTPException(409,'Narración de otro libro.')
        else:
            active=con.execute('SELECT active_id FROM book_narration WHERE book_id=?',(book,)).fetchone()
            n=view(con,active['active_id']) if active else None
        return summary(con,book,n)

@router.post('/books/{book}/listening-session')
def session(book: str, body: Activation):
    with core().db() as con:
        active=con.execute('SELECT active_id FROM book_narration WHERE book_id=?',(book,)).fetchone()
        if not active or active['active_id']!=body.narration_id: raise HTTPException(409,'La narración activa cambió. Recarga el libro.')
        token=uuid.uuid4().hex
        con.execute('INSERT INTO listening_sessions VALUES(?,?,0) ON CONFLICT(book_id) DO UPDATE SET token=excluded.token,last_seq=0',(book,token))
        return {'token':token,'progress':saved_progress(con,book,view(con,body.narration_id))}

class Progress(BaseModel):
    narration_id: str
    fragment_id: str
    seconds: float=Field(ge=0,allow_inf_nan=False)
    status: Literal['in_progress','finished']='in_progress'
    token: str
    sequence: int=Field(ge=1)

@router.post('/books/{book}/progress')
@router.put('/books/{book}/progress')
def update_progress(book: str, body: Progress):
    with core().db() as con:
        sess=con.execute('SELECT * FROM listening_sessions WHERE book_id=?',(book,)).fetchone()
        if not sess or sess['token']!=body.token: raise HTTPException(409,'Otra sesión o narración tomó el control. Vuelve a abrir el reproductor.')
        if body.sequence<=sess['last_seq']: return {'accepted':False,'reason':'stale_sequence'}
        n=require_narration(con,body.narration_id)
        if n['book_id']!=book: raise HTTPException(409,'Narración de otro libro.')
        active=con.execute('SELECT active_id FROM book_narration WHERE book_id=?',(book,)).fetchone()
        if active['active_id']!=body.narration_id: raise HTTPException(409,'La narración activa cambió.')
        rows=items(con,body.narration_id)
        fragment=next((r for r in rows if r['id']==body.fragment_id),None)
        if not fragment or fragment['status']!='ready': raise HTTPException(422,'El fragmento no está disponible.')
        if body.seconds>fragment['duration']+.5: raise HTTPException(422,'La posición supera la duración del fragmento.')
        seconds=min(body.seconds,fragment['duration'])
        if body.status=='finished' and (set(r['page_id'] for r in rows)!=set(p['id'] for p in source_pages(con,book)) or fragment['id']!=rows[-1]['id'] or seconds<fragment['duration']-.3 or
                any(r['status']!='ready' for r in rows) or n['snapshot']!=snapshot(source_pages(con,book))):
            raise HTTPException(409,'Solo se termina un libro al alcanzar el último fragmento de una narración completa.')
        con.execute('UPDATE listening_sessions SET last_seq=? WHERE book_id=?',(body.sequence,book))
        old=con.execute('SELECT * FROM listening_progress WHERE book_id=? AND narration_id=?',(book,body.narration_id)).fetchone()
        if old and old['fragment_id']==body.fragment_id and abs(old['seconds']-seconds)<.02 and old['status']==body.status:
            return {'accepted':True,'unchanged':True}
        con.execute('''INSERT INTO listening_progress VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(book_id,narration_id)
          DO UPDATE SET fragment_id=excluded.fragment_id,page_id=excluded.page_id,page_number=excluded.page_number,
          seconds=excluded.seconds,status=excluded.status,updated_at=excluded.updated_at''',
          (book,body.narration_id,body.fragment_id,fragment['page_id'],fragment['page_number'],seconds,body.status,stamp()))
    return {'accepted':True}

class Range(BaseModel):
    first: int|None=Field(default=None,ge=1)
    last: int|None=Field(default=None,ge=1)

@router.post('/narrations/{nid}/export')
def export(nid: str, body: Range):
    with core().db() as con:
        n=view(con,nid)
        if (body.first is None)!=(body.last is None): raise HTTPException(422,'Indica inicio y fin del rango.')
        rows=n['items']
        if body.first is None and n['status']!='ready': raise HTTPException(409,'La narración completa todavía no está lista.')
        if body.first is not None:
            if body.first>body.last or body.last>max((r['page_number'] for r in rows),default=0): raise HTTPException(422,'Rango inválido.')
            rows=[r for r in rows if body.first<=r['page_number']<=body.last]
        if not rows or any(r['status']!='ready' for r in rows): raise HTTPException(409,'Espera a que estén listos todos los fragmentos del rango.')
        eid=digest(['narration-export',nid,[r['clip_id'] for r in rows]])
        old=con.execute('SELECT * FROM exports WHERE id=?',(eid,)).fetchone()
        if old and (old['status']=='processing' or (old['status']=='ready' and (core().ROOT/old['path']).exists())): return dict(old)
        con.execute("INSERT OR REPLACE INTO exports(id,book_id,status,path) VALUES(?,?,'processing',?)",(eid,n['book_id'],f'exports/{eid}.m4a'))
        result=dict(con.execute('SELECT * FROM exports WHERE id=?',(eid,)).fetchone())
    core().POOL.submit(core().export_work,eid,[r['path'] for r in rows])
    return result

class Chapter(BaseModel):
    title: str=Field(min_length=1,max_length=200)
    start_page: str
    end_page: str

@router.get('/books/{book}/chapters')
def chapters(book: str):
    with core().db() as con:
        require_book(con,book)
        return [dict(r) for r in con.execute('SELECT * FROM book_chapters WHERE book_id=?',(book,))]

@router.post('/books/{book}/chapters')
def chapter(book: str, body: Chapter):
    with core().db() as con:
        pages=source_pages(con,book); positions={p['id']:p['position'] for p in pages}
        if not body.title.strip() or body.start_page not in positions or body.end_page not in positions or positions[body.start_page]>positions[body.end_page]:
            raise HTTPException(422,'Título o rango del capítulo inválido.')
        cid=uuid.uuid4().hex
        con.execute('INSERT INTO book_chapters VALUES(?,?,?,?,?)',(cid,book,body.title.strip(),body.start_page,body.end_page))
    return {'id':cid}
