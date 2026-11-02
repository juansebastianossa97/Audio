"""Run from backend: PYTHONPATH=. .venv/bin/python tests/smoke_local.py"""
import io, os, tempfile, time, uuid, wave
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory(prefix='audiolibro-real-') as folder:
    os.environ['AUDIOLIBRO_DATA'] = folder
    from audiolibro.main import app
    with TestClient(app) as client:
        book = client.post('/books', json={'title': 'Prueba real local'}).json()['id']
        for i in range(3):
            image = Image.new('RGB', (1800, 1200), 'white')
            ImageDraw.Draw(image).multiline_text((90, 100), f'Esta es la página número {i + 1}.\nUna historia en español para escuchar.', font=ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf', 48), fill='black', spacing=30)
            data = io.BytesIO(); image.save(data, 'JPEG')
            pid = client.post(f'/books/{book}/pages', data={'capture_id': str(uuid.uuid4())}, files={'file': ('p.jpg', data.getvalue())}).json()[0]['id']
            def wait():
                for _ in range(300):
                    p = next(p for p in client.get(f'/books/{book}/pages').json() if p['id'] == pid)
                    if p['status'] != 'processing': return p
                    time.sleep(.1)
                raise AssertionError('Timed out')
            client.post(f'/pages/{pid}/ocr')
            page = wait(); assert page['status'] == 'text_ready', page
            assert 'historia' in page['text']
            assert client.post(f'/pages/{pid}/audio').status_code == 409
            client.put(f'/pages/{pid}/text', json={'text': page['text'], 'approved': True})
            client.post(f'/pages/{pid}/audio')
            page = wait(); assert page['status'] == 'audio_ready', page
            for audio in page['audio']:
                assert client.get('/files/' + audio).status_code == 200
                with wave.open(str(Path(folder) / audio)) as wav: assert wav.getnframes() > 0
            print(f'Página {i + 1}: OCR, aprobación, WAV y descarga HTTP correctos')
        assert client.get('/files/library.sqlite3').status_code == 404
    with TestClient(app) as client:
        pages = client.get(f'/books/{book}/pages').json()
        assert len(pages) == 3 and all(p['status'] == 'audio_ready' for p in pages)
    print('Reinicio: las tres páginas y audios persisten.')
