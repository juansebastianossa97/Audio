import io
import pymupdf
from PIL import Image
from test_flow import client, finish
from audiolibro import main


def document():
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), 'Primera pagina con texto digital en espanol.')
    image = io.BytesIO()
    Image.new('RGB', (500, 600), 'white').save(image, 'PNG')
    page = doc.new_page()
    page.insert_image(page.rect, stream=image.getvalue())
    data = doc.tobytes(); doc.close()
    return data


def test_mixed_pdf_idempotency_and_approval(client, monkeypatch):
    calls = []
    def ocr(path):
        calls.append(path)
        assert path.exists()
        return 'Texto de la segunda página escaneada.'
    monkeypatch.setattr(main, 'recognize', ocr)
    book = client.post('/books', json={'title': 'PDF mixto'}).json()['id']
    content = document()
    response = client.post(f'/books/{book}/pdf', files={'file': ('libro.pdf', content)})
    assert response.status_code == 200
    rows = finish(client, book)
    assert len(rows) == 2 and len(calls) == 1
    assert rows[0]['text'].startswith('Primera pagina')
    assert rows[1]['text'].startswith('Texto de la segunda')
    assert [p['pdf_page'] for p in rows] == [0, 1]
    assert all(p['status'] == 'text_ready' and not p['approved'] for p in rows)
    assert all((main.ROOT / p['image']).exists() for p in rows)
    assert len(list((main.ROOT / 'pdfs').glob('*.pdf'))) == 1
    for p in rows:
        assert client.post(f"/pages/{p['id']}/audio").status_code == 409
    duplicate = client.post(f'/books/{book}/pdf', files={'file': ('renamed.pdf', content)}).json()
    assert [p['id'] for p in duplicate] == [p['id'] for p in rows]
    main.initialize()
    assert client.get(f'/books/{book}/pages').json()[0]['text'] == rows[0]['text']


def test_pdf_errors_and_retry(client, monkeypatch):
    book = client.post('/books', json={'title': 'PDF fallido'}).json()['id']
    assert client.post(f'/books/{book}/pdf', files={'file': ('bad.pdf', b'bad')}).status_code == 422
    doc = pymupdf.open(); doc.new_page()
    protected = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw='secret', user_pw='secret')
    doc.close()
    assert client.post(f'/books/{book}/pdf', files={'file': ('locked.pdf', protected)}).status_code == 422
    def failed(_): raise RuntimeError('OCR no disponible')
    monkeypatch.setattr(main, 'recognize', failed)
    client.post(f'/books/{book}/pdf', files={'file': ('mixed.pdf', document())})
    rows = finish(client, book)
    assert rows[0]['status'] == 'text_ready'
    assert rows[1]['status'] == 'error'
    monkeypatch.setattr(main, 'recognize', lambda _: 'Recuperado')
    client.post(f"/pages/{rows[1]['id']}/ocr")
    rows = finish(client, book)
    assert rows[1]['text'] == 'Recuperado'
    assert rows[0]['text'].startswith('Primera pagina')
