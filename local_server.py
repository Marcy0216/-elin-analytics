"""Loopback-only dashboard and resource-limited, read-only SQLite queries."""
import json
import math
import sqlite3
import time
import webbrowser
from contextlib import closing
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore
from analytics import ROOT

DB=ROOT/'private/analytics.sqlite3'
MAX_ROWS=1000
MAX_RESPONSE=4*1024*1024
SQL_SLOTS=BoundedSemaphore(2)


def query(sql,db_path=DB,seconds=20):
    if not isinstance(sql,str) or not sql.strip():
        raise ValueError('SQLを入力してください')
    if not db_path.exists():
        raise ValueError('最初に UpdateOnce.bat を実行してください')
    with closing(sqlite3.connect(db_path.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        if not hasattr(db,'setlimit'):
            raise RuntimeError('詳細SQLには Python 3.11 以降が必要です。通常の集計・閲覧は利用できます。')
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA temp_store=FILE')
        # LIMIT_ROWS alone does not limit a single huge text/blob.
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,1024*1024)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH,65536)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN,256)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH,100)
        db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT,50)
        db.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH,4096)
        deadline=time.monotonic()+seconds
        allow={sqlite3.SQLITE_SELECT,sqlite3.SQLITE_READ,sqlite3.SQLITE_FUNCTION,sqlite3.SQLITE_RECURSIVE}
        blocked={'load_extension','readfile','writefile'}
        db.set_authorizer(lambda a,b,c,d,e: sqlite3.SQLITE_OK if a in allow and not (a==sqlite3.SQLITE_FUNCTION and (c or '').lower() in blocked) else sqlite3.SQLITE_DENY)
        db.set_progress_handler(lambda: int(time.monotonic()>deadline),1000)
        cur=db.execute(sql)
        columns=[d[0] for d in cur.description]
        rows=[]; truncated=False
        size=len(json.dumps(columns,ensure_ascii=False).encode('utf-8'))+1024
        for row in cur:
            if time.monotonic()>deadline: raise TimeoutError('SQLの実行時間上限を超えました')
            if len(rows)>=MAX_ROWS:
                truncated=True; break
            row=[str(v) if isinstance(v,bytes) or (isinstance(v,float) and not math.isfinite(v)) else v for v in row]
            cost=len(json.dumps(row,ensure_ascii=False,allow_nan=False).encode('utf-8'))+2
            if size+cost>MAX_RESPONSE:
                truncated=True; break
            rows.append(row); size+=cost
        return {'columns':columns,'rows':rows,'truncated':truncated}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw):
        super().__init__(*a,directory=str(ROOT/'docs'),**kw)
    def setup(self):
        super().setup(); self.connection.settimeout(25)
    def allowed(self):
        return self.headers.get('Host','') in ('127.0.0.1:8765','localhost:8765')
    def reply(self,data,status=200):
        b=json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Length',str(len(b)))
        self.end_headers()
        if self.command!='HEAD': self.wfile.write(b)
    def do_GET(self):
        if not self.allowed(): return self.reply({'error':'invalid host'},403)
        if self.path=='/api/status': return self.reply({'local':True})
        return super().do_GET()
    def do_HEAD(self):
        if not self.allowed(): return self.reply({'error':'invalid host'},403)
        return super().do_HEAD()
    def do_POST(self):
        if not self.allowed() or self.headers.get('Origin') not in ('http://127.0.0.1:8765','http://localhost:8765',None):
            return self.reply({'error':'invalid origin'},403)
        if self.path!='/api/sql' or self.headers.get_content_type()!='application/json':
            return self.reply({'error':'invalid request'},400)
        if not SQL_SLOTS.acquire(blocking=False):
            return self.reply({'error':'ほかのSQLを実行中です。しばらく待ってから再試行してください。'},429)
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=65536: raise ValueError('request too large')
            sql=json.loads(self.rfile.read(n))['sql']
            response=query(sql,DB)
        except Exception as exc:
            return self.reply({'error':str(exc)},400)
        finally:
            SQL_SLOTS.release()
        return self.reply(response)

if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',8765),Handler)
    print('http://127.0.0.1:8765  Ctrl+Cで終了',flush=True)
    webbrowser.open('http://127.0.0.1:8765')
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
