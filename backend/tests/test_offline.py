import hashlib
import uuid
from test_narrations import client, synth, book, generate, save
from audiolibro import main


def payload(revision,seconds):
    return dict(device_id='iphone-test',change_id=uuid.uuid4().hex,base_revision=revision,position_seconds=seconds,state='in_progress',local_updated_at='2026-11-21T12:00:00Z')


def test_package_integrity_timeline_and_restart(client,synth,monkeypatch):
    for route in main.app.routes:
        if getattr(route,"path",None)=="/files/exports":
            monkeypatch.setattr(route.app,"directory",str(main.ROOT/"exports"))
            monkeypatch.setattr(route.app,"all_directories",[str(main.ROOT/"exports")])
    bid,pages=book(client);n=generate(client,bid)
    url=f'/offline/books/{bid}/package'
    response=client.post(url,json={});assert response.status_code==200,response.text
    main.POOL.submit(lambda:None).result(timeout=20)
    result=client.post(url,json={}).json();assert result['status']=='ready',result
    m=result['manifest'];data=client.get(m['audio']['url']).content
    assert len(data)==m['audio']['size'] and hashlib.md5(data).hexdigest()==m['audio']['md5']
    assert m['duration']==8 and len(m['fragments'])==4 and len(m['pages'])==2
    assert m['chapters']==[] and m['pages'][1]['start']==4
    assert m['config']['voice']=='ef_dora' and m['config']['speed']==1.05
    identity=client.get('/offline/identity').json();main.initialize()
    assert client.get('/offline/identity').json()==identity
    assert client.post(url,json={}).json()['manifest']==m


def test_sync_backward_idempotence_conflict_and_resolution(client,synth):
    bid,_=book(client);n=generate(client,bid);url=f"/offline/books/{bid}/progress/{n['id']}"
    first=payload(0,5.12345);r=client.post(url,json=first).json()
    assert r['status']=='accepted' and r['remote']['progress']['position_seconds']==5.12345
    assert client.post(url,json=first).json()==r
    assert client.post(url,json={**first,'position_seconds':3}).status_code==409
    backward=client.post(url,json=payload(r['remote']['revision'],1.1)).json()
    assert backward['status']=='accepted' and backward['remote']['progress']['position_seconds']==1.1
    conflict=client.post(url,json=payload(r['remote']['revision'],6)).json()
    assert conflict['status']=='conflict'
    assert client.get(url).json()['progress']['position_seconds']==1.1
    resolve=f"/offline/conflicts/{conflict['conflict_id']}/resolve"
    decision=dict(device_id='iphone-test',change_id=uuid.uuid4().hex,choice='local',expected_revision=conflict['remote']['revision'])
    resolved=client.post(resolve,json=decision).json()
    assert resolved['status']=='accepted' and resolved['remote']['progress']['position_seconds']==6
    assert client.post(resolve,json=decision).json()==resolved
    main.initialize();assert client.get(url).json()['progress']['position_seconds']==6


def test_web_updates_fence_stale_sync_and_resolution(client,synth):
    bid,_=book(client);n=generate(client,bid);url=f"/offline/books/{bid}/progress/{n['id']}"
    save(client,bid,n,.5,index=0)
    conflict=client.post(url,json=payload(0,2.5)).json();assert conflict['status']=='conflict'
    save(client,bid,n,1.5,index=2)
    body=dict(device_id='iphone-test',change_id=uuid.uuid4().hex,choice='local',expected_revision=conflict['remote']['revision'])
    result=client.post(f"/offline/conflicts/{conflict['conflict_id']}/resolve",json=body).json()
    assert result['status']=='conflict' and result['remote']['progress']['position_seconds']==5.5
    assert client.get(url).json()['progress']['position_seconds']==5.5
    other,_=book(client)
    assert client.get(f"/offline/books/{other}/progress/{n['id']}").status_code==409
    assert client.post(url,json=payload(result['remote']['revision'],100)).status_code==422
