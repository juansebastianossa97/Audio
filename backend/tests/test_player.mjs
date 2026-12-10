// Unit tests for save ordering. No browser automation or real media is mocked as an E2E check.
import {readFile} from 'node:fs/promises';
import assert from 'node:assert/strict';
import test from 'node:test';
const source=await readFile(new URL('../audiolibro/web/player.js',import.meta.url),'utf8');
const {Reader}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
globalThis.document={addEventListener(){}};globalThis.window={addEventListener(){}};
const originalInterval=globalThis.setInterval;globalThis.setInterval=()=>0;
function player(api){
  const audio={currentTime:1.2345,paused:true,ended:false,addEventListener(){},pause(){this.paused=true;}};
  const r=new Reader(audio,api,()=>{});
  r.context={book:'book-a',token:'session-a',sequence:0,index:0,narration:{id:'n-a',items:[{id:'f-a',duration:10}]}};
  return r;
}
test('saves fractional seconds, avoids identical writes, newer seeking may go backwards',async()=>{
  const calls=[];const r=player(async(...args)=>{calls.push(args);return {accepted:true};});
  await r.save();await r.save();assert.equal(calls.length,1);assert.equal(calls[0][2].seconds,1.2345);
  r.audio.currentTime=.25;await r.save();assert.equal(calls[1][2].seconds,.25);assert.equal(calls[1][2].sequence,2);
});
test('captured updates keep their original book and sequence when context changes',async()=>{
  const calls=[];const r=player(async(...args)=>{calls.push(args);return {accepted:true};});
  const first=r.save();r.context.book='book-b';r.context.token='session-b';r.context.sequence=0;
  r.audio.currentTime=3;const second=r.save();await Promise.all([first,second]);
  assert.deepEqual(calls.map(c=>c[0]),['/books/book-a/progress','/books/book-b/progress']);
  assert.equal(calls[0][2].token,'session-a');assert.equal(calls[1][2].token,'session-b');
});
test('temporary failure keeps the latest update for a retry; fenced session pauses',async()=>{
  let fail=true;const r=player(async()=>{if(fail)throw new Error('offline');return {accepted:true};});
  await r.save();assert.ok(r.pending);fail=false;await r.flush();assert.equal(r.pending,null);
  const fenced=player(async()=>{const error=new Error('new session');error.status=409;throw error;});
  fenced.audio.paused=false;await fenced.save();assert.equal(fenced.context,null);assert.equal(fenced.audio.paused,true);
});
test.after(()=>{globalThis.setInterval=originalInterval;});
