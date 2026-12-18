"""Local-only dashboard and read-only SQLite query endpoint."""
import json, sqlite3, time, webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from analytics import ROOT
DB=ROOT/'private/analytics.sqlite3'
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw): super().__init__(*a,directory=str(ROOT/'docs'),**kw)
    def allowed(self): return self.headers.get('Host','') in ('127.0.0.1:8765','localhost:8765')
    def reply(self,data,status=200):
        b=json.dumps(data,ensure_ascii=False).encode(); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if not self.allowed(): return self.reply({'error':'invalid host'},403)
        if self.path=='/api/status': return self.reply({'local':True})
        return super().do_GET()
    def do_POST(self):
        if not self.allowed() or self.headers.get('Origin') not in ('http://127.0.0.1:8765','http://localhost:8765',None): return self.reply({'error':'invalid origin'},403)
        if self.path!='/api/sql' or self.headers.get_content_type()!='application/json': return self.reply({'error':'invalid request'},400)
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=65536: raise ValueError('request too large')
            sql=json.loads(self.rfile.read(n))['sql']
            if not isinstance(sql,str) or not sql.strip(): raise ValueError('SQLを入力してください')
            if not DB.exists(): raise ValueError('最初に UpdateOnce.bat を実行してください')
            with sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True,timeout=5) as db:
                db.execute('PRAGMA query_only=ON'); db.execute('PRAGMA temp_store=FILE'); deadline=time.monotonic()+20
                allow={sqlite3.SQLITE_SELECT,sqlite3.SQLITE_READ,sqlite3.SQLITE_FUNCTION,sqlite3.SQLITE_RECURSIVE}
                db.set_authorizer(lambda a,b,c,d,e: sqlite3.SQLITE_OK if a in allow and not (a==sqlite3.SQLITE_FUNCTION and (c or '').lower() in ('load_extension','readfile','writefile')) else sqlite3.SQLITE_DENY)
                db.set_progress_handler(lambda: int(time.monotonic()>deadline),10000)
                cur=db.execute(sql); columns=[d[0] for d in cur.description]; rows=cur.fetchmany(1001)
                rows=[[str(v) if isinstance(v,bytes) else v for v in row] for row in rows]
            db.close(); self.reply({'columns':columns,'rows':rows[:1000],'truncated':len(rows)>1000})
        except Exception as e: self.reply({'error':str(e)},400)
if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',8765),Handler); print('http://127.0.0.1:8765  Ctrl+Cで終了',flush=True); webbrowser.open('http://127.0.0.1:8765'); server.serve_forever()
