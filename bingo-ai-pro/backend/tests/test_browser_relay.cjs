// Run with node --test tests/test_browser_relay.cjs
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const file=process.env.RELAY_TEST_HTML||path.join(__dirname,'../static/distribution.html');
const html=fs.readFileSync(file,'utf8');
const code=html.slice(html.indexOf('// Latest draws and history have independent'),html.indexOf('async function fetchOfficialLatest('));
assert.ok(code.includes('function enqueueOfficialRows'));
const day='2026-12-26',slot=Date.parse(day+'T16:15:00+08:00');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function row(issue,drawTime=new Date(slot).toISOString()){
 return {issue:String(issue),draw_time:drawTime,numbers:Array.from({length:20},(_,i)=>i+1),super_number:19,source:'taiwan_lottery'};
}
function make(){
 const calls=[],timers=new Map();let clock=slot+45000,nextTimer=0;
 class Clock extends Date { static now(){return clock} }
 const ctx=vm.createContext({
  Date:Clock,AbortController,console:{warn(){}},load:{},dateEl:{value:day},
  document:{getElementById:()=>({textContent:''})},localDate:()=>day,
  currentDrawSlot:()=>slot,matchesSlot:(d,_day,t)=>Date.parse(d.draw_time)===t&&d.issue==='115072988',
  setTimeout:(fn,ms)=>{const id=++nextTimer;timers.set(id,{fn,at:clock+ms});return id},
  clearTimeout:id=>timers.delete(id),
  fetch:(url,opt)=>new Promise(resolve=>calls.push({url,body:JSON.parse(opt.body),resolve}))
 });
 vm.runInContext('const officialSyncSignatures=new Map(),savedByDay=new Map();function showSavedDay(){};\n'+code,ctx);
 function enqueue(rows,urgent=false){ctx.rows=rows;ctx.urgent=urgent;vm.runInContext('enqueueOfficialRows(dateEl.value,rows,urgent)',ctx)}
 function state(expr){return vm.runInContext(expr,ctx)}
 function respond(index,status=200,saved=calls[index].body.draws.length){
  calls[index].resolve({ok:status===200,status,json:async()=>({status:status===200?'ok':'error',saved})});
 }
 async function advance(ms){clock+=ms;const due=[...timers.entries()].filter(([,t])=>t.at<=clock);for(const [id,t] of due)if(timers.delete(id))t.fn();await flush()}
 return {calls,ctx,enqueue,state,respond,advance};
}
test('current single-row write is not blocked by history; history is bounded',async()=>{
 const t=make();
 t.enqueue(Array.from({length:17},(_,i)=>row(115072950+i,new Date(slot-300000).toISOString())));
 assert.equal(t.calls.length,1);assert.equal(t.calls[0].body.lane,'history');assert.equal(t.calls[0].body.draws.length,8);
 t.enqueue([row(115072988)],true);
 assert.equal(t.calls.length,2);assert.equal(t.calls[1].body.lane,'latest');assert.equal(t.calls[1].body.draws.length,1);
 t.respond(1);await flush();assert.equal(t.state("savedByDay.get(dateEl.value).has(115072988)"),true);
 t.respond(0);await flush();assert.equal(t.calls[2].body.draws.length,8);
 t.respond(2);await flush();assert.equal(t.calls[3].body.draws.length,1);
 t.respond(3);await flush();assert.equal(t.state('relayPending.size'),0);
});
test('matching committed official rows are skipped; backup and changed data are not',async()=>{
 const t=make(),a=row(115072987,new Date(slot-300000).toISOString()),b=row(115072986,new Date(slot-600000).toISOString());
 t.ctx.load.serverDate=day;t.ctx.load.serverPayload={draws:[{...a,draw_time:a.draw_time.replace('T',' ').replace('.000Z','+00'),source:'taiwan_lottery_browser',read_storage:'cloud',numbers:[...a.numbers].reverse()},{...b,source:'auzo',read_storage:'cloud'}]};
 t.enqueue([a,b]);assert.equal(t.calls.length,1);assert.deepEqual(t.calls[0].body.draws.map(x=>x.issue),[b.issue]);
 t.respond(0);await flush();assert.equal(t.state('savedByDay.get(dateEl.value).size'),2);
});
test('history failure backoff is independent of urgent save; invalid ack is retried',async()=>{
 const t=make();
 t.enqueue([row(115072987,new Date(slot-300000).toISOString())]);t.respond(0,503);await flush();
 assert.equal(t.calls.length,1);
 t.enqueue([row(115072988)],true);assert.equal(t.calls[1].body.lane,'latest');
 t.respond(1,200,0);await flush();assert.equal(t.state('officialSyncSignatures.size'),0);
 await t.advance(4999);assert.equal(t.calls.length,2);
 await t.advance(1);assert.equal(t.calls.length,3);assert.equal(t.calls[2].body.lane,'latest');
 t.respond(2);await flush();assert.equal(t.state('officialSyncSignatures.size'),1);
 await t.advance(25000);assert.equal(t.calls[3].body.lane,'history');
 t.respond(3);await flush();assert.equal(t.state('relayPending.size'),0);
});
test('duplicate active row is not submitted twice; invalid super/partial rows are rejected',async()=>{
 const t=make(),a=row(115072988);
 t.enqueue([a],true);t.enqueue([a],true);
 t.enqueue([{...row(115072987),numbers:[1,2]},{...row(115072986),super_number:80}]);
 assert.equal(t.calls.length,1);
 t.respond(0);await flush();t.enqueue([a],true);assert.equal(t.calls.length,1);
});
test('rate-limited relay backs off for one minute without suppressing history lane',async()=>{
 const t=make();
 t.enqueue([row(115072988)],true);t.respond(0,429);await flush();
 t.enqueue([row(115072987,new Date(slot-300000).toISOString())]);
 assert.equal(t.calls[1].body.lane,'history');t.respond(1);await flush();
 await t.advance(59999);assert.equal(t.calls.length,2);
 await t.advance(1);assert.equal(t.calls[2].body.lane,'latest');
 t.respond(2);await flush();
});

test('SQLite fallback rows cannot suppress cloud relay retries',async()=>{
 const t=make(),a=row(115072988);
 t.ctx.load.serverDate=day;
 t.ctx.load.serverPayload={draws:[{...a,source:'taiwan_lottery_browser',read_storage:'sqlite'}]};
 t.enqueue([a],true);
 assert.equal(t.calls.length,1);
 t.respond(0);await flush();assert.equal(t.state('relayPending.size'),0);
});
