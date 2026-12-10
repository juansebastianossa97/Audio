import hashlib
import json
import os
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from PIL import Image, ImageOps, UnidentifiedImageError
from .engines import MacSpeech, chunks, recognize
from . import pdf
from .export import combine

ROOT = Path(os.getenv('AUDIOLIBRO_DATA', Path(__file__).resolve().parents[1] / 'data')).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
POOL = ThreadPoolExecutor(max_workers=1)
LOCK = threading.RLock()
VOICE = MacSpeech()

@contextmanager
def db():
    with LOCK:
        con = sqlite3.connect(ROOT / 'library.sqlite3')
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        try:
            yield con
            con.commit()
        finally:
            con.close()


def initialize():
    from . import narrations
    narrations.backup(ROOT)
    with db() as con:
        con.executescript('''
        CREATE TABLE IF NOT EXISTS exports(
          id TEXT PRIMARY KEY, book_id TEXT NOT NULL, status TEXT NOT NULL,
          path TEXT NOT NULL, error TEXT, size INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS books(id TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS pages(
          id TEXT PRIMARY KEY, book_id TEXT NOT NULL REFERENCES books(id), position INTEGER NOT NULL,
          image TEXT NOT NULL, source TEXT NOT NULL, side TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
          approved INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'pending',
          error TEXT, audio TEXT NOT NULL DEFAULT '[]');
        ''')
        con.execute("UPDATE exports SET status='error',error='Exportación interrumpida. Vuelve a preparar el archivo.' WHERE status='processing'")
        columns = {r[1] for r in con.execute('PRAGMA table_info(pages)')}
        if 'pdf_page' not in columns:
            con.execute('ALTER TABLE pages ADD COLUMN pdf_page INTEGER')
        con.execute("UPDATE pages SET status='error', error='Trabajo interrumpido al reiniciar. Reintenta esta página.' WHERE status='processing'")

    narrations.migrate()
    from .offline import migrate as migrate_offline
    migrate_offline()

@asynccontextmanager
async def lifespan(app):
    initialize()
    yield

app = FastAPI(title='AudioLibro local', lifespan=lifespan)
for directory in ('images', 'audio', 'exports'):
    (ROOT / directory).mkdir(exist_ok=True)
    app.mount(f'/files/{directory}', StaticFiles(directory=ROOT / directory), name=directory)

class BookInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    author: str = Field(default='', max_length=200)

class TextInput(BaseModel):
    text: str = Field(max_length=100000)
    approved: bool = False

class IDs(BaseModel):
    ids: list[str]


def page(con, id):
    row = con.execute('SELECT * FROM pages WHERE id=?', (id,)).fetchone()
    if not row:
        raise HTTPException(404, 'Página no encontrada')
    return dict(row)


def idle(row):
    if row['status'] == 'processing':
        raise HTTPException(409, 'La página se está procesando')


def serialize(row):
    result = dict(row)
    result['audio'] = json.loads(result['audio'])
    return result

@app.get('/health')
def health():
    import shutil
    import pytesseract
    try:
        spanish = 'spa' in pytesseract.get_languages()
    except Exception:
        spanish = False
    return {'ok': True, 'ocr_spanish': spanish, 'say': bool(shutil.which('say'))}

@app.get('/books')
def books():
    with db() as con:
        return [dict(r) for r in con.execute('SELECT * FROM books ORDER BY rowid DESC')]

@app.post('/books')
def create_book(body: BookInput):
    if not body.title.strip():
        raise HTTPException(422, 'Escribe un título')
    id = uuid.uuid4().hex
    with db() as con:
        con.execute('INSERT INTO books VALUES(?,?,?)', (id, body.title.strip(), body.author.strip()))
    return {'id': id, **body.model_dump()}

@app.get('/books/{id}/pages')
def pages(id: str):
    with db() as con:
        return [serialize(r) for r in con.execute('SELECT * FROM pages WHERE book_id=? ORDER BY position', (id,))]

@app.post('/books/{id}/pages')
def upload(id: str, file: UploadFile = File(...), split: bool = Form(False), capture_id: str = Form(...)):
    # Persistent idempotency key: retrying an interrupted upload cannot duplicate pages.
    try:
        uuid.UUID(capture_id)
    except ValueError:
        raise HTTPException(422, 'Identificador de captura inválido')
    with db() as con:
        if not con.execute('SELECT id FROM books WHERE id=?', (id,)).fetchone():
            raise HTTPException(404, 'Libro no encontrado')
        existing = con.execute('SELECT * FROM pages WHERE book_id=? AND source=? ORDER BY position', (id, capture_id)).fetchall()
        if existing:
            return [serialize(r) for r in existing]
        data = file.file.read(20 * 1024 * 1024 + 1)
        if len(data) > 20 * 1024 * 1024:
            raise HTTPException(413, 'La imagen supera 20 MB')
        import io
        try:
            image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert('RGB')
            image.load()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            raise HTTPException(422, 'Imagen no válida; utiliza JPEG o PNG')
        (ROOT / 'images').mkdir(exist_ok=True)
        image.save(ROOT / 'images' / f'{capture_id}.jpg', quality=95)
        count = 2 if split else 1
        position = con.execute('SELECT COALESCE(MAX(position),0) FROM pages WHERE book_id=?', (id,)).fetchone()[0]
        added = []
        for index in range(count):
            pid = uuid.uuid4().hex
            part = image.crop((index * image.width // 2, 0, (index + 1) * image.width // 2, image.height)) if split else image
            path = f'images/{pid}.jpg'
            part.save(ROOT / path, quality=95)
            con.execute('INSERT INTO pages(id,book_id,position,image,source,side) VALUES(?,?,?,?,?,?)',
                        (pid, id, position + index + 1, path, capture_id, ['izquierda', 'derecha'][index] if split else 'única'))
            added.append(serialize(page(con, pid)))
        return added

@app.post('/books/{id}/pdf')
def upload_pdf(id: str, file: UploadFile = File(...)):
    data = file.file.read(pdf.MAX_BYTES + 1)
    if len(data) > pdf.MAX_BYTES:
        raise HTTPException(413, 'El PDF supera 50 MB.')
    try:
        count = pdf.inspect(data)
    except Exception as exc:
        raise HTTPException(422, f'No se pudo abrir el PDF: {exc}')
    source = 'pdf-' + hashlib.sha256(data).hexdigest()
    queued = []
    with db() as con:
        if not con.execute('SELECT id FROM books WHERE id=?', (id,)).fetchone():
            raise HTTPException(404, 'Libro no encontrado')
        existing = con.execute('SELECT * FROM pages WHERE book_id=? AND source=? ORDER BY position', (id, source)).fetchall()
        if existing:
            return [serialize(r) for r in existing]
        (ROOT / 'pdfs').mkdir(exist_ok=True)
        (ROOT / 'images').mkdir(exist_ok=True)
        (ROOT / 'pdfs' / f'{source}.pdf').write_bytes(data)
        position = con.execute('SELECT COALESCE(MAX(position),0) FROM pages WHERE book_id=?', (id,)).fetchone()[0]
        for index in range(count):
            pid = uuid.uuid4().hex
            con.execute("INSERT INTO pages(id,book_id,position,image,source,side,status,pdf_page) VALUES(?,?,?,?,?,?,?,?)",
                        (pid, id, position + index + 1, '', source, f'PDF · página {index + 1}', 'processing', index))
            queued.append(pid)
        result = [serialize(page(con, pid)) for pid in queued]
    for pid in queued:
        POOL.submit(work, pid, 'pdf')
    return result

@app.put('/books/{id}/order')
def reorder(id: str, body: IDs):
    with db() as con:
        current = [r[0] for r in con.execute('SELECT id FROM pages WHERE book_id=?', (id,))]
        if len(body.ids) != len(current) or set(body.ids) != set(current):
            raise HTTPException(409, 'Recarga las páginas antes de reordenar')
        for index, pid in enumerate(body.ids):
            con.execute('UPDATE pages SET position=? WHERE id=?', (index + 1, pid))
    return {'ok': True}

@app.delete('/pages/{id}')
def delete_page(id: str):
    with db() as con:
        row = page(con, id)
        idle(row)
        con.execute('DELETE FROM pages WHERE id=?', (id,))
        for index, r in enumerate(con.execute('SELECT id FROM pages WHERE book_id=? ORDER BY position', (row['book_id'],)).fetchall()):
            con.execute('UPDATE pages SET position=? WHERE id=?', (index + 1, r[0]))
    return {'ok': True}

@app.put('/pages/{id}/text')
def save_text(id: str, body: TextInput):
    with db() as con:
        row = page(con, id)
        idle(row)
        if body.approved and not body.text.strip():
            raise HTTPException(422, 'El texto está vacío')
        audio = row['audio'] if body.text == row['text'] and body.approved else '[]'
        con.execute('UPDATE pages SET text=?,approved=?,audio=?,status=?,error=NULL WHERE id=?',
                    (body.text, body.approved, audio, 'audio_ready' if audio != '[]' else 'text_ready', id))
    return {'ok': True}


def work(id: str, kind: str):
    try:
        with db() as con:
            row = page(con, id)
        if kind in ('ocr', 'pdf'):
            if row['pdf_page'] is not None:
                image_path = f'images/{id}.png'
                extracted = pdf.extract(ROOT / 'pdfs' / f"{row['source']}.pdf", row['pdf_page'], ROOT / image_path)
                with db() as con:
                    con.execute('UPDATE pages SET image=? WHERE id=?', (image_path, id))
                text = extracted if kind == 'pdf' and extracted else recognize(ROOT / image_path)
            else:
                text = recognize(ROOT / row['image'])
            with db() as con:
                con.execute("UPDATE pages SET text=?,approved=0,audio='[]',status='text_ready',error=NULL WHERE id=?", (text, id))
        else:
            paths = []
            folder = ROOT / 'audio' / id / uuid.uuid4().hex
            folder.mkdir(parents=True)
            for index, fragment in enumerate(chunks(row['text'])):
                path = folder / f'{index:03}.wav'
                VOICE.synthesize(fragment, path)
                paths.append(str(path.relative_to(ROOT)))
            with db() as con:
                con.execute("UPDATE pages SET audio=?,status='audio_ready',error=NULL WHERE id=?", (json.dumps(paths), id))
    except Exception as exc:
        with db() as con:
            con.execute("UPDATE pages SET status='error',error=? WHERE id=?", (str(exc)[:1200], id))

@app.post('/pages/{id}/{kind}')
def process(id: str, kind: str):
    if kind not in ('ocr', 'audio'):
        raise HTTPException(404)
    with db() as con:
        row = page(con, id)
        idle(row)
        if kind == 'audio' and (not row['approved'] or not row['text'].strip()):
            raise HTTPException(409, 'Guarda y aprueba el texto primero')
        if kind == 'audio' and row['audio'] != '[]':
            return {'cached': True}
        con.execute("UPDATE pages SET status='processing',error=NULL WHERE id=?", (id,))
    POOL.submit(work, id, kind)
    return {'queued': True}


def export_work(export_id: str, paths: list[str]):
    try:
        destination = ROOT / 'exports' / f'{export_id}.m4a'
        destination.parent.mkdir(exist_ok=True)
        combine([ROOT / path for path in paths], destination)
        with db() as con:
            con.execute("UPDATE exports SET status='ready',size=?,error=NULL WHERE id=?", (destination.stat().st_size, export_id))
    except Exception as exc:
        with db() as con:
            con.execute("UPDATE exports SET status='error',error=? WHERE id=?", (str(exc)[:1200], export_id))


@app.post('/books/{id}/export')
def prepare_export(id: str):
    with db() as con:
        if not con.execute('SELECT id FROM books WHERE id=?', (id,)).fetchone():
            raise HTTPException(404, 'Libro no encontrado')
        rows = con.execute('SELECT * FROM pages WHERE book_id=? ORDER BY position', (id,)).fetchall()
        if not rows or any(not r['approved'] or r['status'] != 'audio_ready' or r['audio'] == '[]' for r in rows):
            raise HTTPException(409, 'Aprueba el texto y genera el audio de todas las páginas antes de descargar el libro completo.')
        paths = [path for row in rows for path in json.loads(row['audio'])]
        export_id = hashlib.sha256(json.dumps([id, paths]).encode()).hexdigest()
        existing = con.execute('SELECT * FROM exports WHERE id=?', (export_id,)).fetchone()
        if existing and (existing['status'] == 'processing' or (existing['status'] == 'ready' and (ROOT / existing['path']).exists())):
            return dict(existing)
        con.execute("INSERT OR REPLACE INTO exports(id,book_id,status,path) VALUES(?,?,'processing',?)",
                    (export_id, id, f'exports/{export_id}.m4a'))
        result = dict(con.execute('SELECT * FROM exports WHERE id=?', (export_id,)).fetchone())
    POOL.submit(export_work, export_id, paths)
    return result


@app.get('/exports/{id}')
def export_status(id: str):
    with db() as con:
        row = con.execute('SELECT * FROM exports WHERE id=?', (id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Exportación no encontrada')
        return dict(row)

# Optional voice comparison; leaves book narration and library untouched.
from .voice_lab import app as voice_lab_app
app.mount("/voices", voice_lab_app)

from .narrations import router as narration_router
app.include_router(narration_router)

# One local server: library, player, original API and voice comparison.
from fastapi.responses import RedirectResponse
@app.get('/')
def home():
    return RedirectResponse('/web/')
app.mount('/web', StaticFiles(directory=Path(__file__).parent / 'web', html=True), name='web')

from .offline import router as offline_router
app.include_router(offline_router)
