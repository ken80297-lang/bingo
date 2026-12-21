const fs=require('node:fs'),{spawn}=require('node:child_process');
require('node:http').createServer((q,r)=>r.end('ok')).listen(Number(process.env.PORT||10000),'0.0.0.0');
const wf=require('./Bingo-API.json');
wf.id='BingoProbe122226';
function run(args){
 return new Promise((resolve,reject)=>{
  let output='';
  const child=spawn('n8n',args,{timeout:150000});
  child.stdout.on('data',d=>output+=d);
  child.stderr.on('data',d=>output+=d);
  child.on('error',reject);
  child.on('close',code=>{
    console.log('STEP',args[0],code);
    const clean=output.split('\n').filter(l=>!/cookie|token|password|encryption|secret|authorization/i.test(l)).join('\n');
    console.log(clean.slice(-1600));
    if(code===0)resolve();else reject(new Error('CLI failed'));
  });
 });
}
async function main(){
 if(Date.now()>Date.parse('2026-12-22T02:00:00+08:00'))return;
 fs.writeFileSync('/tmp/probe.json',JSON.stringify(wf));
 await run(['--version']);
 await run(['import:workflow','--input=/tmp/probe.json']);
 await run(['execute','--id='+wf.id]);
 console.log('TEST_COMPLETE');
}
main().catch(e=>console.error(e.message));