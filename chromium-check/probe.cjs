// One bounded read-only test. HTTP requests cannot start or control it.
const { chromium } = require('playwright');
const fs = require('node:fs');
const url = 'https://api.taiwanlottery.com/TLCAPIWeB/Lottery/LatestBingoResult';
require('node:http').createServer((req,res)=>res.end('ok')).listen(Number(process.env.PORT||10000),'0.0.0.0');
function log(event, details={}) {
  const path='/sys/fs/cgroup/memory.current';
  console.log(JSON.stringify({event,at:new Date().toISOString(),...details,
    memoryMiB:fs.existsSync(path)?Math.round(Number(fs.readFileSync(path))/1048576):null}));
}
async function run(){
  if(Date.now()>Date.parse('2026-12-21T07:15:00Z'))return log('expired');
  const browser=await chromium.launch({headless:true});
  try {
    log('ready',{version:browser.version()});
    const page=await browser.newPage();
    const stop=Date.now()+845000;
    let last=0,count=0;
    while(Date.now()<stop && count<3){
      const response=await page.goto(url,{timeout:15000,waitUntil:'domcontentloaded'});
      const status=response.status(), headers=response.headers();
      log('response',{status,server:headers.server,type:headers['content-type']});
      if(status!==200 || !headers['content-type']?.includes('json'))break;
      const obj=await response.json();
      const row=obj.content?.lotteryBingoLatestPost;
      if(obj.rtCode!==0 || !row)break;
      const nums=row.bigShowOrder.map(Number), order=row.openShowOrder.map(Number), superBall=Number(row.prizeNum.bullEye);
      const ts=Date.parse(row.dDate+'+08:00'), issue=Number(row.drawTerm);
      if(!Number.isInteger(issue)||!Number.isFinite(ts)||ts>Date.now()||nums.length!==20||new Set(nums).size!==20||
         !nums.every(n=>Number.isInteger(n)&&n>=1&&n<=80)||order.length!==20||new Set(order).size!==20||
         !order.every(n=>nums.includes(n))||order[19]!==superBall)break;
      if(issue>last){
        count=issue===last+1?count+1:1;last=issue;
        log('sample',{issue,count,nums,superBall,draw:row.dDate,observedSeconds:(Date.now()-ts)/1000});
      }
      if(count===3)break;
      const delay=Math.max(15000,ts+340000-Date.now());
      if(Date.now()+delay>=stop)break;
      await new Promise(resolve=>setTimeout(resolve,delay));
    }
    log('done',{count});
  }finally{await browser.close()}
}
run().catch(e=>log('failed',{error:e.message.slice(0,800)}));
