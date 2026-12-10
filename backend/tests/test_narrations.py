import json
import struct
import wave
import pytest
from test_flow import client, add
from audiolibro import main, narrations as n

@pytest.fixture
def synth(monkeypatch):
    calls=[]
    monkeypatch.setattr(n,'catalog',lambda:{'engines':[{'id':'kokoro','available':True},{'id':'macos','available':True}]})
    monkeypatch.setattr(n,'configuration',lambda body:dict(body.model_dump(),pipeline_version=n.VERSION))
    def generate(nid,ids):
        calls.extend(ids)
        with main.db() as con:
            for cid in ids:
                row=con.execute('SELECT path FROM audio_clips WHERE id=?',(cid,)).fetchone()
                path=main.ROOT/row['path'];path.parent.mkdir(parents=True,exist_ok=True)
                with wave.open(str(path),'wb') as f:
                    f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000);f.writeframes(struct.pack('<h',1000)*48000)
                con.execute("UPDATE audio_clips SET status='ready',duration=2,error=NULL WHERE id=?",(cid,))
    monkeypatch.setattr(n,'generate_work',generate)
    return calls


def book(client):
    bid,pages,*_=add(client,True)
    for p in pages:
        client.put(f"/pages/{p['id']}/text",json={'text':f"Página {p['position']}. Una historia sencilla.",'approved':True})
    return bid,pages


def generate(client,bid,settings=None):
    r=client.post(f'/books/{bid}/narrations',json=settings or {})
    assert r.status_code==200,r.text
    main.POOL.submit(lambda:None).result(timeout=10)
    return client.get('/narrations/'+r.json()['id']).json()


def save(client,bid,narration,seconds=1,index=1,status='in_progress'):
    token=client.post(f'/books/{bid}/listening-session',json={'narration_id':narration['id']}).json()['token']
    data=dict(narration_id=narration['id'],fragment_id=narration['items'][index]['id'],seconds=seconds,status=status,token=token,sequence=1)
    r=client.post(f'/books/{bid}/progress',json=data);assert r.status_code==200,r.text
    return data


def test_approval_default_order_cache_and_missing_file(client,synth):
    bid,pages,*_=add(client,True)
    assert client.post(f'/books/{bid}/narrations',json={}).status_code==409
    for p in pages: client.put(f"/pages/{p['id']}/text",json={'text':'Primera oración. Segunda oración.','approved':True})
    result=generate(client,bid)
    assert result['config']['voice']=='ef_dora' and result['config']['speed']==1.05
    assert [i['page_number'] for i in result['items']]==[1,1,2,2]
    assert result['status']=='ready'
    count=len(synth);assert generate(client,bid)['id']==result['id'];assert len(synth)==count
    missing=result['items'][1];(main.ROOT/missing['path']).unlink()
    assert client.get('/narrations/'+result['id']).json()['status']=='error'
    client.post(f"/narrations/{result['id']}/retry",params={'fragment_id':missing['id']})
    main.POOL.submit(lambda:None).result()
    assert synth[count:]==[missing['clip_id']]
    assert client.get('/narrations/'+result['id']).json()['status']=='ready'


def test_progress_precision_restart_independence_and_races(client,synth):
    bid,_=book(client);result=generate(client,bid)
    data=save(client,bid,result,1.2345)
    progress=client.get(f'/books/{bid}/progress').json()
    assert progress['progress']['seconds']==1.2345 and progress['percent']>0
    data.update(sequence=3,seconds=1.6)
    assert client.put(f'/books/{bid}/progress',json=data).json()['accepted']
    data.update(sequence=2,seconds=.2)
    assert not client.post(f'/books/{bid}/progress',json=data).json()['accepted']
    main.initialize()
    assert client.get(f'/books/{bid}/progress').json()['progress']['seconds']==1.6
    other,_=book(client);other_result=generate(client,other);save(client,other,other_result,.4)
    assert client.get(f'/books/{bid}/progress').json()['progress']['seconds']==1.6
    assert client.get(f'/books/{other}/progress').json()['progress']['seconds']==.4
    client.post(f'/books/{bid}/listening-session',json={'narration_id':result['id']})
    data.update(sequence=4)
    assert client.post(f'/books/{bid}/progress',json=data).status_code==409


def test_voice_switch_retains_history_and_resets_seconds(client,synth):
    bid,_=book(client);dora=generate(client,bid);old=save(client,bid,dora,1.25,index=2)
    paulina=generate(client,bid,{'engine':'macos','voice':'Paulina (Enhanced)','speed':1.05})
    assert {i['clip_id'] for i in dora['items']}.isdisjoint(i['clip_id'] for i in paulina['items'])
    restored=client.get(f'/books/{bid}/progress').json()['progress']
    assert restored['restored'] and restored['seconds']==0 and restored['page_number']==2
    old.update(sequence=2);assert client.post(f'/books/{bid}/progress',json=old).status_code==409
    save(client,bid,paulina,.7,index=2)
    client.put(f'/books/{bid}/narration',json={'narration_id':dora['id']})
    assert client.get(f'/books/{bid}/progress').json()['progress']['seconds']==1.25
    with main.db() as con: assert con.execute('SELECT COUNT(*) FROM listening_progress WHERE book_id=?',(bid,)).fetchone()[0]==2


def test_incomplete_percent_finished_validation_and_export(client,synth):
    bid,_=book(client);result=generate(client,bid)
    data=save(client,bid,result,index=0)
    data.update(sequence=2,status='finished',seconds=2)
    assert client.post(f'/books/{bid}/progress',json=data).status_code==409
    with main.db() as con: con.execute("UPDATE audio_clips SET status='error' WHERE id=?",(result['items'][-1]['clip_id'],))
    assert client.get(f'/books/{bid}/progress').json()['percent'] is None
    assert client.post(f"/narrations/{result['id']}/export",json={}).status_code==409
    client.post(f"/narrations/{result['id']}/retry")
    main.POOL.submit(lambda:None).result()
    save(client,bid,result,2,index=3,status='finished')
    summary=client.get(f'/books/{bid}/progress').json();assert summary['percent']==100 and summary['state']=='finished'
    response=client.post(f"/narrations/{result['id']}/export",json={}).json()
    main.POOL.submit(lambda:None).result()
    exported=client.get('/exports/'+response['id']).json()
    assert exported['status']=='ready' and (main.ROOT/exported['path']).stat().st_size>100


def test_edit_reorder_reuses_valid_clips_and_stales_percentage(client,synth):
    bid,pages=book(client);first=generate(client,bid);save(client,bid,first)
    client.put(f'/books/{bid}/order',json={'ids':[p['id'] for p in reversed(pages)]})
    assert client.get(f'/books/{bid}/progress').json()['percent'] is None
    second=generate(client,bid);assert second['id']!=first['id']
    assert second['items'][0]['page_id']==pages[1]['id']
    # Last-fragment silence changes at the new end; other clips must be reused.
    assert set(i['clip_id'] for i in first['items']) & set(i['clip_id'] for i in second['items'])
    pid=pages[0]['id'];client.put(f'/pages/{pid}/text',json={'text':'Texto cambiado. Otra frase.','approved':True})
    third=generate(client,bid);assert third['id']!=second['id']
    with main.db() as con: assert con.execute('SELECT COUNT(*) FROM narrations WHERE book_id=?',(bid,)).fetchone()[0]==3


def test_legacy_migration_no_overwrite_and_partial_percentage(client):
    bid,pages=book(client)
    path=main.ROOT/'old.wav'
    with wave.open(str(path),'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(22050);f.writeframes(b'\0\0'*22050)
    original=path.read_bytes()
    with main.db() as con:
        con.execute("UPDATE pages SET audio=?,status='audio_ready' WHERE id=?",(json.dumps(['old.wav']),pages[0]['id']))
        before=[tuple(r) for r in con.execute('SELECT * FROM pages')]
    main.initialize();main.initialize()
    with main.db() as con: assert [tuple(r) for r in con.execute('SELECT * FROM pages')]==before
    assert path.read_bytes()==original
    result=client.get(f'/books/{bid}/reading').json()
    assert result['narration']['config']['engine']=='legacy'
    assert result['listening']['percent'] is None
    assert client.post(f"/narrations/{result['narration']['id']}/export",json={}).status_code==409
    assert (main.ROOT/'library.before-narrations.sqlite3').exists()


def test_cross_book_fragment_spoof_and_duration(client,synth):
    b1,_=book(client);a=generate(client,b1);data=save(client,b1,a)
    b2,_=book(client);b=generate(client,b2)
    data.update(sequence=2,fragment_id=b['items'][0]['id'])
    assert client.post(f'/books/{b1}/progress',json=data).status_code==422
    data.update(fragment_id=a['items'][0]['id'],seconds=100)
    assert client.post(f'/books/{b1}/progress',json=data).status_code==422


def test_chapter_ranges_and_restart_recovery(client,synth):
    bid,pages=book(client);result=generate(client,bid)
    assert client.post(f'/books/{bid}/chapters',json={'title':'Capítulo','start_page':pages[0]['id'],'end_page':pages[1]['id']}).status_code==200
    assert len(client.get(f'/books/{bid}/chapters').json())==1
    assert client.post(f"/narrations/{result['id']}/export",json={'first':2,'last':1}).status_code==422
    with main.db() as con: con.execute("UPDATE audio_clips SET status='processing' WHERE id=?",(result['items'][0]['clip_id'],))
    main.initialize()
    assert client.get('/narrations/'+result['id']).json()['items'][0]['status']=='error'
