"""Immutable M4A manifests and compare-and-swap progress synchronization."""
import hashlib
import json
import uuid
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from . import narrations as n

router=APIRouter(prefix='/offline')

def migrate():
    with n.core().db() as con:
        con.executescript('''
        CREATE TABLE IF NOT EXISTS offline_identity(id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS progress_revisions(
          book_id TEXT NOT NULL,narration_id TEXT NOT NULL,revision INTEGER NOT NULL,
          PRIMARY KEY(book_id,narration_id));
        INSERT OR IGNORE INTO progress_revisions SELECT book_id,narration_id,1 FROM listening_progress;
        CREATE TRIGGER IF NOT EXISTS progress_revision_insert AFTER INSERT ON listening_progress BEGIN
          INSERT INTO progress_revisions VALUES(NEW.book_id,NEW.narration_id,1)
          ON CONFLICT(book_id,narration_id) DO UPDATE SET revision=revision+1;
        END;
        CREATE TRIGGER IF NOT EXISTS progress_revision_update AFTER UPDATE ON listening_progress BEGIN
          INSERT INTO progress_revisions VALUES(NEW.book_id,NEW.narration_id,1)
          ON CONFLICT(book_id,narration_id) DO UPDATE SET revision=revision+1;
        END;
        CREATE TABLE IF NOT EXISTS sync_receipts(
          device_id TEXT NOT NULL,change_id TEXT NOT NULL,payload TEXT NOT NULL,response TEXT NOT NULL,
          PRIMARY KEY(device_id,change_id));
        CREATE TABLE IF NOT EXISTS sync_conflicts(
          id TEXT PRIMARY KEY,book_id TEXT NOT NULL,narration_id TEXT NOT NULL,device_id TEXT NOT NULL,
          local TEXT NOT NULL,remote TEXT NOT NULL,created_at TEXT NOT NULL,resolution TEXT);
        CREATE TABLE IF NOT EXISTS package_checksums(
          export_id TEXT PRIMARY KEY,size INTEGER NOT NULL,mtime INTEGER NOT NULL,md5 TEXT NOT NULL);
        ''')
        if not con.execute('SELECT 1 FROM offline_identity').fetchone():
            con.execute('INSERT INTO offline_identity VALUES(?)',(uuid.uuid4().hex,))

def identity(con):
    return con.execute('SELECT id FROM offline_identity').fetchone()[0]

@router.get('/identity')
def server_identity():
    with n.core().db() as con: return {'server_id':identity(con),'protocol':1}

def timeline(con,nid):
    narration=n.require_narration(con,nid)
    rows=n.items(con,nid)
    if not rows or any(r['status']!='ready' or r['duration']<=0 for r in rows):
        raise HTTPException(409,'La narración no está completa. Termina o reintenta los fragmentos en el Mac.')
    cursor=0.; fragments=[];pages=[]
    for r in rows:
        end=cursor+r['duration']
        fragments.append({'id':r['id'],'page_id':r['page_id'],'page_number':r['page_number'],
                          'logical_key':r['logical_key'],'start':round(cursor,6),'end':round(end,6)})
        if not pages or pages[-1]['page_id']!=r['page_id']:
            pages.append({'page_id':r['page_id'],'page_number':r['page_number'],'start':round(cursor,6),'end':round(end,6)})
        else: pages[-1]['end']=round(end,6)
        cursor=end
    chapters=[]
    for c in con.execute('SELECT * FROM book_chapters WHERE book_id=?',(narration['book_id'],)):
        first=next((p for p in pages if p['page_id']==c['start_page']),None)
        last=next((p for p in pages if p['page_id']==c['end_page']),None)
        if first and last and first['start']<=last['start']:
            chapters.append({'id':c['id'],'title':c['title'],'start':first['start'],'end':last['end'],
                             'first_page':first['page_number'],'last_page':last['page_number']})
    return narration,fragments,pages,sorted(chapters,key=lambda c:c['start']),round(cursor,6)

def progress(con,book,nid):
    narration=n.require_narration(con,nid)
    if narration['book_id']!=book: raise HTTPException(409,'La narración pertenece a otro libro.')
    rev=con.execute('SELECT revision FROM progress_revisions WHERE book_id=? AND narration_id=?',(book,nid)).fetchone()
    row=con.execute('SELECT * FROM listening_progress WHERE book_id=? AND narration_id=?',(book,nid)).fetchone()
    value=None
    if row:
        elapsed=0.
        for r in n.items(con,nid):
            if r['id']==row['fragment_id']:
                value=dict(row,position_seconds=round(elapsed+row['seconds'],6));break
            elapsed+=r['duration']
    return {'book_id':book,'narration_id':nid,'revision':rev[0] if rev else 0,'progress':value}

class PackageRequest(BaseModel):
    narration_id: str|None=None

@router.post('/books/{book}/package')
def package(book: str, body: PackageRequest):
    with n.core().db() as con:
        n.require_book(con,book)
        selected=con.execute('SELECT active_id FROM book_narration WHERE book_id=?',(book,)).fetchone()
        nid=body.narration_id or (selected['active_id'] if selected else None)
        if not nid: raise HTTPException(409,'Genera una narración en el Mac primero.')
        narration=n.require_narration(con,nid)
        if narration['book_id']!=book: raise HTTPException(409,'Narración de otro libro.')
    exported=n.export(nid,n.Range())
    if exported['status']!='ready': return {'status':exported['status'],'export_id':exported['id'],'error':exported.get('error')}
    with n.core().db() as con:
        narration,fragments,pages,chapters,duration=timeline(con,nid)
        bookrow=con.execute('SELECT * FROM books WHERE id=?',(book,)).fetchone()
        path=n.core().ROOT/exported['path'];stat=path.stat()
        cached=con.execute('SELECT * FROM package_checksums WHERE export_id=?',(exported['id'],)).fetchone()
        if cached and cached['size']==stat.st_size and cached['mtime']==stat.st_mtime_ns:
            md5=cached['md5']
        else:
            # Native Expo File.md5 can verify this without loading the M4A into JS RAM.
            with path.open('rb') as file: md5=hashlib.file_digest(file,'md5').hexdigest()
            con.execute('INSERT OR REPLACE INTO package_checksums VALUES(?,?,?,?)',(exported['id'],stat.st_size,stat.st_mtime_ns,md5))
        manifest={'schema_version':1,'server_id':identity(con),'book_id':book,'narration_id':nid,
                  'title':bookrow['title'],'author':bookrow['author'],'duration':duration,
                  'first_page':pages[0]['page_number'],'last_page':pages[-1]['page_number'],
                  'pages':pages,'fragments':fragments,'chapters':chapters,'config':json.loads(narration['config']),
                  'audio':{'export_id':exported['id'],'url':'/files/'+exported['path'],'size':stat.st_size,'md5':md5,'format':'m4a'}}
        manifest['manifest_id']=n.digest(manifest)
        # Durable alongside the M4A; previous downloads retain their own manifest snapshot.
        target=n.core().ROOT/'exports'/f"{manifest['manifest_id']}.json"
        if not target.exists():
            temp=target.with_suffix('.tmp');temp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2));temp.replace(target)
        return {'status':'ready','manifest':manifest,'sync':progress(con,book,nid)}

@router.get('/books/{book}/progress/{nid}')
def read_progress(book: str,nid: str):
    with n.core().db() as con: return progress(con,book,nid)

class SyncInput(BaseModel):
    device_id: str=Field(min_length=1,max_length=100)
    change_id: str=Field(min_length=1,max_length=100)
    base_revision: int=Field(ge=0)
    position_seconds: float=Field(ge=0,allow_inf_nan=False)
    state: Literal['in_progress','finished']
    local_updated_at: str=Field(max_length=100)

def validated_position(con,book,nid,position,state):
    narration,fragments,pages,chapters,duration=timeline(con,nid)
    if narration['book_id']!=book: raise HTTPException(409,'Narración de otro libro.')
    if position>duration+.1: raise HTTPException(422,'La posición supera la duración de esta narración.')
    position=min(position,duration)
    if state=='finished' and position<duration-.3: raise HTTPException(422,'El libro todavía no llegó al final.')
    fragment=next((f for f in fragments if position<f['end']),fragments[-1])
    return fragment,position-fragment['start']

def write_progress(con,book,nid,position,state):
    fragment,seconds=validated_position(con,book,nid,position,state)
    con.execute('''INSERT INTO listening_progress VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(book_id,narration_id)
      DO UPDATE SET fragment_id=excluded.fragment_id,page_id=excluded.page_id,page_number=excluded.page_number,
      seconds=excluded.seconds,status=excluded.status,updated_at=excluded.updated_at''',
      (book,nid,fragment['id'],fragment['page_id'],fragment['page_number'],seconds,state,n.stamp()))
    # A web tab holding a pre-sync session must not undo this update with its next timer.
    active=con.execute('SELECT active_id FROM book_narration WHERE book_id=?',(book,)).fetchone()
    if active and active['active_id']==nid: con.execute('DELETE FROM listening_sessions WHERE book_id=?',(book,))

def receipt(con,device,change,payload):
    old=con.execute('SELECT * FROM sync_receipts WHERE device_id=? AND change_id=?',(device,change)).fetchone()
    if old:
        if old['payload']!=payload: raise HTTPException(409,'Este identificador de cambio ya se usó con otros datos.')
        return json.loads(old['response'])

def remember(con,device,change,payload,result):
    con.execute('INSERT INTO sync_receipts VALUES(?,?,?,?)',(device,change,payload,json.dumps(result)))
    return result

@router.post('/books/{book}/progress/{nid}')
def sync(book: str,nid: str,body: SyncInput):
    payload=json.dumps([book,nid,body.model_dump()],sort_keys=True)
    with n.core().db() as con:
        # Serialize with both web writes and other devices. Never compare client clocks.
        con.execute('BEGIN IMMEDIATE')
        old=receipt(con,body.device_id,body.change_id,payload)
        if old: return old
        validated_position(con,book,nid,body.position_seconds,body.state)
        remote=progress(con,book,nid)
        if body.base_revision!=remote['revision']:
            cid=uuid.uuid4().hex
            local=body.model_dump()
            con.execute('INSERT INTO sync_conflicts VALUES(?,?,?,?,?,?,?,NULL)',
                        (cid,book,nid,body.device_id,json.dumps(local),json.dumps(remote),n.stamp()))
            result={'status':'conflict','conflict_id':cid,'local':local,'remote':remote}
        else:
            write_progress(con,book,nid,body.position_seconds,body.state)
            result={'status':'accepted','remote':progress(con,book,nid)}
        return remember(con,body.device_id,body.change_id,payload,result)

class ResolveInput(BaseModel):
    device_id: str=Field(min_length=1,max_length=100)
    change_id: str=Field(min_length=1,max_length=100)
    expected_revision: int=Field(ge=0)
    choice: Literal['local','remote']

@router.post('/conflicts/{cid}/resolve')
def resolve(cid: str,body: ResolveInput):
    payload=json.dumps(['resolve',cid,body.model_dump()],sort_keys=True)
    with n.core().db() as con:
        con.execute('BEGIN IMMEDIATE')
        old=receipt(con,body.device_id,body.change_id,payload)
        if old:return old
        conflict=con.execute('SELECT * FROM sync_conflicts WHERE id=?',(cid,)).fetchone()
        if not conflict or conflict['device_id']!=body.device_id: raise HTTPException(404,'Conflicto no encontrado.')
        if conflict['resolution']: raise HTTPException(409,'Este conflicto ya fue resuelto. Sincroniza de nuevo.')
        remote=progress(con,conflict['book_id'],conflict['narration_id'])
        if remote['revision']!=body.expected_revision:
            # Preserve the stored originals; client must refresh the current remote position.
            return {'status':'conflict','conflict_id':cid,'local':json.loads(conflict['local']),'remote':remote}
        if body.choice=='local':
            local=json.loads(conflict['local'])
            write_progress(con,conflict['book_id'],conflict['narration_id'],local['position_seconds'],local['state'])
        result={'status':'accepted','remote':progress(con,conflict['book_id'],conflict['narration_id'])}
        con.execute('UPDATE sync_conflicts SET resolution=? WHERE id=?',(json.dumps({'choice':body.choice,'at':n.stamp(),'result':result}),cid))
        return remember(con,body.device_id,body.change_id,payload,result)
