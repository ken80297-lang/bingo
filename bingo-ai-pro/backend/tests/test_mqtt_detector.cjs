// Offline clock/transport tests for the production detector. No network or live DB.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const html=fs.readFileSync(process.env.DETECTOR_TEST_HTML||path.join(__dirname,'../static/distribution.html'),'utf8');
const code=html.slice(html.indexOf('// The latest-result clock is independent'),html.indexOf('async function load()'));
const recover=html.slice(html.indexOf('function recoverBoard(){'),html.indexOf('setInterval(recoverBoard,15000)'));
const day='2026-12-26',slot=Date.parse(day+'T20:50:00+08:00'),issue=115073043;
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function row(offset=0){return {issue:String(issue+offset),draw_time:new Date(slot+offset*300000).toISOString(),numbers:Array.from({length:20},(_,i)=>i+1),super_number:19}}
function make({available=Infinity}={}){
 let clock=slot,serial=0;const timers=new Map(),calls=[],paints=[],writes=[],responses=[];
 class Clock extends Date{static now(){return clock}}
 const ctx=vm.createContext({Date:Clock,console:{warn(){}},dateEl:{value:day},document:{hidden:false},
  localDate:()=>day,scheduledOfficialDrawTime:(i)=>new Date(slot+(Number(i)-issue)*300000).toISOString(),
  officialHistoryCache:new Map(),officialHistoryInFlight:new Map(),load:{},pumpOfficialRelay(){},
  enqueueOfficialRows:(_day,rows,urgent)=>writes.push({clock:clock-slot,rows,urgent}),
  paintBoard:()=>paints.push(clock-slot),
  fetchOfficialLatest:async()=>{calls.push(clock-slot);const r=responses.shift();if(r instanceof Error)throw r;if(r!==undefined)return r;return clock-slot>=available?row(Math.floor((clock-slot)/300000)):row(Math.floor((clock-slot)/300000)-1)},
  setTimeout:(fn,ms)=>{const id=++serial;timers.set(id,{fn,at:clock+ms});return id},
  clearTimeout:id=>timers.delete(id)
 });
 vm.runInContext(code+recover,ctx);
 const state=expr=>vm.runInContext(expr,ctx);
 async function advance(target){
  const until=slot+target;assert.ok(until>=clock);
  for(let steps=0;steps<1000;steps++){
   const entry=[...timers].sort((a,b)=>a[1].at-b[1].at)[0];
   if(!entry||entry[1].at>until){clock=until;await flush();return;}
   clock=Math.max(clock,entry[1].at);timers.delete(entry[0]);entry[1].fn();await flush();
  }
  throw Error('timer loop')
 }
 async function jump(target){clock=slot+target;await flush()}
 async function start(){await state('detectLatest()');await flush()}
 async function notice(){ctx.noticeTime=clock;await state('lastMqttNotice={slot:currentDrawSlot(dateEl.value,noticeTime),at:noticeTime}; detectLatest(false,lastMqttNotice.slot)');await flush()}
 async function visibility(hidden){ctx.document.hidden=hidden;state('recoverBoard()');await flush()}
 return {calls,paints,writes,responses,advance,jump,start,notice,visibility,state,ctx};
}
test('normal 40s first check and 10s polling stay unchanged',async()=>{
 const t=make();await t.start();await t.advance(65000);assert.deepEqual(t.calls,[40000,50000,60000])
});
test('stale MQTT triggers exactly one 3s retry and preserves regular schedule',async()=>{
 const t=make();await t.start();await t.advance(61000);await t.notice();await t.advance(80000);
 assert.deepEqual(t.calls,[40000,50000,60000,61000,64000,70000,80000]);
 assert.equal(t.state("detectorEvents.filter(e=>e.trigger==='mqtt_retry').length"),1);
 assert.equal(t.state('mqttRetry'),null);
});
test('candidate catches result on 64s, old next regular poll would be 70s',async()=>{
 const t=make({available:63000});await t.start();await t.advance(61000);await t.notice();await t.advance(80000);
 assert.deepEqual(t.calls,[40000,50000,60000,61000,64000]);assert.equal(t.state("detectorEvents.at(-1).trigger"),'mqtt_retry');
 assert.equal(t.state("detectorEvents.at(-1).paint_ms"),64000);
 assert.equal(t.writes.filter(w=>w.urgent&&w.rows[0].issue===String(issue)).length,1);
});
test('ordinary poll sooner than +3s replaces supplemental request',async()=>{
 const t=make({available:69000});await t.start();await t.advance(67500);await t.notice();await t.advance(80000);
 assert.deepEqual(t.calls,[40000,50000,60000,67500,70000]);assert.equal(t.state("detectorEvents.at(-1).trigger"),'poll');
});
test('fresh immediately on MQTT needs no supplemental request',async()=>{
 const t=make({available:61000});await t.start();await t.advance(61000);await t.notice();await t.advance(80000);
 assert.deepEqual(t.calls,[40000,50000,60000,61000]);assert.equal(t.state("detectorEvents.at(-1).trigger"),'mqtt')
});
for(const status of [403,429])test('MQTT HTTP '+status+' honors backoff without extra requests',async()=>{
 const t=make();await t.start();await t.advance(61000);t.responses.push(Object.assign(new Error('denied'),{status}));await t.notice();
 await t.advance(299000);assert.deepEqual(t.calls,[40000,50000,60000,61000]);assert.equal(t.state('mqttRetry'),null);
 await t.advance(340000);assert.equal(t.calls.at(-1),340000);
});
test('403 on supplemental request also backs off',async()=>{
 const t=make();await t.start();await t.advance(61000);await t.notice();t.responses.push(Object.assign(new Error('denied'),{status:403}));await t.advance(299000);
 assert.deepEqual(t.calls,[40000,50000,60000,61000,64000]);assert.equal(t.state('mqttRetry'),null);
});
test('hidden page cancels pending retry; resumed overdue schedule polls once, no catch-up burst',async()=>{
 const t=make();await t.start();await t.advance(61000);await t.notice();await t.advance(62000);
 await t.visibility(true);await t.jump(85000);await t.visibility(false);
 assert.deepEqual(t.calls,[40000,50000,60000,61000,85000]);assert.equal(t.state("detectorEvents.at(-1).trigger"),'poll');
 await t.advance(95000);assert.equal(t.calls.at(-1),95000);
});
test('suspended timer cannot carry retry into next slot',async()=>{
 const t=make();await t.start();await t.advance(61000);await t.notice();await t.jump(310000);await t.visibility(false);
 assert.equal(t.calls.at(-1),61000);assert.equal(t.state('mqttRetry'),null);await t.advance(340000);assert.equal(t.calls.at(-1),340000)
});
test('repeated signal within slot does not schedule a second retry',async()=>{
 const t=make();await t.start();await t.advance(61000);await t.notice();await t.advance(64000);await t.advance(65000);await t.notice();await t.advance(80000);
 assert.equal(t.state("detectorEvents.filter(e=>e.trigger==='mqtt_retry').length"),1);
});
test('ordinary timeout does not arm MQTT retry',async()=>{
 const t=make();await t.start();await t.advance(61000);t.responses.push(Object.assign(new Error('timeout'),{name:'AbortError'}));await t.notice();await t.advance(70000);
 assert.deepEqual(t.calls,[40000,50000,60000,61000,70000]);assert.equal(t.state('mqttRetry'),null);
});
