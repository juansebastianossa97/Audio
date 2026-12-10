import json
import wave
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from audiolibro import voice_lab as lab
from audiolibro.tts.text import passages, normalize

@pytest.fixture
def service(tmp_path, monkeypatch):
    instance = lab.Samples(tmp_path)
    monkeypatch.setattr(lab, 'service', instance)
    monkeypatch.setattr(lab, 'catalog', lambda: {'engines':[
        {'id':'macos','available':True}, {'id':'kokoro','available':True}]})
    yield instance
    instance.pool.shutdown(wait=True)
    if instance.owner:
        instance.owner.close()


def test_text_preserves_content_and_boundaries():
    assert normalize('El se\u00adñor\u00a0lee.') == 'El señor lee.'
    assert normalize('El cono-\ncimiento.') == 'El conocimiento.'
    p = passages('Un comienzo\n\nLa Dra. Ana llegó. ¿Qué pasó?\n\nFin.')
    assert p[0].pause > p[1].pause
    assert p[0].text == 'Un comienzo.'
    assert 'doctora Ana' in p[1].text
    long = ' '.join(['palabra'] * 500) + '.'
    parts = passages(long)
    assert all(len(part.text) <= 240 for part in parts)
    assert ' '.join(part.text for part in parts) == long


def test_validation_and_paths(service):
    client = TestClient(lab.app)
    for body in [dict(text='  ',engine='kokoro',voice='ef_dora'),
                 dict(text='Hola',engine='kokoro',voice='af_heart'),
                 dict(text='Hola',engine='macos',voice='ef_dora'),
                 dict(text='Hola',engine='kokoro',voice='ef_dora',speed=2)]:
        assert client.post('/api/samples',json=body).status_code == 422
    assert client.get('/api/samples/nope').status_code == 404


def test_cache_voice_speed_and_failure_retry(service, monkeypatch):
    calls=[]
    def work(id):
        meta=service.read(id)
        calls.append(id)
        folder=service.root/id
        (folder/'audio.m4a').write_bytes(b'test')
        (folder/'sample.wav').write_bytes(b'test')
        meta['status']='ready'
        lab.atomic(folder/'metadata.json',meta)
    monkeypatch.setattr(service,'work',work)
    body=lab.SampleInput(text='Texto de prueba.',engine='kokoro',voice='ef_dora')
    first=service.generate(body)
    service.pool.submit(lambda:None).result()
    assert service.generate(body)['cached']
    assert len(calls)==1
    for update in [dict(voice='em_alex'),dict(speed=.9),dict(text='Otro texto.')]:
        other=service.generate(body.model_copy(update=update))
        assert other['id']!=first['id']
    service.pool.submit(lambda:None).result()
    folder=service.root/first['id']
    meta=json.loads((folder/'metadata.json').read_text());meta['status']='error'
    lab.atomic(folder/'metadata.json',meta)
    assert service.generate(body)['status']=='queued'
    service.pool.submit(lambda:None).result()
    assert calls.count(first['id'])==2
    (folder/'audio.m4a').unlink()
    assert service.generate(body)['status']=='queued'


def test_interrupted_recovery_and_single_owner(tmp_path):
    folder=tmp_path/('a'*64);folder.mkdir()
    lab.atomic(folder/'metadata.json', {'status':'processing'})
    first, second=lab.Samples(tmp_path),lab.Samples(tmp_path)
    try:
        first.start()
        assert json.loads((folder/'metadata.json').read_text())['status']=='error'
        with pytest.raises(lab.HTTPException): second.start()
    finally:
        first.owner.close();first.pool.shutdown();second.pool.shutdown()


def test_real_worker_failure_is_visible(service, monkeypatch):
    def fail(*args,**kwargs): raise RuntimeError('Fallo de prueba')
    monkeypatch.setattr(lab.subprocess,'run',fail)
    sample=service.generate(lab.SampleInput(text='Texto.',engine='macos',voice=lab.PAULINA))
    service.pool.submit(lambda:None).result()
    meta=service.read(sample['id'])
    assert meta['status']=='error' and 'Fallo de prueba' in meta['error']


def test_mount_preserves_book_api(service):
    from audiolibro.main import app
    client=TestClient(app)
    assert client.get('/voices/').status_code==200
    assert client.get('/voices/api/voices').status_code==200
    assert '/books/{id}/pdf' in app.openapi()['paths']
