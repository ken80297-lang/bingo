"""Bounded isolated check. No production DB, no browser or public trigger."""
import os, threading, time, json, sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from http.server import HTTPServer,BaseHTTPRequestHandler
from providers.auzo import get_distribution_draws
tz=ZoneInfo('Asia/Taipei')

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path=='/healthz' else 404)
        self.end_headers()

def probe():
    start=datetime.now(tz)
    db=sqlite3.connect('/tmp/board-test.db')
    db.execute('create table if not exists backup(issue text primary key, payload text)')
    first=True
    while datetime.now(tz)<min(start+timedelta(minutes=13),datetime.fromisoformat('2026-12-22T22:30:00+08:00')):
        now=datetime.now(tz)
        slot=now.replace(minute=now.minute//5*5,second=0,microsecond=0)
        age=(now-slot).total_seconds()
        if age<40:
            time.sleep(40-age)
            continue
        rows=get_distribution_draws(now.date(),now)
        for r in rows:
            db.execute('insert or ignore into backup values (?,?)',(r['issue'],json.dumps(r)))
        db.commit()
        top=db.execute('select payload from backup order by issue desc limit 1').fetchone()
        item=json.loads(top[0]) if top else {}
        found=item and datetime.fromisoformat(item['draw_time'])==slot
        print('SAMPLE',datetime.now(tz).isoformat(),len(rows),item.get('issue'),flush=True)
        if first or found:
            print('STORED',json.dumps(item),flush=True)
            first=False
        if found:
            print('MATCH',item['issue'],round((datetime.now(tz)-slot).total_seconds(),2),flush=True)
            time.sleep(max(1,(slot+timedelta(seconds=340)-datetime.now(tz)).total_seconds()))
        else:
            time.sleep(16)
    print('FINISHED',flush=True)

if __name__=='__main__':
    threading.Thread(target=probe,daemon=True).start()
    HTTPServer(('0.0.0.0',int(os.environ['PORT'])),Health).serve_forever()
