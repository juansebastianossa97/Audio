// Playback owns an immutable book/narration/session context. UI navigation cannot
// relabel an in-flight save. Server token + sequence fences stale tabs/requests.
export class Reader {
  constructor(audio, api, message) {
    this.audio=audio;this.api=api;this.message=message;this.context=null;this.switching=false;
    this.lastSignature='';this.chain=Promise.resolve();this.pending=null;this.serial=0;
    audio.addEventListener('pause',()=>{if(!this.switching&&!audio.ended)this.save();});
    audio.addEventListener('seeked',()=>{if(!this.switching)this.save();});
    audio.addEventListener('ended',()=>this.ended().catch(e=>message(e.message)));
    audio.addEventListener('error',()=>{if(this.context)message('No se pudo reproducir este archivo. Reintenta el fragmento o recarga.');});
    setInterval(()=>{if(!audio.paused)this.save();else if(this.pending)this.flush();},5000);
    document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden')this.beacon();});
    window.addEventListener('pagehide',()=>this.beacon());
  }
  snapshot(status='in_progress') {
    const c=this.context;if(!c||this.switching)return null;
    const item=c.narration.items[c.index];
    const seconds=Math.min(Number.isFinite(this.audio.currentTime)?this.audio.currentTime:0,item.duration);
    return {book:c.book,narration_id:c.narration.id,fragment_id:item.id,seconds,status,token:c.token};
  }
  save(status='in_progress') {
    const value=this.snapshot(status);if(!value)return this.chain;
    const signature=JSON.stringify(value);
    if(signature===this.lastSignature)return this.pending?this.flush():this.chain;
    this.lastSignature=signature;
    this.pending={...value,sequence:++this.context.sequence};
    return this.flush();
  }
  flush() {
    const captured=this.pending;if(!captured)return this.chain;
    this.chain=this.chain.catch(()=>{}).then(async()=>{
      // Newer snapshots supersede this one, but never mutate its book association.
      if(this.pending&&captured.token===this.pending.token&&captured.sequence<this.pending.sequence)return;
      try {
        await this.api(`/books/${captured.book}/progress`,'POST',captured);
        if(this.pending===captured)this.pending=null;
        this.message('Posición guardada en tu Mac.');
      }catch(error){
        if(error.status===409){
          if(this.context?.token===captured.token){this.switching=true;this.audio.pause();this.switching=false;this.context=null;}
          if(this.pending===captured)this.pending=null;
          this.message(error.message+' Pulsa Continuar para retomar aquí.');
        }else this.message('No se pudo guardar. Reintentaremos al recuperar la conexión.');
      }
    });
    return this.chain;
  }
  beacon() {
    const value=this.snapshot();if(!value)return;
    // Do not overwrite a finished position with in_progress on pagehide.
    if(this.audio.ended&&this.context.index===this.context.narration.items.length-1)value.status='finished';
    const payload={...value,sequence:++this.context.sequence};
    const body=new Blob([JSON.stringify(payload)],{type:'application/json'});
    if(!navigator.sendBeacon(`/books/${value.book}/progress`,body)){
      fetch(`/books/${value.book}/progress`,{method:'POST',body,keepalive:true}).catch(()=>{});
    }
  }
  async stop() {
    await this.save(this.audio.ended&&this.context?.index===this.context?.narration.items.length-1?'finished':'in_progress');
    // Preserve a failed save for retry even after navigating to another book.
    if(this.pending)this.beacon();
    this.switching=true;this.audio.pause();this.audio.removeAttribute('src');this.audio.load();
    this.context=null;this.switching=false;this.serial++;
    document.getElementById('playing').textContent='Elige una narración para escuchar.';
    if(!this.pending)this.message('');
  }
  async start(book,narration,progress,fromBeginning=false,explicit=false) {
    await this.stop();
    const serial=++this.serial;
    const session=await this.api(`/books/${book}/listening-session`,'POST',{narration_id:narration.id});
    if(serial!==this.serial)return;
    const resume=fromBeginning?null:(explicit?progress:(session.progress||progress));
    let index=resume?narration.items.findIndex(i=>i.id===resume.fragment_id):0;
    if(index<0)index=0;
    if(narration.items[index]?.status!=='ready')throw new Error('El fragmento guardado todavía no está listo. Genera o reintenta antes de continuar.');
    this.context={book,narration,index,token:session.token,sequence:0};this.lastSignature='';
    await this.load(index,resume?.seconds||0);
  }
  async load(index,seconds=0) {
    const c=this.context;if(!c)return;
    const item=c.narration.items[index];
    if(!item||item.status!=='ready'){this.message('El siguiente fragmento todavía no está listo. No se saltó ninguna página.');return;}
    this.switching=true;this.audio.pause();c.index=index;this.audio.src=item.url;
    document.getElementById('playing').textContent=`Página ${item.page_number} · Fragmento ${item.ordinal+1} · ${c.narration.config.voice}`;
    await new Promise((resolve,reject)=>{
      const loaded=()=>{cleanup();resolve();};const failed=()=>{cleanup();reject(new Error('No se pudo cargar el audio.'));};
      const cleanup=()=>{clearTimeout(timer);this.audio.removeEventListener('loadedmetadata',loaded);this.audio.removeEventListener('error',failed);};
      const timer=setTimeout(failed,15000);
      this.audio.addEventListener('loadedmetadata',loaded,{once:true});this.audio.addEventListener('error',failed,{once:true});this.audio.load();
    }).catch(e=>{this.switching=false;throw e;});
    if(this.context!==c)return;
    this.audio.currentTime=Math.min(seconds,Math.max(0,this.audio.duration-.05));this.switching=false;
    await this.save();
    try{await this.audio.play();}catch{this.message('Pulsa reproducir para escuchar desde la posición guardada.');}
  }
  async move(delta) {if(!this.context)return;await this.save();await this.load(this.context.index+delta);}
  seek(delta){if(this.context)this.audio.currentTime=Math.max(0,Math.min(this.audio.duration,this.audio.currentTime+delta));}
  async ended(){
    const c=this.context;if(!c)return;
    const final=c.index===c.narration.items.length-1;
    await this.save(final&&c.narration.status==='ready'&&c.narration.is_current?'finished':'in_progress');
    if(!final)await this.load(c.index+1);else this.message(c.narration.is_current?'Libro terminado. Progreso guardado.':'Terminaste esta versión anterior del libro.');
  }
}
