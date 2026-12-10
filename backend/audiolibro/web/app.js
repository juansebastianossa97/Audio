import {Reader} from './player.js';
const $=id=>document.getElementById(id);
const tell=text=>{$('notice').textContent=text;};
export async function api(path,method='GET',body){
  const options={method};if(body!==undefined){options.body=body instanceof FormData?body:JSON.stringify(body);if(!(body instanceof FormData))options.headers={'Content-Type':'application/json'};}
  const response=await fetch(path,options);const data=await response.json();
  if(!response.ok){const error=new Error(typeof data.detail==='string'?data.detail:'Revisa los datos e inténtalo de nuevo.');error.status=response.status;throw error;}return data;
}
const drafts=new Map();
const reader=new Reader($('audio'),api,text=>{$('save-state').textContent=text;});
let fragmentSignature='',versionSignature='',renderedNarration='';
let book=null,pages=[],reading=null,refreshTimer=null,routeSerial=0;
const labels={partial:'Audio parcial',pending:'Pendiente',processing:'Procesando',queued:'En cola',ready:'Audio listo',error:'Error',text_ready:'Texto listo',audio_ready:'Audio anterior listo'};
const e=(tag,text,cls)=>{const n=document.createElement(tag);n.textContent=text;if(cls)n.className=cls;return n;};
function button(text,fn,secondary=true){const b=e('button',text,secondary?'secondary':'');b.type='button';b.onclick=()=>Promise.resolve().then(fn).catch(err=>tell(err.message));return b;}
function voiceOptions(){const v=$('engine').value==='kokoro'?[['ef_dora','Dora'],['em_alex','Alex'],['em_santa','Santa']]:[['Paulina (Enhanced)','Paulina mejorada']];$('voice').replaceChildren(...v.map(([id,name])=>new Option(name,id)));}
function voiceSettings(settings){$('engine').value=settings.engine;voiceOptions();$('voice').value=settings.voice;$('speed').value=settings.speed;$('speed-value').textContent=Number(settings.speed).toFixed(2)+'×';}
$('engine').onchange=voiceOptions;$('speed').oninput=()=>{$('speed-value').textContent=Number($('speed').value).toFixed(2)+'×';};
async function route(){
  const serial=++routeSerial;clearTimeout(refreshTimer);await reader.stop();if(serial!==routeSerial)return;
  tell('');$('save-state').textContent='';book=null;reading=null;pages=[];
  const id=location.hash.slice(1);$('book').hidden=!id;$('library').hidden=!!id;
  try{
    const books=await api('/reading/books');if(serial!==routeSerial)return;
    if(!id){renderLibrary(books);return;}
    book=books.find(b=>b.id===id);if(!book){location.hash='';return;}
    $('book-title').textContent=book.title;$('book-author').textContent=book.author;
    $('playing').textContent='Elige una narración para escuchar.';$('export-result').replaceChildren();
    pages=await api(`/books/${id}/pages`);if(serial!==routeSerial)return;renderPages();
    reading=await api(`/books/${id}/reading`);if(serial!==routeSerial)return;
    voiceSettings(reading.settings);renderReading();await renderChapters();
    $('pages-section').open=!reading.narration;$('narration-settings').open=!reading.narration;
    scheduleRefresh(serial);
  }catch(error){tell(error.message);}
}
function renderLibrary(books){
  $('books').replaceChildren();if(!books.length)$('books').append(e('p','Crea tu primer libro e importa un PDF o fotografías.','muted'));
  for(const b of books){const card=e('a','', 'panel');card.href='#'+b.id;card.append(e('h2',b.title),e('p',b.author||'Sin autor'));
    const p=b.listening;card.append(e('span',{not_started:'Sin comenzar',in_progress:'En progreso',finished:'Terminado'}[p.state],'tag'));
    card.append(e('p',`${b.page_count} páginas${p.page_number?' · Última escucha: página '+p.page_number:''}`));
    card.append(e('p',p.percent==null?'Porcentaje disponible al completar la narración.':`${p.percent}% escuchado`));$('books').append(card);}
}
function renderReading(){
  const n=reading.narration,progress=reading.listening.progress;
  $('listen').hidden=!n;
  const nextVersionSignature=JSON.stringify(reading.versions);
  if(nextVersionSignature!==versionSignature){$('versions').replaceChildren(...reading.versions.map(v=>new Option(`${v.config.voice} · ${v.config.speed??'—'}× · ${new Date(v.created_at).toLocaleString()}`,v.id)));versionSignature=nextVersionSignature;}
  if(!n)return;
  if(renderedNarration!==n.id){$('versions').value=n.id;renderedNarration=n.id;}
  $('narration-status').textContent=`${labels[n.status]} · ${n.ready_count}/${n.total_count}`;
  $('resume').textContent=progress?`Continuar escuchando — Página ${progress.page_number}`:'Escuchar libro';
  const resumeItem=progress?n.items.find(i=>i.id===progress.fragment_id):n.items[0];$('resume').disabled=resumeItem?.status!=='ready';$('restart').disabled=n.items[0]?.status!=='ready';
  $('resume-info').textContent=!n.is_current?'Esta versión corresponde a un texto u orden anterior. Genera una nueva narración para incorporar tus cambios.':progress?.restoration||`Voz: ${n.config.voice} · Velocidad: ${n.config.speed??'original'}×`;
  $('percent').textContent=reading.listening.percent==null?'Narración incompleta o antigua: todavía no mostramos un porcentaje.':`${reading.listening.percent}% escuchado${reading.listening.state==='finished'?' · Terminado':''}`;
  $('retry').hidden=!n.items.some(i=>['pending','error'].includes(i.status));
  const signature=JSON.stringify(n.items.map(i=>[i.id,i.status,i.error]));
  if(signature!==fragmentSignature){
  fragmentSignature=signature;
  const fragmentContainer=$('fragments');fragmentContainer.replaceChildren();
  for(const item of n.items){const row=e('div','','fragment');row.append(e('span',`Página ${item.page_number} · Fragmento ${item.ordinal+1} · ${labels[item.status]}${item.error?' · '+item.error:''}`));
    if(item.status==='ready')row.append(button('Escuchar',()=>reader.start(book.id,n,{fragment_id:item.id,seconds:0},false,true)));
    else if(item.status==='error')row.append(button('Reintentar',async()=>{await api(`/narrations/${n.id}/retry?fragment_id=${item.id}`,'POST');await refreshReading();}));fragmentContainer.append(row);}
  }
  if(reader.context?.narration.id===n.id)reader.context.narration=n;
}
async function refreshReading(){if(!book)return;const id=book.id;const value=await api(`/books/${id}/reading`);if(book?.id!==id)return;reading=value;renderReading();}
function scheduleRefresh(serial){refreshTimer=setTimeout(async()=>{
  if(serial!==routeSerial||!book)return;
  try{
    await refreshReading();
    if(pages.some(p=>p.status==='processing')){const updated=await api(`/books/${book.id}/pages`);if(serial!==routeSerial)return;pages=updated;renderPages();}
  }catch(error){tell('No se pudo actualizar el estado. '+error.message);}
  if(serial===routeSerial)scheduleRefresh(serial);
},2500);}
function renderPages(){
  $('pages').replaceChildren();$('last').value=pages.length||1;$('last').max=pages.length;$('first').max=pages.length;
  for(const [index,page] of pages.entries()){
    const block=e('article','','page');block.append(e('h3',`Página ${page.position}`),e('p',`${labels[page.status]||page.status} · ${page.approved?'Texto aprobado':'Pendiente de revisión'}`,'muted'));
    if(page.image){const img=document.createElement('img');img.src='/files/'+page.image;img.alt=`Original de la página ${page.position}`;block.append(img);}
    if(page.error)block.append(e('p',page.error));
    const textarea=document.createElement('textarea');textarea.value=drafts.get(page.id)??page.text;textarea.oninput=()=>drafts.set(page.id,textarea.value);textarea.setAttribute('aria-label',`Texto de página ${page.position}`);textarea.disabled=page.status==='processing';block.append(textarea);
    const actions=e('div','','actions');
    const save=async approved=>{await api(`/pages/${page.id}/text`,'PUT',{text:textarea.value,approved});page.text=textarea.value;drafts.delete(page.id);page.approved=approved;page.status='text_ready';renderPages();await refreshReading();tell(approved?'Texto guardado y aprobado.':'Borrador guardado.');};
    actions.append(button('Guardar borrador',()=>save(false)),button('Aprobar texto',()=>save(true),false),button('Repetir OCR',async()=>{await api(`/pages/${page.id}/ocr`,'POST');page.status='processing';renderPages();}));
    if(index>0)actions.append(button('Subir',async()=>{const ids=pages.map(p=>p.id);[ids[index-1],ids[index]]=[ids[index],ids[index-1]];await api(`/books/${book.id}/order`,'PUT',{ids});pages=await api(`/books/${book.id}/pages`);renderPages();await refreshReading();}));
    if(index<pages.length-1)actions.append(button('Bajar',async()=>{const ids=pages.map(p=>p.id);[ids[index],ids[index+1]]=[ids[index+1],ids[index]];await api(`/books/${book.id}/order`,'PUT',{ids});pages=await api(`/books/${book.id}/pages`);renderPages();await refreshReading();}));
    block.append(actions);$('pages').append(block);
  }
}
async function upload(kind){const control=$(kind),file=control.files[0];if(!file||!book)return;
  const id=book.id,form=new FormData();form.append('file',file);if(kind==='photo'){form.append('capture_id',crypto.randomUUID());form.append('split',$('split').checked);}
  control.disabled=true;tell('Importando…');try{const added=await api(`/books/${id}/${kind==='pdf'?'pdf':'pages'}`,'POST',form);
    if(kind==='photo')for(const p of added)await api(`/pages/${p.id}/ocr`,'POST');
    if(book?.id===id){pages=await api(`/books/${id}/pages`);renderPages();tell('Importado. Revisa y aprueba el texto antes de narrar.');}
  }catch(error){tell(error.message);}finally{control.disabled=false;control.value='';}}
$('pdf').onchange=()=>upload('pdf');$('photo').onchange=()=>upload('photo');
$('create').onsubmit=async event=>{event.preventDefault();try{const b=await api('/books','POST',{title:$('title').value,author:$('author').value});$('create').reset();location.hash=b.id;}catch(error){tell(error.message);}};
$('resume').onclick=()=>reader.start(book.id,reading.narration,reading.listening.progress).catch(e=>tell(e.message));
$('restart').onclick=()=>reader.start(book.id,reading.narration,null,true).catch(e=>tell(e.message));
$('previous').onclick=()=>reader.move(-1).catch(e=>tell(e.message));$('next').onclick=()=>reader.move(1).catch(e=>tell(e.message));$('back10').onclick=()=>reader.seek(-10);$('forward10').onclick=()=>reader.seek(10);
$('generate').onclick=async()=>{if(!book)return;const id=book.id,settings={engine:$('engine').value,voice:$('voice').value,speed:Number($('speed').value)};$('generate').disabled=true;try{await reader.stop();if(book?.id!==id)return;const result=await api(`/books/${id}/narrations`,'POST',settings);if(book?.id!==id)return;await refreshReading();tell(`Narración preparada: ${result.ready_count} fragmentos reutilizados de ${result.total_count}.`);}catch(e){tell(e.message);}finally{$('generate').disabled=false;}};
$('retry').onclick=async()=>{try{await api(`/narrations/${reading.narration.id}/retry`,'POST');await refreshReading();}catch(e){tell(e.message);}};
$('activate').onclick=async()=>{if(!book)return;const id=book.id,nid=$('versions').value;try{await reader.stop();if(book?.id!==id)return;await api(`/books/${id}/narration`,'PUT',{narration_id:nid});if(book?.id!==id)return;await refreshReading();await renderChapters();tell('Versión seleccionada. Se conserva el progreso de las demás versiones.');}catch(e){tell(e.message);}};
async function exportAudio(range){if(!reading?.narration){tell('Genera una narración primero.');return;}const id=book.id;try{let result=await api(`/narrations/${reading.narration.id}/export`,'POST',range);$('export-result').textContent='Preparando M4A…';while(result.status==='processing'){await new Promise(r=>setTimeout(r,1000));result=await api('/exports/'+result.id);}if(book?.id!==id)return;if(result.status==='error')throw new Error(result.error);const a=e('a','Descargar M4A');a.href='/files/'+result.path;a.download=book.title+'.m4a';$('export-result').replaceChildren(a);}catch(e){tell(e.message);}}
const range=()=>({first:Number($('first').value),last:Number($('last').value)});
$('export-all').onclick=()=>exportAudio({});$('export-range').onclick=()=>exportAudio(range());
async function renderChapters(){const id=book.id;const chapters=await api(`/books/${id}/chapters`);if(book?.id!==id)return;$('chapters').replaceChildren();for(const chapter of chapters){const manifest=reading?.narration?.items;const first=manifest?manifest.find(p=>p.page_id===chapter.start_page)?.page_number:pages.find(p=>p.id===chapter.start_page)?.position,last=manifest?manifest.find(p=>p.page_id===chapter.end_page)?.page_number:pages.find(p=>p.id===chapter.end_page)?.position;const row=e('div','','chapter');row.append(e('span',`${chapter.title} · ${first??'?'}–${last??'?'}`));if(first&&last)row.append(button('Exportar capítulo',()=>exportAudio({first,last})));$('chapters').append(row);}}
$('chapter-save').onclick=async()=>{try{const r=range(),first=pages.find(p=>p.position===r.first),last=pages.find(p=>p.position===r.last);if(!first||!last)throw new Error('Selecciona un rango de páginas válido.');await api(`/books/${book.id}/chapters`,'POST',{title:$('chapter-title').value,start_page:first.id,end_page:last.id});$('chapter-title').value='';await renderChapters();}catch(e){tell(e.message);}};
window.addEventListener('hashchange',route);route();
