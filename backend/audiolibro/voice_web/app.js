const $ = id => document.getElementById(id);
const example = 'El viaje comienza\n\nAl amanecer, Clara abrió la ventana y escuchó el rumor del río. El pueblo todavía dormía, pero en la estación ya esperaba el tren. Guardó un libro en la mochila y salió sin prisa.\n\nNo sabía qué encontraría al otro lado de las montañas. Por primera vez, aquella incertidumbre no le daba miedo: le parecía una invitación a descubrir algo nuevo.';
let catalog, selectedKokoro = 'ef_dora';
const cards = new Map(), pending = new Set();
async function api(path, body) {
  const response = await fetch('api/' + path, body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {});
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Revisa el texto y la selección de voz.');
  return data;
}
function count(){ $('count').textContent = `${$('text').value.length} / 1600`; }
function setVoices(){
  const engine = catalog.engines.find(e => e.id === $('engine').value);
  $('voice').replaceChildren(...engine.voices.map(v => new Option(v.name,v.id)));
  if(engine.id === 'kokoro') $('voice').value = selectedKokoro;
  $('notice').textContent = engine.message;
  $('generate').disabled = !engine.available;
  $('compare').disabled = !catalog.engines.every(e => e.available);
}
function element(tag,text){const n=document.createElement(tag);n.textContent=text;return n;}
function render(sample){
  let card = cards.get(sample.id);
  if(card && card.dataset.status === sample.status && sample.status === 'ready') return;
  if(!card){
    $('samples').querySelector('.empty')?.remove();
    card=element('article','');card.className='sample';cards.set(sample.id,card);$('samples').prepend(card);
  }
  card.dataset.status=sample.status;card.replaceChildren();
  const name=sample.engine==='macos'?'Paulina mejorada':catalog.engines[1].voices.find(v=>v.id===sample.voice)?.name || sample.voice;
  card.append(element('h3',name),element('p',`${sample.engine==='kokoro'?'Kokoro · Metal':'macOS'} · ${sample.speed.toFixed(2)}×`));
  const details=element('details','');details.append(element('summary','Texto de esta muestra'),element('p',sample.text));card.append(details);
  if(sample.status==='ready'){
    pending.delete(sample.id);
    const player=document.createElement('audio');player.controls=true;player.preload='metadata';player.src=sample.audio_url;
    player.addEventListener('play',()=>document.querySelectorAll('audio').forEach(a=>{if(a!==player)a.pause();}));card.append(player);
    card.append(element('p',`${sample.duration_seconds} s de audio · generado en ${sample.wall_seconds} s · RAM del proceso ${sample.peak_rss_mb} MB${sample.metal_peak_mb ? ` · Metal ${sample.metal_peak_mb} MB` : ''}`));
    for(const [label,url] of [['Descargar M4A',sample.audio_url],['WAV',sample.wav_url]]){const a=element('a',label);a.href=url;a.download='';card.append(a);}
  }else if(sample.status==='error'){
    pending.delete(sample.id);card.append(element('p',sample.error));
    const retry=element('button','Reintentar');retry.className='secondary';retry.onclick=()=>submit({text:sample.text,engine:sample.engine,voice:sample.voice,speed:sample.speed});card.append(retry);
  }else{
    pending.add(sample.id);card.append(element('p',sample.status==='queued'?'En cola…':'Generando audio…'));
    const p=document.createElement('progress');if(sample.progress){p.max=sample.progress.total;p.value=sample.progress.done;}card.append(p);
  }
}
async function submit(body){try{const sample=await api('samples',body);render(sample);return sample;}catch(error){$('notice').textContent=error.message;}}
async function generate(compare){
  const text=$('text').value.trim();if(!text){$('notice').textContent='Escribe un fragmento primero.';return;}
  $('generate').disabled=true;$('compare').disabled=true;$('notice').textContent='Preparando la prueba…';
  const speed=Number($('speed').value);
  try{
    if(compare){
      await submit({text,speed,engine:'macos',voice:'Paulina (Enhanced)'});
      await submit({text,speed,engine:'kokoro',voice:selectedKokoro});
    }else await submit({text,speed,engine:$('engine').value,voice:$('voice').value});
    if($('notice').textContent==='Preparando la prueba…')$('notice').textContent='Prueba enviada. Puedes escuchar las muestras listas mientras se genera la siguiente.';
  }finally{const message=$('notice').textContent;setVoices();$('notice').textContent=message;}
}
async function poll(){
  try{for(const id of [...pending])render(await api('samples/'+id));}
  catch(error){$('notice').textContent='Conexión interrumpida. Las muestras siguen guardadas; reintentando…';}
  setTimeout(poll,1500);
}
$('text').value=example;count();$('text').oninput=count;
$('example').onclick=()=>{$('text').value=example;count();};
$('engine').onchange=setVoices;
$('voice').onchange=()=>{if($('engine').value==='kokoro')selectedKokoro=$('voice').value;};
$('speed').oninput=()=>{$('speed-value').textContent=Number($('speed').value).toFixed(2)+'×';};
$('generate').onclick=()=>generate(false);$('compare').onclick=()=>generate(true);
(async()=>{try{
  catalog=await api('voices');$('engine').replaceChildren(...catalog.engines.map(e=>new Option(e.name,e.id)));$('engine').value='kokoro';setVoices();
  $('system').textContent=`Procesamiento local en tu Mac · Modelo y voces: ${(catalog.model_bytes/1024**2).toFixed(1)} MB · Pruebas de hasta 1600 caracteres.`;
  const samples=await api('samples');samples.reverse().forEach(render);poll();
}catch(error){$('notice').textContent=error.message;$('generate').disabled=true;$('compare').disabled=true;$('system').textContent='No se pudo conectar al laboratorio. Recarga cuando el backend esté listo.';}})();
