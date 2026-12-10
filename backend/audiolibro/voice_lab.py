"""Persistent, isolated TTS comparison. No access to the library database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
import fcntl
import hashlib
import json
import os
import re
import subprocess
import threading
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from .tts.providers import PAULINA, VOICES
from .tts.text import normalize, passages

BACKEND = Path(__file__).resolve().parents[1]
MODEL = BACKEND / 'models' / 'kokoro'
PYTHON = BACKEND / '.venv-kokoro' / 'bin' / 'python'
PIPELINE_VERSION = 'spanish-lab-1'

class SampleInput(BaseModel):
    text: str = Field(min_length=1, max_length=1600)
    engine: Literal['macos', 'kokoro']
    voice: str
    speed: float = Field(default=1.0, ge=.85, le=1.15, allow_inf_nan=False)

    @model_validator(mode='after')
    def validate_voice(self):
        if self.voice not in ([PAULINA] if self.engine == 'macos' else VOICES):
            raise ValueError('Voz no disponible para ese motor.')
        self.text = normalize(self.text)
        passages(self.text)
        return self


def atomic(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    tmp.replace(path)


def catalog():
    try:
        listing = subprocess.run(['say', '-v', '?'], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        listing = ''
    installed = PAULINA in listing
    ready = PYTHON.exists() and all((MODEL / f).exists() for f in
            ['config.json', 'revision.json', 'kokoro-v1_0.safetensors'] +
            [f'voices/{v}.safetensors' for v in VOICES])
    return {'engines': [
        {'id': 'macos', 'name': 'macOS', 'available': installed,
         'voices': [{'id': PAULINA, 'name': 'Paulina mejorada · México'}],
         'message': '' if installed else 'Descarga Paulina mejorada en Ajustes de macOS → Accesibilidad → Lectura y voz.'},
        {'id': 'kokoro', 'name': 'Kokoro · MLX / Metal', 'available': ready,
         'voices': [{'id': k, 'name': v} for k, v in VOICES.items()],
         'message': '' if ready else 'Ejecuta la instalación y scripts/download_kokoro.py; consulta VOCES.md.'}],
        'model_bytes': sum(f.stat().st_size for f in MODEL.rglob('*') if f.is_file() and '.cache' not in f.parts),
        'max_characters': 1600}

class Samples:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='voice-lab')
        self.owner = None

    def start(self):
        with self.lock:
            if self.owner:
                return
            self.root.mkdir(parents=True, exist_ok=True)
            owner = (self.root / '.server.lock').open('a')
            try:
                fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                owner.close()
                raise HTTPException(409, 'Ya hay otro laboratorio usando estas muestras. Usa una sola instancia.')
            self.owner = owner
            for p in self.root.glob('*/metadata.json'):
                meta = json.loads(p.read_text())
                if meta['status'] in ('queued', 'processing'):
                    meta.update(status='error', error='Prueba interrumpida. Pulsa generar para reintentar.')
                    atomic(p, meta)

    def read(self, id):
        if not re.fullmatch(r'[a-f0-9]{64}', id):
            raise HTTPException(404, 'Muestra no encontrada')
        path = self.root / id / 'metadata.json'
        if not path.exists():
            raise HTTPException(404, 'Muestra no encontrada')
        data = json.loads(path.read_text())
        progress = path.parent / 'progress.json'
        if progress.exists() and data['status'] == 'processing':
            data['progress'] = json.loads(progress.read_text())
        if data['status'] == 'ready':
            data['audio_url'] = f'api/samples/{id}/audio.m4a'
            data['wav_url'] = f'api/samples/{id}/sample.wav'
        return data

    def generate(self, body):
        self.start()
        settings = body.model_dump()
        settings['pipeline_version'] = PIPELINE_VERSION
        settings['model_revision'] = (json.loads((MODEL / 'revision.json').read_text())
                                      if body.engine == 'kokoro' and (MODEL / 'revision.json').exists() else None)
        id = hashlib.sha256(json.dumps(settings, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.lock:
            folder = self.root / id
            if (folder / 'metadata.json').exists():
                old = self.read(id)
                if old['status'] in ('queued', 'processing') or (old['status'] == 'ready' and
                        (folder / 'audio.m4a').exists() and (folder / 'sample.wav').exists()):
                    return {**old, 'cached': True}
            engines = catalog()['engines']
            selected = next(e for e in engines if e['id'] == body.engine)
            if not selected['available']:
                raise HTTPException(409, selected['message'])
            pending = sum(json.loads(p.read_text())['status'] in ('queued', 'processing')
                          for p in self.root.glob('*/metadata.json'))
            if pending >= 4:
                raise HTTPException(429, 'Ya hay cuatro pruebas en cola. Espera a que termine alguna.')
            folder.mkdir(exist_ok=True)
            (folder / 'progress.json').unlink(missing_ok=True)
            meta = dict(settings, id=id, status='queued', created_at=time.time(), error=None)
            atomic(folder / 'metadata.json', meta)
            atomic(folder / 'request.json', dict(settings, model_path=str(MODEL)))
            self.pool.submit(self.work, id)
            return meta

    def work(self, id):
        folder = self.root / id
        meta = self.read(id)
        meta.update(status='processing', error=None)
        atomic(folder / 'metadata.json', meta)
        try:
            # Model downloads only occur in the explicit installation script, never here.
            env = dict(os.environ, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                       HF_HOME=str(BACKEND / 'models' / '.hf'), PYTHONUNBUFFERED='1',
                       TOKENIZERS_PARALLELISM='false', TMPDIR=str(folder))
            started = time.monotonic()
            with (folder / 'generation.log').open('w') as log:
                result = subprocess.run([str(PYTHON), '-m', 'audiolibro.tts.worker', str(folder)],
                                        cwd=BACKEND, env=env, stdout=log, stderr=log, timeout=600)
            if result.returncode:
                logtext = (folder / 'generation.log').read_text(errors='replace')
                raise RuntimeError('No se pudo generar: ' + logtext[-1500:])
            metrics = json.loads((folder / 'metrics.json').read_text())
            meta.update(status='ready', **metrics, wall_seconds=round(time.monotonic() - started, 2))
        except subprocess.TimeoutExpired:
            meta.update(status='error', error='La muestra superó diez minutos. Reintenta con un texto más corto.')
        except Exception as exc:
            meta.update(status='error', error=str(exc)[-1800:])
        atomic(folder / 'metadata.json', meta)

service = Samples(Path(os.getenv('AUDIOLIBRO_VOICE_DATA', BACKEND / 'voice-data')))

@asynccontextmanager
async def lifespan(app):
    service.start()
    yield
    service.pool.shutdown(wait=True)
    if service.owner:
        service.owner.close()
        service.owner = None

app = FastAPI(title='AudioLibro · Prueba de voces', lifespan=lifespan)

@app.get('/api/voices')
def voices():
    return catalog()

@app.get('/api/samples')
def history():
    service.start()  # Mounted sub-apps do not run their own lifespan. Recover interrupted jobs.
    paths = sorted(service.root.glob('*/metadata.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:30]
    return [service.read(p.parent.name) for p in paths]

@app.post('/api/samples')
def generate(body: SampleInput):
    return service.generate(body)

@app.get('/api/samples/{id}')
def status(id: str):
    return service.read(id)

@app.get('/api/samples/{id}/{filename}')
def audio(id: str, filename: str):
    meta = service.read(id)
    if filename not in ('audio.m4a', 'sample.wav') or meta['status'] != 'ready':
        raise HTTPException(404)
    path = service.root / id / filename
    if not path.exists():
        raise HTTPException(404, 'Archivo ausente. Vuelve a generar la muestra.')
    return FileResponse(path, media_type='audio/mp4' if filename.endswith('m4a') else 'audio/wav',
                        filename=f"{meta['engine']}-{meta['voice']}-{id[:8]}.{filename.split('.')[-1]}",
                        content_disposition_type='inline')

app.mount('/', StaticFiles(directory=Path(__file__).parent / 'voice_web', html=True), name='voice-web')
