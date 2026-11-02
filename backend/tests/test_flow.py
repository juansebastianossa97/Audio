import io
import time
import uuid
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from audiolibro import main
from audiolibro.engines import chunks

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'ROOT', tmp_path)
    with TestClient(main.app) as client:
        yield client
    main.POOL.submit(lambda: None).result(timeout=10)


def add(client, split=False, capture=None):
    book = client.post('/books', json={'title': 'Prueba'}).json()
    image = io.BytesIO(); Image.new('RGB', (600, 800), 'white').save(image, 'JPEG')
    data = {'split': str(split).lower(), 'capture_id': capture or str(uuid.uuid4())}
    response = client.post(f"/books/{book['id']}/pages", data=data, files={'file': ('page.jpg', image.getvalue(), 'image/jpeg')})
    assert response.status_code == 200
    return book['id'], response.json(), data, image.getvalue()


def finish(client, book):
    for _ in range(100):
        rows = client.get(f'/books/{book}/pages').json()
        if all(p['status'] != 'processing' for p in rows): return rows
        time.sleep(.02)
    raise AssertionError('Worker did not finish')


def test_split_order_approval_retry_and_persistence(client, monkeypatch):
    book, pages, data, image = add(client, True)
    assert [p['side'] for p in pages] == ['izquierda', 'derecha']
    duplicate = client.post(f'/books/{book}/pages', data=data, files={'file': ('p.jpg', image)}).json()
    assert [p['id'] for p in duplicate] == [p['id'] for p in pages]
    pid = pages[0]['id']
    assert client.post(f'/pages/{pid}/audio').status_code == 409
    monkeypatch.setattr(main, 'recognize', lambda _: 'Texto en español. Una prueba.')
    client.post(f'/pages/{pid}/ocr')
    assert finish(client, book)[0]['status'] == 'text_ready'
    assert client.post(f'/pages/{pid}/audio').status_code == 409
    client.put(f'/pages/{pid}/text', json={'text': 'Texto corregido.', 'approved': True})
    class Broken:
        def synthesize(self, text, path): raise RuntimeError('Voz no disponible')
    monkeypatch.setattr(main, 'VOICE', Broken())
    client.post(f'/pages/{pid}/audio')
    assert finish(client, book)[0]['status'] == 'error'
    class Voice:
        def synthesize(self, text, path): path.write_bytes(b'test audio')
    monkeypatch.setattr(main, 'VOICE', Voice())
    client.post(f'/pages/{pid}/audio')
    ready = finish(client, book)[0]
    assert ready['status'] == 'audio_ready'
    assert (main.ROOT / ready['audio'][0]).exists()
    assert client.post(f'/pages/{pid}/audio').json()['cached']
    main.initialize()
    assert client.get(f'/books/{book}/pages').json()[0]['audio'] == ready['audio']
    ids = [p['id'] for p in pages][::-1]
    assert client.put(f'/books/{book}/order', json={'ids': ids}).status_code == 200
    assert client.get(f'/books/{book}/pages').json()[0]['id'] == ids[0]
    client.put(f'/pages/{pid}/text', json={'text': 'Cambio', 'approved': False})
    assert client.post(f'/pages/{pid}/audio').status_code == 409
    client.delete(f'/pages/{ids[0]}')
    assert client.get(f'/books/{book}/pages').json()[0]['position'] == 1


def test_invalid_upload_and_order(client):
    book, pages, _, _ = add(client)
    assert client.put(f'/books/{book}/order', json={'ids': []}).status_code == 409
    assert client.post(f'/books/{book}/pages', data={'capture_id': str(uuid.uuid4())}, files={'file': ('bad.jpg', b'bad')}).status_code == 422
    assert client.put(f"/pages/{pages[0]['id']}/text", json={'text': ' ', 'approved': True}).status_code == 422


def test_interrupted_work(client):
    book, pages, _, _ = add(client)
    with main.db() as con: con.execute("UPDATE pages SET status='processing'")
    main.initialize()
    assert client.get(f'/books/{book}/pages').json()[0]['status'] == 'error'


def test_chunk_order():
    text = 'Esta es una oración. ' * 300
    result = chunks(text)
    assert len(result) > 1
    assert ' '.join(result) == ' '.join(text.split())
    assert all(len(c) <= 900 for c in result)
