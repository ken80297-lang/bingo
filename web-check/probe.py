import re, os, hmac, json
from http.server import HTTPServer,BaseHTTPRequestHandler
from playwright.sync_api import sync_playwright
URL="https://www.taiwanlottery.com/lotto/result/bingo_bingo?searchData=true"

def parse(text):
    section=text.split("最新開出獎號",1)[1]
    parts=re.split(r"第\s*(\d{9})\s*期",section)
    issue,s=parts[1:3]
    y,m,d,t=re.search(r"(\d{3})/(\d{1,2})/(\d{1,2})\s*\([^)]*\)\s*(\d\d:\d\d)",s).groups()
    raw,tail=s.split("開出順序",1)[1].split("超級獎號",1)
    balls=raw.split()
    last=tail.split()[0]
    if len(balls)!=20 or any(not re.fullmatch(r"0[1-9]|[1-7]\d|80",v) for v in balls) or len(set(balls))!=20 or last not in balls:
        raise ValueError("invalid")
    return issue,f"{int(y)+1911}-{int(m):02}-{int(d):02}T{t}:00+08:00",balls,last

def read(page):
    page.set_default_timeout(12000)
    page.get_by_text("超級獎號",exact=True).first.wait_for()
    i,t,a,b=parse(page.locator("body").inner_text())
    page.get_by_text("開出順序",exact=True).first.click()
    page.wait_for_function(r"""before => {
      const s=document.body.innerText.split('最新開出獎號')[1]?.split('超級獎號')[0]?.split('開出順序')[1];
      return s && s.trim().split(/\s+/).length===20 && s.trim().split(/\s+/).join(',')!==before;
    }""",arg=','.join(a))
    j,u,o,z=parse(page.locator("body").inner_text())
    if (i,t,a,b)!=(j,u,sorted(o),z) or o[-1]!=b:
        raise ValueError("inconsistent")
    return {"rtCode":0,"content":{"lotteryBingoLatestPost":dict(drawTerm=i,dDate=t,bigShowOrder=a,openShowOrder=o,prizeNum=dict(bullEye=b))}}

def fetch():
    with sync_playwright() as p:
        browser=p.chromium.launch()
        try:
            page=browser.new_page(locale="zh-TW")
            def log(r):
                if r.request.resource_type=="document" or ("taiwanlottery.com" in r.url and r.request.resource_type in ["xhr","fetch"]):
                    print("HTTP",r.request.resource_type,r.url.split("?")[0][:105],r.status,r.headers.get("server",""))
            page.on("response",log)
            r=page.goto(URL,wait_until="domcontentloaded",timeout=35000)
            if not r or not r.ok: return (r.status if r and r.status>=400 else 502),{}
            return 200,read(page)
        finally:
            browser.close()

import threading, subprocess, time, datetime
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path=="/healthz" else 404)
        self.end_headers()
    def log_message(self,*args): pass
server=HTTPServer(('0.0.0.0',int(os.environ.get('PORT',10000))),Health)
threading.Thread(target=server.serve_forever,daemon=True).start()
if time.time()<datetime.datetime.fromisoformat('2026-12-22T08:00:00+08:00').timestamp():
    start=time.monotonic()
    try:
        status,data=fetch()
        print("READ",status,round(time.monotonic()-start,2))
        code="const r=$input.first().json;\nconst http=Number(r.statusCode||0);\nconst result={http,server:r.headers?.server||null,checkedUTC:new Date().toISOString(),valid:false};\nfunction finish(message){return [{json:{...result,message}}]}\nif(http!==200)return finish(http===403?'讀取服務或官網拒絕存取':http?'未取得正常回應':'連線或逾時錯誤');\nlet data;\ntry{data=typeof r.body==='string'?JSON.parse(r.body):r.body}catch{return finish('非 JSON 回應')}\nconst d=data?.content?.lotteryBingoLatestPost;\nif(String(data?.rtCode)!=='0'||!d||!/^\\d{9}$/.test(String(d.drawTerm)))return finish('缺少期號或 API 回傳錯誤');\nconst read=a=>Array.isArray(a)?a.map(n=>/^\\d{1,2}$/.test(String(n))?Number(n):NaN):[];\nconst nums=read(d.bigShowOrder), order=read(d.openShowOrder), superBall=Number(d.prizeNum?.bullEye);\nif(nums.length!==20||new Set(nums).size!==20||!nums.every(n=>n>=1&&n<=80)||order.length!==20||new Set(order).size!==20||!order.every(n=>nums.includes(n))||order[19]!==superBall)return finish('獎號、開出順序或超級獎號不符');\nconst time=String(d.dDate||'');\nconst stamp=Date.parse(/Z$|[+-]\\d\\d:\\d\\d$/.test(time)?time:time+'+08:00');\nif(!Number.isFinite(stamp)||stamp>Date.now())return finish('開獎時間異常');\nconst age=Math.floor((Date.now()-stamp)/1000);\nObject.assign(result,{within80s:Date.now()-stamp<=80000,valid:true,issue:String(d.drawTerm),drawTime:time,numbers:nums,openOrder:order,superBall,ageSeconds:Math.floor((Date.now()-stamp)/1000)});\nreturn finish('資料完整，請核對期號及時間。ageSeconds 為資料距今秒數');"
        subprocess.run(["node","-e","const run=new Function('$input',"+json.dumps(code)+"); console.log('CHECK',JSON.stringify(run({first:()=>({json:JSON.parse(process.argv[1])})})[0].json))",json.dumps(dict(statusCode=status,body=data))],check=True)
    except Exception as e: print("FAIL",type(e).__name__,str(e)[:230])
    print("DONE")
threading.Event().wait()
