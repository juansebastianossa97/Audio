import json
import time
import wave
import struct
from test_flow import client, add
from audiolibro import main
from audiolibro.export import combine


def prepared(client):
    book, pages, _, _ = add(client, True)
    for index, page in enumerate(pages):
        path = main.ROOT / f'{index}.wav'
        with wave.open(str(path), 'wb') as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(22050)
            f.writeframes(struct.pack('<h', 1000 * (index + 1)) * 22050)
        with main.db() as con:
            con.execute("UPDATE pages SET approved=1,status='audio_ready',audio=? WHERE id=?", (json.dumps([path.name]), page['id']))
    return book, pages


def wait(client, id):
    for _ in range(200):
        result = client.get(f'/exports/{id}').json()
        if result['status'] != 'processing': return result
        time.sleep(.03)
    raise AssertionError('Export timed out')


def test_export_order_cache_and_changed_book(client, monkeypatch):
    book, pages = prepared(client)
    observed = []
    def encode(paths, dest):
        observed.append([p.name for p in paths]); dest.write_bytes(b'valid-test-output')
    monkeypatch.setattr(main, 'combine', encode)
    result = client.post(f'/books/{book}/export').json()
    assert wait(client, result['id'])['status'] == 'ready'
    assert observed == [['0.wav', '1.wav']]
    assert client.post(f'/books/{book}/export').json()['id'] == result['id']
    assert len(observed) == 1
    main.initialize()
    assert client.get(f"/exports/{result['id']}").json()['status'] == 'ready'
    client.put(f'/books/{book}/order', json={'ids': [p['id'] for p in reversed(pages)]})
    second = client.post(f'/books/{book}/export').json()
    assert second['id'] != result['id']
    assert wait(client, second['id'])['status'] == 'ready'
    assert observed[-1] == ['1.wav', '0.wav']
    client.put(f"/pages/{pages[0]['id']}/text", json={'text': 'Cambió', 'approved': False})
    assert client.post(f'/books/{book}/export').status_code == 409


def test_export_error_retry(client, monkeypatch):
    book, _ = prepared(client)
    def fail(*args): raise RuntimeError('Error de conversión')
    monkeypatch.setattr(main, 'combine', fail)
    result = client.post(f'/books/{book}/export').json()
    assert wait(client, result['id'])['status'] == 'error'
    monkeypatch.setattr(main, 'combine', lambda paths, dest: dest.write_bytes(b'ok'))
    client.post(f'/books/{book}/export')
    assert wait(client, result['id'])['status'] == 'ready'


def test_real_m4a(client):
    # Exercise macOS's actual free encoder and decode back to verify order/duration.
    import subprocess
    book, _ = prepared(client)
    output = main.ROOT / 'complete.m4a'
    combine([main.ROOT / '0.wav', main.ROOT / '1.wav'], output)
    decoded = main.ROOT / 'decoded.wav'
    subprocess.run(['afconvert', str(output), str(decoded), '-f', 'WAVE', '-d', 'LEI16'], check=True)
    with wave.open(str(decoded)) as f:
        assert abs(f.getnframes()/f.getframerate() - 2) < .2
    assert output.stat().st_size > 100
    assert not output.with_suffix('.wav').exists()
