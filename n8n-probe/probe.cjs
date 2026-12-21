const fs=require('node:fs'),{spawn}=require('node:child_process');
require('node:http').createServer((q,r)=>r.end('ok')).listen(Number(process.env.PORT||10000),'0.0.0.0');
const wf=require('./Bingo-API.json');
wf.id='BingoProbe122226';
function run(args){
 return new Promise((resolve,reject)=>{
  let output='';
  const child=spawn('n8n',args,{timeout:260000,env:{...process.env,N8N_LOG_LEVEL:'info',EXECUTIONS_DATA_SAVE_MANUAL_EXECUTIONS:'true',EXECUTIONS_DATA_SAVE_ON_SUCCESS:'all'}});
  child.stdout.on('data',d=>output+=d);
  child.stderr.on('data',d=>output+=d);
  child.on('error',reject);
  child.on('close',code=>{
    console.log('STEP',args[0],code);
    const clean=output.split('\n').filter(l=>!/cookie|token|password|encryption|secret|authorization/i.test(l)).join('\n');
    if(args[0]==='execute'){
     console.log('OUTPUT',clean.split('\n').filter(l=>/http"|statusCode|台彩|HiNetCDN|FORBIDDEN|valid"|message"|error|httpStatus/i.test(l)).join('\n').slice(-1000));
     try{
      const {DatabaseSync}=require('node:sqlite');
      const db=new DatabaseSync(require('node:os').homedir()+'/.n8n/database.sqlite',{readOnly:true});
      const row=db.prepare('select data from execution_data order by rowid desc limit 1').get();
      if(row){
       const refs=JSON.parse(row.data);
       for(const x of refs)if(x&&typeof x==='object'&&('http' in x||'statusCode' in x)){
        const state={};
        for(const k of ['http','statusCode','server','valid','message','issue'])if(k in x)state[k]=typeof x[k]==='string'?refs[x[k]]:x[k];
        console.log('RESULT',JSON.stringify(state).slice(0,250));
       }
      }
     }catch(e){console.log('READ',e.message.slice(0,120))}
    }else console.log(clean.slice(-240));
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