import assert from 'node:assert/strict';
import test from 'node:test';
import worker from './worker.mjs';
const invoke=(path,method='POST',auth='Bearer test')=>worker.fetch(
  new Request('https://example.test'+path,{method,headers:{Authorization:auth}}),{PROBE_TOKEN:'test'});
let calls=[];
globalThis.fetch=async(url,opts)=>{
  calls.push({url:String(url),opts});
  if(String(url).endsWith('LatestBingoResult')) {
    return Response.json({rtCode:0,content:{lotteryBingoLatestPost:{
      drawTerm:115073429,bigShowOrder:Array.from({length:20},(_,i)=>String(i+1)),
      prizeNum:{bullEye:19}}}});
  }
  return new Response('Forbidden',{status:403});
};
test('readiness and auth never fetch upstream',async()=>{
  assert.equal((await invoke('/health','GET')).status,200);
  assert.equal((await invoke('/probe/latest','POST','wrong')).status,401);
  assert.equal(calls.length,0);
});
test('latest validates full row and coalesces repeat',async()=>{
  const x=await (await invoke('/probe/latest')).json();
  assert.equal(x.status,'ok'); assert.equal(x.latest.issue,'115073429');
  assert.equal(x.latest.super_number,19); assert.equal(x.latest.numbers.length,20);
  const y=await (await invoke('/probe/latest')).json();
  assert.equal(y.cache_hit,true); assert.equal(calls.length,1);
});
test('daily HTTP 403 reported and no automatic retry',async()=>{
  const x=await (await invoke('/probe/daily')).json();
  assert.equal(x.upstream_status,403);assert.equal(x.stop,true);
  const y=await (await invoke('/probe/daily')).json();
  assert.equal(y.cache_hit,true); assert.equal(calls.length,2);
  assert.match(calls[1].url,/pageSize=203/);
});
