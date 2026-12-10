"""Explicit real local integration check. Creates a named test book, never deletes data."""
import io
import json
import time
from pathlib import Path
import httpx
import pymupdf

root=Path(__file__).resolve().parents[1]
out=root/'data'/'verification';out.mkdir(exist_ok=True)
c=httpx.Client(base_url='http://127.0.0.1:8001',timeout=60)

def req(method,path,**kwargs):
    r=c.request(method,path,**kwargs);r.raise_for_status();return r.json()

def wait(path,done):
    deadline=time.monotonic()+300
    while time.monotonic()<deadline:
        result=req('GET',path)
        if done(result):return result
        time.sleep(.5)
    raise RuntimeError('Se agotó el tiempo de espera: '+path)

texts=[
'El sendero del bosque\n\nAl amanecer, Clara preparó su mochila y salió de casa. El aire estaba fresco y las hojas brillaban con las gotas de la noche. Caminó despacio junto al río, escuchando los pájaros y el murmullo del agua. Aquel día quería conocer el sendero que subía hasta el viejo mirador.',
'Una pausa en el camino\n\nDespués de cruzar el puente, Clara encontró un banco bajo un árbol. Sacó un libro y leyó unas páginas mientras el sol iluminaba las montañas. No tenía prisa por llegar. Le gustaba descubrir los pequeños detalles del camino: una flor entre las piedras, una huella en el barro y el vuelo de una mariposa.',
'El regreso\n\nDesde el mirador, el pueblo parecía una pequeña colección de casas de colores. Clara respiró profundamente y guardó aquella imagen en su memoria. Al regresar, comprendió que el viaje no había cambiado el paisaje, pero sí su manera de mirarlo. Cerró la puerta de casa y dejó la mochila junto a la ventana.'
]
book=req('POST','/books',json={'title':'Prueba real · Dora y seguimiento (3 páginas)','author':'AudioLibro · verificación'})
doc=pymupdf.open()
for text in texts:
    page=doc.new_page();page.insert_textbox(pymupdf.Rect(60,60,540,700),text,fontsize=15)
content=doc.tobytes();doc.close();(out/'tres-paginas.pdf').write_bytes(content)
req('POST',f"/books/{book['id']}/pdf",files={'file':('tres-paginas.pdf',content,'application/pdf')})
pages=wait(f"/books/{book['id']}/pages",lambda rows:len(rows)==3 and all(p['status']!='processing' for p in rows))
for page in pages:
    assert len(page['text'])>100,page
    req('PUT',f"/pages/{page['id']}/text",json={'text':page['text'],'approved':True})
start=time.monotonic();n=req('POST',f"/books/{book['id']}/narrations",json={})
n=wait('/narrations/'+n['id'],lambda n:n['status'] not in ('processing','pending'))
assert n['status']=='ready',n
elapsed=time.monotonic()-start
export=req('POST',f"/narrations/{n['id']}/export",json={})
export=wait('/exports/'+export['id'],lambda e:e['status']!='processing')
assert export['status']=='ready',export
result={'book_id':book['id'],'narration_id':n['id'],'generation_seconds':elapsed,'audio_seconds':n['duration'],
        'pages':len(pages),'fragments':len(n['items']),'export':export,'url':f"http://127.0.0.1:8001/web/#{book['id']}"}
(out/'live-result.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2),flush=True)
