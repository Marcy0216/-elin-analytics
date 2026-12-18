"""Elin Analytics: incremental v2 CSV import, public aggregate export, Git sync."""
import argparse, csv, datetime as dt, hashlib, json, os, sqlite3, subprocess, time
from pathlib import Path
from schema_v2 import FLOOR_FIELDS, ITEM_FIELDS, FLOOR_INTS, ITEM_INTS, create_table
from effect_details import init_effects, aggregate_effects, effect_export
ROOT=Path(__file__).resolve().parent
DIMS=['game_version','zone_id','zone_type','floor_lv','danger_lv','content_lv','biome','domains','use_domain','prebuilt_bp','game_debug','lv_mod']
WATCH={'wish':'願いの魔法書','rod':'願いの杖'}

def init_base(db):
    db.execute('PRAGMA journal_mode=WAL'); db.execute('PRAGMA temp_store=FILE'); db.execute('PRAGMA busy_timeout=10000')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='floors'").fetchone(): return
    create_table(db,'floors',FLOOR_FIELDS,FLOOR_INTS,'trial_id'); create_table(db,'items',ITEM_FIELDS,ITEM_INTS,'trial_id,item_seq')
    db.executescript('''CREATE TABLE cursors(path TEXT PRIMARY KEY, offset INTEGER NOT NULL, fingerprint TEXT NOT NULL);
    CREATE TABLE valid_trials(trial_id TEXT PRIMARY KEY, gid TEXT NOT NULL) WITHOUT ROWID;
    CREATE TABLE pending(trial_id TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TABLE cohorts(gid TEXT PRIMARY KEY, dims TEXT NOT NULL, label TEXT, floors INTEGER, objects INTEGER, units INTEGER);
    CREATE TABLE stats(gid TEXT, kind TEXT, item_id TEXT, spell_id TEXT, name TEXT, spell_name TEXT, alias TEXT, hits INTEGER, objects INTEGER, units INTEGER, PRIMARY KEY(gid,kind,item_id,spell_id)) WITHOUT ROWID;
    CREATE TABLE hours(gid TEXT, hour TEXT, floors INTEGER, wish INTEGER, rod INTEGER, PRIMARY KEY(gid,hour)) WITHOUT ROWID;
    CREATE TABLE events(gid TEXT, utc TEXT, trial_id TEXT, target TEXT, units INTEGER, PRIMARY KEY(trial_id,target)) WITHOUT ROWID;
    CREATE INDEX events_time ON events(utc);
    CREATE INDEX items_id ON items(item_id,spell_id);
    CREATE INDEX items_alias ON items(spell_alias);
    CREATE INDEX floors_utc ON floors(utc);
    CREATE VIEW valid_floors AS SELECT f.* FROM floors f JOIN valid_trials v USING(trial_id);
    CREATE VIEW valid_items AS SELECT i.* FROM items i JOIN valid_trials v USING(trial_id);''')

PLACEMENTS = ('floor', 'installed')
# Older v1 databases retain all raw data; migrate only the new placement aggregates.
# Blank/unknown state is never treated as "floor".
def ready_table(db):
    db.execute('DROP TABLE IF EXISTS temp.ready')
    db.execute('CREATE TEMP TABLE ready(trial_id TEXT PRIMARY KEY,gid TEXT,hour TEXT) WITHOUT ROWID')

def aggregate_placement(db):
    db.execute('DROP TABLE IF EXISTS temp.scoped')
    db.execute("""CREATE TEMP TABLE scoped AS
        SELECT r.gid,r.hour,i.trial_id,i.item_id,i.spell_id,i.item_name_jp,
               i.spell_name_jp,i.spell_alias,i.unit_count,
               CASE LOWER(TRIM(COALESCE(i.installed,'')))
                   WHEN 'false' THEN 'floor' WHEN '0' THEN 'floor'
                   WHEN 'true' THEN 'installed' WHEN '1' THEN 'installed'
               END AS scope
        FROM ready r JOIN items i USING(trial_id)
        WHERE LOWER(TRIM(COALESCE(i.installed,''))) IN ('false','0','true','1')""")
    db.execute("""INSERT INTO placement_stats
        SELECT scope,gid,'item',item_id,'',MAX(item_name_jp),'','',
            COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped GROUP BY scope,gid,item_id
        UNION ALL
        SELECT scope,gid,'spell',item_id,CAST(spell_id AS TEXT),MAX(item_name_jp),
            MAX(spell_name_jp),MAX(spell_alias),COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped WHERE spell_id IS NOT NULL GROUP BY scope,gid,item_id,spell_id
        UNION ALL
        SELECT scope,gid,'watch','','wish','願いの魔法書','','SpWish',
            COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped WHERE spell_id=8390 GROUP BY scope,gid
        UNION ALL
        SELECT scope,gid,'watch','','rod','願いの杖','','',
            COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped WHERE item_id='rod_wish' GROUP BY scope,gid
        UNION ALL
        SELECT scope,gid,'watch','','books','魔法書（全種）','','',
            COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped WHERE spell_id IS NOT NULL GROUP BY scope,gid
        ON CONFLICT(scope,gid,kind,item_id,spell_id) DO UPDATE SET
        hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units""")
    # One event per trial, target and placement. Mixed-placement trials count once
    # in each applicable scope; the existing all-scope stats are kept separately.
    db.execute("""INSERT INTO placement_events
        SELECT i.scope,i.gid,f.utc,i.hour,i.trial_id,'wish',SUM(i.unit_count)
        FROM scoped i JOIN floors f USING(trial_id)
        WHERE i.spell_id=8390 GROUP BY i.scope,i.trial_id
        UNION ALL
        SELECT i.scope,i.gid,f.utc,i.hour,i.trial_id,'rod',SUM(i.unit_count)
        FROM scoped i JOIN floors f USING(trial_id)
        WHERE i.item_id='rod_wish' GROUP BY i.scope,i.trial_id""")
    db.execute('DROP TABLE temp.scoped')

def init_placement(db):
    init_base(db)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='placement_stats'").fetchone():
        return
    # Atomic migration: failed/interrupted rebuild is rolled back and retried.
    db.execute('BEGIN')
    try:
        db.execute("""CREATE TABLE placement_stats(scope TEXT, gid TEXT, kind TEXT,
            item_id TEXT, spell_id TEXT, name TEXT, spell_name TEXT, alias TEXT,
            hits INTEGER, objects INTEGER, units INTEGER,
            PRIMARY KEY(scope,gid,kind,item_id,spell_id)) WITHOUT ROWID""")
        db.execute("""CREATE TABLE placement_events(scope TEXT,gid TEXT,utc TEXT,
            hour TEXT,trial_id TEXT,target TEXT,units INTEGER,
            PRIMARY KEY(scope,trial_id,target)) WITHOUT ROWID""")
        db.execute('CREATE INDEX placement_events_time ON placement_events(scope,utc)')
        ready_table(db)
        last = ''
        total = db.execute('SELECT COUNT(*) FROM valid_trials').fetchone()[0]
        if total:
            print(f'設置状態別集計を既存 {total:,} フロアから再構築中…（初回のみ）',flush=True)
        while True:
            db.execute('DELETE FROM ready')
            db.execute("""INSERT INTO ready
                SELECT v.trial_id,v.gid,SUBSTR(COALESCE(f.utc,''),1,13)||':00Z'
                FROM valid_trials v JOIN floors f USING(trial_id)
                WHERE v.trial_id>? ORDER BY v.trial_id LIMIT 10000""",(last,))
            count,last_new=db.execute('SELECT COUNT(*),MAX(trial_id) FROM ready').fetchone()
            if not count: break
            aggregate_placement(db)
            last=last_new
        db.commit()
    except:
        db.rollback()
        raise


def init(db):
    init_placement(db)
    init_effects(db)

def fingerprint(path):
    with path.open('rb') as f: return hashlib.sha256(f.readline()).hexdigest()

class Lines:
    # Snapshot EOF. Only complete physical lines, and only complete CSV records are committed.
    def __init__(self,f,end): self.f=f; self.end=end; self.partial=False
    def __iter__(self): return self
    def __next__(self):
        left=self.end-self.f.tell()
        if left<=0: raise StopIteration
        b=self.f.readline(left)
        if not b.endswith(b'\n'): self.partial=True; raise StopIteration
        return b.decode('utf-8')

def ingest(db,folder,name,fields,ints):
    count=0
    for p in sorted(folder.glob(name+'_*.csv')):
        key=str(p.resolve()); fp=fingerprint(p)
        old=db.execute('SELECT offset,fingerprint FROM cursors WHERE path=?',(key,)).fetchone()
        with p.open('rb') as f:
            end=os.fstat(f.fileno()).st_size
            if old:
                offset,previous=old
                if previous!=fp or end<offset: raise ValueError(f'記録ファイルが変更・短縮されました: {p.name}。新規DBで再構築してください。')
                f.seek(offset)
            else:
                header=f.readline()
                if not header.endswith(b'\n'): continue
                if next(csv.reader([header.decode('utf-8-sig')]))!=fields: raise ValueError(f'CSV形式不一致: {p.name}')
                offset=f.tell()
            if end==offset: continue
            lines=Lines(f,end); reader=csv.reader(lines,strict=True)
            ins=f'INSERT OR IGNORE INTO {name} VALUES ('+','.join('?' for _ in fields)+')'
            batch=[]; good=offset
            def flush():
                nonlocal count
                if batch:
                    db.executemany(ins,batch)
                    if name=='floors': db.executemany('INSERT OR IGNORE INTO pending VALUES (?)',((r[0],) for r in batch))
                    count+=len(batch); batch.clear()
                db.execute('INSERT OR REPLACE INTO cursors VALUES (?,?,?)',(key,good,fp)); db.commit()
            while True:
                try: row=next(reader)
                except StopIteration: break
                except (csv.Error,UnicodeDecodeError):
                    # Incomplete record at snapshot boundary is retried next time.
                    if lines.partial or f.tell()>=end: break
                    raise
                if len(row)!=len(fields) or not row[0] or not row[1]: raise ValueError(f'不正な行: {p.name} byte {good}')
                vals=[(int(v) if v else None) if k in ints else v for k,v in zip(fields,row)]
                if vals[2] is None or vals[2]<1: raise ValueError('invalid trial_seq')
                if name=='items' and (not vals[3] or vals[3]<1 or not vals[10] or vals[10]<1): raise ValueError('invalid item')
                if name=='floors' and any(vals[fields.index(k)] is None or vals[fields.index(k)]<0 for k in ('total_objects','total_units')): raise ValueError('invalid floor')
                batch.append(vals); good=f.tell()
                if len(batch)>=4096: flush()
            flush()
    return count

def aggregate(db):
    # Revisit only incomplete/new floor markers; raw rows indexed by trial_id.
    ready_table(db)
    n=0
    query='''SELECT f.* FROM pending p JOIN floors f USING(trial_id) WHERE f.total_objects=(SELECT COUNT(*) FROM items i WHERE i.trial_id=f.trial_id) AND f.total_units=COALESCE((SELECT SUM(unit_count) FROM items i WHERE i.trial_id=f.trial_id),0) AND (f.total_objects=0 OR ((SELECT MIN(item_seq) FROM items i WHERE i.trial_id=f.trial_id)=1 AND (SELECT MAX(item_seq) FROM items i WHERE i.trial_id=f.trial_id)=f.total_objects AND NOT EXISTS(SELECT 1 FROM items i WHERE i.trial_id=f.trial_id AND (i.session_id IS NOT f.session_id OR i.trial_seq IS NOT f.trial_seq))))'''
    # Updating cohort totals and statistics in a single transaction avoids double counting.
    db.execute('BEGIN')
    try:
        for f in db.execute(query):
            if db.execute('SELECT 1 FROM valid_trials WHERE trial_id=?',(f['trial_id'],)).fetchone(): continue
            dims={k:f[k] for k in DIMS}; dims['session']=hashlib.sha256(f['session_id'].encode()).hexdigest()[:16]
            encoded=json.dumps(dims,ensure_ascii=False,sort_keys=True); gid=hashlib.sha256(encoded.encode()).hexdigest()[:24]
            db.execute('''INSERT INTO cohorts VALUES (?,?,?,?,?,?) ON CONFLICT(gid) DO UPDATE SET floors=floors+1,objects=objects+excluded.objects,units=units+excluded.units''',(gid,encoded,f['zone_name'],1,f['total_objects'],f['total_units']))
            db.execute('INSERT INTO ready VALUES (?,?,?)',(f['trial_id'],gid,(f['utc'] or '')[:13]+':00Z'))
            n+=1
        db.execute('''INSERT INTO stats SELECT r.gid,'item',i.item_id,'',MAX(i.item_name_jp),'','',COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r JOIN items i USING(trial_id) GROUP BY r.gid,i.item_id ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
        db.execute('''INSERT INTO stats SELECT r.gid,'spell',i.item_id,CAST(i.spell_id AS TEXT),MAX(i.item_name_jp),MAX(i.spell_name_jp),MAX(i.spell_alias),COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r JOIN items i USING(trial_id) WHERE i.spell_id IS NOT NULL GROUP BY r.gid,i.item_id,i.spell_id ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
        db.execute('''INSERT INTO stats SELECT r.gid,'watch','', 'wish','願いの魔法書','','SpWish',COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r JOIN items i USING(trial_id) WHERE i.spell_id=8390 GROUP BY r.gid ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
        db.execute('''INSERT INTO stats SELECT r.gid,'watch','', 'rod','願いの杖','','',COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r JOIN items i USING(trial_id) WHERE i.item_id='rod_wish' GROUP BY r.gid ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
        db.execute('''INSERT INTO stats SELECT r.gid,'watch','', 'books','魔法書（全種）','','',COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r JOIN items i USING(trial_id) WHERE i.spell_id IS NOT NULL GROUP BY r.gid ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
        db.execute('''INSERT INTO hours SELECT r.gid,r.hour,COUNT(*),SUM(CASE WHEN f.wish_books>0 THEN 1 ELSE 0 END),SUM(CASE WHEN f.wish_rods>0 THEN 1 ELSE 0 END) FROM ready r JOIN floors f USING(trial_id) GROUP BY r.gid,r.hour ON CONFLICT(gid,hour) DO UPDATE SET floors=floors+excluded.floors,wish=wish+excluded.wish,rod=rod+excluded.rod''')
        db.execute("INSERT INTO events SELECT r.gid,f.utc,r.trial_id,'wish',f.wish_books FROM ready r JOIN floors f USING(trial_id) WHERE f.wish_books>0")
        db.execute("INSERT INTO events SELECT r.gid,f.utc,r.trial_id,'rod',f.wish_rods FROM ready r JOIN floors f USING(trial_id) WHERE f.wish_rods>0")
        if n:
            aggregate_placement(db)
            aggregate_effects(db)
        db.execute('INSERT INTO valid_trials SELECT trial_id,gid FROM ready'); db.execute('DELETE FROM pending WHERE trial_id IN (SELECT trial_id FROM valid_trials)'); db.commit()
    except: db.rollback(); raise
    return n

def watch_quantities(db,scope,history=True):
    # Existing wish/rod event quantities plus indexed lookup of valid Jure water.
    # No new DB schema, no raw-log re-import. A scope-specific WHERE excludes
    # unknown installed state only for the two explicit placement views.
    conditions={'all':'1','floor':"LOWER(TRIM(COALESCE(i.installed,''))) IN ('false','0')",
                'installed':"LOWER(TRIM(COALESCE(i.installed,''))) IN ('true','1')"}
    jure_from=" FROM items i JOIN valid_trials v USING(trial_id) JOIN floors f USING(trial_id) WHERE i.item_id='water_jure' AND "+conditions[scope]
    if scope=='all':
        hours="SELECT gid,SUBSTR(COALESCE(utc,''),1,13)||':00Z' AS hour, SUM(CASE WHEN target='wish' THEN units ELSE 0 END) AS wish, SUM(CASE WHEN target='rod' THEN units ELSE 0 END) AS rod,0 AS jure FROM events GROUP BY gid,2"
        args=()
    else:
        hours="SELECT gid,hour,SUM(CASE WHEN target='wish' THEN units ELSE 0 END), SUM(CASE WHEN target='rod' THEN units ELSE 0 END),0 FROM placement_events WHERE scope=? GROUP BY gid,hour"
        # Explicit column names required in the outer UNION for both branches.
        args=(scope,)
    hourly_sql = ("WITH watch_hour(gid,hour,wish,rod,jure) AS ("+hours+
        " UNION ALL SELECT v.gid,SUBSTR(COALESCE(f.utc,''),1,13)||':00Z',0,0,SUM(i.unit_count)"+
        jure_from+" GROUP BY v.gid,2) SELECT gid,hour,SUM(wish),SUM(rod),SUM(jure) FROM watch_hour GROUP BY gid,hour ORDER BY hour,gid")
    hourly=[list(r) for r in db.execute(hourly_sql,args)]
    jure_history=[list(r) for r in db.execute(
        "SELECT v.gid,f.utc,'jure',SUM(i.unit_count)"+jure_from+
        " GROUP BY i.trial_id ORDER BY f.utc DESC,i.trial_id LIMIT 500")] if history else []
    return hourly,jure_history

def export(db,out,limit=20,history=True):
    cohorts=[]
    for r in db.execute('SELECT * FROM cohorts ORDER BY gid'):
        cohorts.append({'id':r['gid'],**json.loads(r['dims']),'label':r['label'],'floors':r['floors'],'objects':r['objects'],'units':r['units']})
    data={'version':2,'demo':False,'updated':dt.datetime.now(dt.timezone.utc).isoformat(),'cohorts':cohorts,'stats':[list(r) for r in db.execute('SELECT * FROM stats ORDER BY gid,kind,item_id,spell_id')],'hours':[list(r) for r in db.execute('SELECT * FROM hours ORDER BY hour,gid')],'history':[list(r) for r in db.execute('SELECT gid,utc,target,units FROM events ORDER BY utc DESC LIMIT 500')] if history else [],'history_enabled':history,'pending':db.execute('SELECT COUNT(*) FROM pending').fetchone()[0]}
    # Same v2 JSON row contract; the distinct effect kind avoids altering wish/book counts.
    data['quantity_targets']=['wish','rod','jure']
    data['hour_units'],data['jure_history']=watch_quantities(db,'all',history)
    data['effect_details']=1
    data['stats'].extend(effect_export(db,'all'))
    # Publish only aggregates, not individual installed-state records.
    data['placement']={}
    for scope in PLACEMENTS:
        data['placement'][scope]={
            'totals':[list(r) for r in db.execute(
                "SELECT gid,SUM(objects),SUM(units) FROM placement_stats WHERE scope=? AND kind='item' GROUP BY gid ORDER BY gid",(scope,))],
            'stats':[list(r) for r in db.execute(
                'SELECT gid,kind,item_id,spell_id,name,spell_name,alias,hits,objects,units FROM placement_stats WHERE scope=? ORDER BY gid,kind,item_id,spell_id',(scope,))],
            'hour_hits':[list(r) for r in db.execute(
                "SELECT gid,hour,SUM(target='wish'),SUM(target='rod') FROM placement_events WHERE scope=? GROUP BY gid,hour ORDER BY hour,gid",(scope,))],
            'history':[list(r) for r in db.execute(
                'SELECT gid,utc,target,units FROM placement_events WHERE scope=? ORDER BY utc DESC,trial_id,target LIMIT 500',(scope,))] if history else [],
        }
        data['placement'][scope]['stats'].extend(effect_export(db,scope))
        data['placement'][scope]['hour_units'],data['placement'][scope]['jure_history']=watch_quantities(db,scope,history)
    out=Path(out)
    if out.exists():
        try:
            old=json.loads(out.read_text(encoding='utf-8')); old.pop('updated',None)
            if old=={k:v for k,v in data.items() if k!='updated'}: return out.stat().st_size
        except (OSError,ValueError): pass
    b=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    if len(b)>limit*1024*1024: raise ValueError(f'公開JSONが上限 {limit} MiB を超えました。既存公開データは維持します。')
    out=Path(out); out.parent.mkdir(parents=True,exist_ok=True); tmp=out.with_suffix('.tmp'); tmp.write_bytes(b); tmp.replace(out)
    return len(b)

def connect(path):
    db=sqlite3.connect(path,timeout=10); db.row_factory=sqlite3.Row; return db

def update(folder,state,out,limit,history):
    folder=Path(folder).resolve(); state=Path(state).resolve(); state.mkdir(parents=True,exist_ok=True)
    if not list(folder.glob('floors_*.csv')): raise ValueError('v2の floors_*.csv がありません。記録フォルダを確認してください。')
    with connect(state/'analytics.sqlite3') as db:
        init(db)
        # Floors first: each marker means item writes finished before it appeared.
        f=ingest(db,folder,'floors',FLOOR_FIELDS,FLOOR_INTS); i=ingest(db,folder,'items',ITEM_FIELDS,ITEM_INTS)
        n=aggregate(db); size=export(db,out,limit,history)
        print(f'取り込み: floors {f:,}, items {i:,} / 新規有効試行 {n:,} / JSON {size:,} bytes',flush=True)
    db.close()
    return n

def git_publish():
    def git(*a): return subprocess.run(['git',*a],cwd=ROOT,check=True,text=True,capture_output=True)
    if git('status','--porcelain','--untracked-files=no').stdout.splitlines() not in ([],[' M docs/data.json'],['M  docs/data.json'],['MM docs/data.json']):
        raise RuntimeError('data.json以外の変更があります。先に手動で整理してください。')
    git('add','--','docs/data.json')
    if git('diff','--cached','--name-only').stdout.strip()=='docs/data.json': git('commit','-m','Update analytics snapshot','--','docs/data.json')
    git('push')

def config(): return json.loads((ROOT/'settings.json').read_text(encoding='utf-8-sig'))

def main():
    p=argparse.ArgumentParser(); p.add_argument('--loop',action='store_true'); p.add_argument('--publish',action='store_true'); a=p.parse_args(); c=config()
    if not c.get('log_folder'): raise SystemExit('settings.json の log_folder を設定してください。')
    interval=max(600,int(c.get('interval_seconds',900)))
    while True:
        try:
            n=update(c['log_folder'],ROOT/'private',ROOT/'docs/data.json',int(c.get('max_json_mib',20)),bool(c.get('publish_history',True)))
            if a.publish: git_publish()
        except Exception as e:
            print('ERROR:',e,flush=True)
            if not a.loop: raise
        if not a.loop: break
        time.sleep(interval)
if __name__=='__main__': main()
