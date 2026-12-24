"""Elin Analytics: incremental v2 CSV import, public aggregate export, Git sync."""
import argparse, csv, datetime as dt, hashlib, json, os, sqlite3, subprocess, time
from contextlib import contextmanager, closing
from pathlib import Path
from schema_v2 import FLOOR_FIELDS, ITEM_FIELDS, FLOOR_INTS, ITEM_INTS, create_table, BOOK_SQL, BOOK_KIND_SQL
from effect_details import init_effects, aggregate_effects, effect_export
from shrine_details import init_shrines, aggregate_shrines, shrine_export
ROOT=Path(__file__).resolve().parent
DIMS=['game_version','zone_id','zone_type','floor_lv','danger_lv','content_lv','biome','domains','use_domain','prebuilt_bp','game_debug','lv_mod']
WATCH={'wish':'願いの魔法書','rod':'願いの杖'}
SCHEMA_VERSION=28
TAIL_BYTES=65536
BATCH_TRIALS=10000

def exists(db,name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name=?",(name,)).fetchone() is not None

def statements(db,sql):
    # Unlike executescript(), individual DDL statements do not implicitly commit.
    for statement in sql.split(';'):
        if statement.strip(): db.execute(statement)

def meta_get(db,key,default=None):
    row=db.execute("SELECT value FROM metadata WHERE key=?",(key,)).fetchone()
    return row[0] if row else default

def meta_set(db,key,value):
    db.execute("INSERT INTO metadata VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,str(value)))

def bump(db):
    meta_set(db,'revision',int(meta_get(db,'revision','0'))+1)


def init_base(db):
    db.execute('PRAGMA journal_mode=WAL'); db.execute('PRAGMA temp_store=FILE'); db.execute('PRAGMA busy_timeout=10000')
    if not exists(db,'floors'):
        db.execute('BEGIN IMMEDIATE')
        try:
            create_table(db,'floors',FLOOR_FIELDS,FLOOR_INTS,'trial_id')
            create_table(db,'items',ITEM_FIELDS,ITEM_INTS,'trial_id,item_seq')
            statements(db,''' CREATE TABLE cursors(path TEXT PRIMARY KEY, offset INTEGER NOT NULL, fingerprint TEXT NOT NULL);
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
            db.commit()
        except BaseException:
            db.rollback(); raise
    required=('items','cursors','valid_trials','pending','cohorts','stats','hours','events')
    if not all(exists(db,name) for name in required):
        raise ValueError('DBの初期化が不完全です。DBを退避して再構築してください。')
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        cols={r[1] for r in db.execute('PRAGMA table_info(cursors)')}
        for name,typ in [('tail_hash','TEXT'),('file_identity','TEXT'),('observed_size','INTEGER'),('mtime_ns','INTEGER')]:
            if name not in cols: db.execute(f'ALTER TABLE cursors ADD COLUMN {name} {typ}')
        db.execute("CREATE INDEX IF NOT EXISTS events_target_time ON events(target,utc)")
        db.execute("CREATE INDEX IF NOT EXISTS hours_time ON hours(hour)")
        db.execute(f"CREATE VIEW IF NOT EXISTS valid_spellbook_items AS SELECT i.* FROM valid_items i WHERE {BOOK_KIND_SQL}")
        # Identical duplicate records are allowed; new rows after validation are not.
        db.execute("""CREATE TRIGGER IF NOT EXISTS reject_late_item AFTER INSERT ON items
            WHEN EXISTS(SELECT 1 FROM valid_trials WHERE trial_id=NEW.trial_id)
            BEGIN SELECT RAISE(ABORT,'late item for validated trial'); END""")

PLACEMENTS = ('floor', 'installed')
# Older v1 databases retain all raw data; migrate only the new placement aggregates.
# Blank/unknown state is never treated as "floor".
def ready_table(db):
    db.execute('DROP TABLE IF EXISTS temp.ready')
    db.execute('CREATE TEMP TABLE ready(trial_id TEXT PRIMARY KEY,gid TEXT,hour TEXT) WITHOUT ROWID')

def aggregate_placement(db):
    db.execute('DROP TABLE IF EXISTS temp.scoped')
    db.execute(f"""CREATE TEMP TABLE scoped AS
        SELECT r.gid,r.hour,i.trial_id,i.item_id,i.spell_id,i.item_name_jp,
               i.spell_name_jp,i.spell_alias,i.unit_count,{BOOK_KIND_SQL} AS is_book,
               CASE LOWER(TRIM(COALESCE(i.installed,'')))
                   WHEN 'false' THEN 'floor' WHEN '0' THEN 'floor'
                   WHEN 'true' THEN 'installed' WHEN '1' THEN 'installed'
               END AS scope
        FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id
        WHERE LOWER(TRIM(COALESCE(i.installed,''))) IN ('false','0','true','1')""")
    db.execute("""INSERT INTO placement_stats
        SELECT scope,gid,'item',item_id,'',MAX(item_name_jp),'','',
            COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped GROUP BY scope,gid,item_id
        UNION ALL
        SELECT scope,gid,'spell',item_id,CAST(spell_id AS TEXT),MAX(item_name_jp),
            MAX(spell_name_jp),MAX(spell_alias),COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped WHERE is_book AND spell_id>0 GROUP BY scope,gid,item_id,spell_id
        UNION ALL
        SELECT scope,gid,'watch','','wish','願いの魔法書','','SpWish',
            COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped WHERE is_book AND spell_id=8390 GROUP BY scope,gid
        UNION ALL
        SELECT scope,gid,'watch','','rod','願いの杖','','',
            COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped WHERE item_id='rod_wish' GROUP BY scope,gid
        UNION ALL
        SELECT scope,gid,'watch','','books','魔法書（全種）','','',
            COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped WHERE is_book GROUP BY scope,gid
        ON CONFLICT(scope,gid,kind,item_id,spell_id) DO UPDATE SET
        hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units""")
    # One event per trial, target and placement. Mixed-placement trials count once
    # in each applicable scope; the existing all-scope stats are kept separately.
    db.execute("""INSERT INTO placement_events
        SELECT i.scope,i.gid,f.utc,i.hour,i.trial_id,'wish',SUM(i.unit_count)
        FROM scoped i CROSS JOIN floors f ON f.trial_id=i.trial_id
        WHERE i.is_book AND i.spell_id=8390 GROUP BY i.scope,i.trial_id
        UNION ALL
        SELECT i.scope,i.gid,f.utc,i.hour,i.trial_id,'rod',SUM(i.unit_count)
        FROM scoped i CROSS JOIN floors f ON f.trial_id=i.trial_id
        WHERE i.item_id='rod_wish' GROUP BY i.scope,i.trial_id
        UNION ALL
        SELECT i.scope,i.gid,f.utc,i.hour,i.trial_id,'jure',SUM(i.unit_count)
        FROM scoped i CROSS JOIN floors f ON f.trial_id=i.trial_id
        WHERE i.item_id='water_jure' GROUP BY i.scope,i.trial_id""")
    db.execute('DROP TABLE temp.scoped')

def init_placement(db):
    if exists(db,'placement_stats'):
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
        db.execute('CREATE INDEX placement_events_target_time ON placement_events(scope,target,utc)')
        db.execute('CREATE INDEX placement_events_trial ON placement_events(trial_id)')
        ready_table(db)
        last = ''
        total = db.execute('SELECT COUNT(*) FROM valid_trials').fetchone()[0]
        if total:
            print(f'設置状態別集計を既存 {total:,} フロアから再構築中…（初回のみ）',flush=True)
        while True:
            db.execute('DELETE FROM ready')
            db.execute("""INSERT INTO ready
                SELECT v.trial_id,v.gid,SUBSTR(COALESCE(f.utc,''),1,13)||':00Z'
                FROM valid_trials v CROSS JOIN floors f ON f.trial_id=v.trial_id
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
    init_base(db)
    placement_missing=not exists(db,'placement_stats')
    missing=not all(exists(db,t) for t in ('placement_stats','effect_stats','shrine_stats_v2'))
    init_placement(db)
    effect_changed=init_effects(db)
    init_shrines(db)
    with db: db.execute('CREATE INDEX IF NOT EXISTS placement_events_trial ON placement_events(trial_id)')
    init_watch_hours(db,placement_missing)
    if db.execute('PRAGMA user_version').fetchone()[0] < SCHEMA_VERSION:
        rebuild_v28(db)
    elif missing or effect_changed:
        with db: bump(db)
    with db:
        db.execute('CREATE INDEX IF NOT EXISTS placement_events_target_time ON placement_events(scope,target,utc)')
        db.execute('CREATE INDEX IF NOT EXISTS placement_events_trial ON placement_events(trial_id)')

def rebuild_v28(db):
    """Atomic rebuild of every derived table, including previously inconsistent trials."""
    db.execute('BEGIN IMMEDIATE')
    try:
        total=db.execute('SELECT COUNT(*) FROM floors').fetchone()[0]
        if total: print(f'v2.8: 既存 {total:,} フロアの集計を再検証・再構築中…（初回のみ）',flush=True)
        for table in ('pending','valid_trials','cohorts','stats','hours','events',
                      'placement_stats','placement_events','effect_stats','shrine_names','shrine_stats_v2','watch_hours'):
            db.execute(f'DELETE FROM {table}')
        db.execute('INSERT INTO pending SELECT trial_id FROM floors')
        rebuilt=0
        while True:
            n=aggregate_batch(db)
            rebuilt+=n
            if total and n: print(f'  再構築: {rebuilt:,}/{total:,}',flush=True)
            if n<BATCH_TRIALS: break
        db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
        bump(db)
        db.commit()
    except BaseException:
        db.rollback(); raise

def tail_hash(f,offset):
    pos=f.tell()
    try:
        f.seek(max(0,offset-TAIL_BYTES))
        return hashlib.sha256(f.read(min(offset,TAIL_BYTES))).hexdigest()
    finally: f.seek(pos)

def identity(stat):
    return f'{stat.st_dev}:{stat.st_ino}' if stat.st_ino else ''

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
    keys=(0,) if name=='floors' else (0,3)
    pk='trial_id' if name=='floors' else 'trial_id=? AND item_seq'
    pk_where=pk+'=?'
    ins=f'INSERT INTO {name} VALUES ('+','.join('?' for _ in fields)+') ON CONFLICT DO NOTHING'
    for p in sorted(folder.glob(name+'_*.csv')):
        key=str(p.resolve())
        old=db.execute('SELECT offset,fingerprint,tail_hash,file_identity,observed_size,mtime_ns FROM cursors WHERE path=?',(key,)).fetchone()
        with p.open('rb') as f:
            stat=os.fstat(f.fileno()); end=stat.st_size; ident=identity(stat)
            # A closed unchanged file requires no reread. Do not skip partial records.
            if old and old[2] and old[0]==end==old[4] and old[5]==stat.st_mtime_ns and old[3]==ident:
                continue
            header=f.readline(min(end,1024*1024))
            if not header.endswith(b'\n'):
                if old: raise ValueError(f'記録ファイルのヘッダーが変更されました: {p.name}')
                continue
            fp=hashlib.sha256(header).hexdigest()
            if next(csv.reader([header.decode('utf-8-sig')]))!=fields: raise ValueError(f'CSV形式不一致: {p.name}')
            if old:
                offset,previous,prev_tail,prev_ident,prev_size,prev_mtime=old
                changed=(previous!=fp or end<offset or
                         (prev_ident and ident and prev_ident!=ident) or
                         (prev_tail and tail_hash(f,offset)!=prev_tail) or
                         (prev_size is not None and end<prev_size) or
                         (prev_size==end and prev_mtime is not None and stat.st_mtime_ns!=prev_mtime))
                if changed:
                    raise ValueError(f'記録ファイルが変更・短縮されました: {p.name}。CSVを確認し、必要ならDBを退避して再構築してください。')
                if prev_tail is None:
                    print(f'旧カーソルの検証基準を登録: {p.name}',flush=True)
                if end==offset and prev_tail is not None: continue
                f.seek(offset)
            else: offset=f.tell()
            lines=Lines(f,end); reader=csv.reader(lines,strict=True)
            batch=[]; good=offset
            def flush():
                nonlocal count
                inserted=0
                try:
                    for vals in batch:
                        k=tuple(vals[i] for i in keys)
                        cur=db.execute(ins,vals)
                        if cur.rowcount:
                            inserted+=1
                            if name=='floors': db.execute('INSERT OR IGNORE INTO pending VALUES (?)',(vals[0],))
                        else:
                            existing=db.execute(f'SELECT * FROM {name} WHERE {pk_where}',k).fetchone()
                            if existing is None or tuple(existing)!=tuple(vals):
                                raise ValueError(f'試行IDの競合: {p.name} / {k}')
                    db.execute("""INSERT OR REPLACE INTO cursors
                        (path,offset,fingerprint,tail_hash,file_identity,observed_size,mtime_ns)
                        VALUES (?,?,?,?,?,?,?)""",(key,good,fp,tail_hash(f,good),ident,end,stat.st_mtime_ns))
                    if inserted: bump(db)
                    db.commit()
                    count+=inserted; batch.clear()
                except BaseException:
                    db.rollback(); raise
            while True:
                try: row=next(reader)
                except StopIteration: break
                except csv.Error as exc:
                    # Only an unfinished quoted record may wait for more bytes.
                    if lines.partial or (f.tell()>=end and 'unexpected end of data' in str(exc)): break
                    raise ValueError(f'CSV解析エラー: {p.name} byte {good}: {exc}') from exc
                except UnicodeDecodeError as exc:
                    raise ValueError(f'UTF-8不正: {p.name} byte {good}') from exc
                if len(row)!=len(fields) or not row[0] or not row[1]: raise ValueError(f'不正な行: {p.name} byte {good}')
                vals=[(int(v) if v else None) if k in ints else v for k,v in zip(fields,row)]
                if vals[2] is None or vals[2]<1: raise ValueError('invalid trial_seq')
                if name=='items' and (not vals[3] or vals[3]<1 or not vals[10] or vals[10]<1): raise ValueError('invalid item')
                if name=='floors' and any(vals[fields.index(k)] is None or vals[fields.index(k)]<0 for k in ('total_objects','total_units')): raise ValueError('invalid floor')
                batch.append(vals); good=f.tell()
                if len(batch)>=4096: flush()
            flush()
    return count

def aggregate_batch(db):
    # Caller holds the transaction. Each batch touches only pending trials.
    ready_table(db)
    n=0
    query='''SELECT f.* FROM pending p
        CROSS JOIN floors f ON f.trial_id=p.trial_id
        WHERE NOT EXISTS(SELECT 1 FROM valid_trials v WHERE v.trial_id=f.trial_id)
        AND EXISTS (
            SELECT COUNT(*) FROM items i WHERE i.trial_id=f.trial_id
            HAVING COUNT(*)=f.total_objects AND COALESCE(SUM(i.unit_count),0)=f.total_units
               AND (COUNT(*)=0 OR (MIN(i.item_seq)=1 AND MAX(i.item_seq)=f.total_objects
                   AND SUM(i.session_id IS NOT f.session_id OR i.trial_seq IS NOT f.trial_seq)=0))
        ) LIMIT ?'''
    for f in db.execute(query,(BATCH_TRIALS,)):
        dims={k:f[k] for k in DIMS}; dims['session']=hashlib.sha256(f['session_id'].encode()).hexdigest()[:16]
        encoded=json.dumps(dims,ensure_ascii=False,sort_keys=True); gid=hashlib.sha256(encoded.encode()).hexdigest()[:24]
        db.execute("""INSERT INTO cohorts VALUES (?,?,?,?,?,?) ON CONFLICT(gid) DO UPDATE SET
            floors=floors+1,objects=objects+excluded.objects,units=units+excluded.units""",(gid,encoded,f['zone_name'],1,f['total_objects'],f['total_units']))
        db.execute('INSERT INTO ready VALUES (?,?,?)',(f['trial_id'],gid,(f['utc'] or '')[:13]+':00Z'))
        n+=1
    if not n: return 0
    db.execute(f'''INSERT INTO stats SELECT r.gid,'item',i.item_id,'',MAX(i.item_name_jp),'','',COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id GROUP BY r.gid,i.item_id ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
    db.execute(f'''INSERT INTO stats SELECT r.gid,'spell',i.item_id,CAST(i.spell_id AS TEXT),MAX(i.item_name_jp),MAX(i.spell_name_jp),MAX(i.spell_alias),COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id WHERE {BOOK_SQL} GROUP BY r.gid,i.item_id,i.spell_id ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
    db.execute(f'''INSERT INTO stats SELECT r.gid,'watch','', 'wish','願いの魔法書','','SpWish',COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id WHERE {BOOK_SQL} AND i.spell_id=8390 GROUP BY r.gid ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
    db.execute(f'''INSERT INTO stats SELECT r.gid,'watch','', 'rod','願いの杖','','',COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id WHERE i.item_id='rod_wish' GROUP BY r.gid ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
    db.execute(f'''INSERT INTO stats SELECT r.gid,'watch','', 'books','魔法書（全種）','','',COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count) FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id WHERE {BOOK_KIND_SQL} GROUP BY r.gid ON CONFLICT(gid,kind,item_id,spell_id) DO UPDATE SET hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units''')
    # Watch totals, events and hourly hits all derive from the same raw item rows.
    db.execute(f"""INSERT INTO events
        SELECT r.gid,f.utc,r.trial_id,'wish',SUM(i.unit_count)
        FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id
        CROSS JOIN floors f ON f.trial_id=r.trial_id
        WHERE {BOOK_SQL} AND i.spell_id=8390 GROUP BY r.trial_id
        UNION ALL
        SELECT r.gid,f.utc,r.trial_id,'rod',SUM(i.unit_count)
        FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id
        CROSS JOIN floors f ON f.trial_id=r.trial_id
        WHERE i.item_id='rod_wish' GROUP BY r.trial_id
        UNION ALL
        SELECT r.gid,f.utc,r.trial_id,'jure',SUM(i.unit_count)
        FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id
        CROSS JOIN floors f ON f.trial_id=r.trial_id
        WHERE i.item_id='water_jure' GROUP BY r.trial_id""")
    db.execute("""INSERT INTO hours
        SELECT r.gid,r.hour,COUNT(*),
          SUM(EXISTS(SELECT 1 FROM events e WHERE e.trial_id=r.trial_id AND e.target='wish')),
          SUM(EXISTS(SELECT 1 FROM events e WHERE e.trial_id=r.trial_id AND e.target='rod'))
        FROM ready r GROUP BY r.gid,r.hour
        ON CONFLICT(gid,hour) DO UPDATE SET floors=floors+excluded.floors,wish=wish+excluded.wish,rod=rod+excluded.rod""")
    aggregate_placement(db)
    aggregate_watch_hours(db)
    aggregate_effects(db)
    aggregate_shrines(db)
    db.execute('INSERT INTO valid_trials SELECT trial_id,gid FROM ready')
    db.execute('DELETE FROM pending WHERE trial_id IN (SELECT trial_id FROM ready)')
    bump(db)
    return n

def aggregate(db):
    n=0
    while True:
        db.execute('BEGIN IMMEDIATE')
        try:
            # Legacy duplicate cursors may have inserted already-validated markers.
            if db.execute('DELETE FROM pending WHERE EXISTS(SELECT 1 FROM valid_trials v WHERE v.trial_id=pending.trial_id)').rowcount: bump(db)
            count=aggregate_batch(db)
            db.commit()
        except BaseException:
            db.rollback(); raise
        n+=count
        if count<BATCH_TRIALS: return n

def init_watch_hours(db,placement_missing=False):
    if exists(db,'watch_hours') and not placement_missing: return
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS watch_hours(scope TEXT,gid TEXT,hour TEXT,target TEXT,
            hits INTEGER NOT NULL,units INTEGER NOT NULL,
            PRIMARY KEY(scope,gid,hour,target)) WITHOUT ROWID""")
        db.execute('DELETE FROM watch_hours')
        # Legacy versions are rebuilt from raw logs immediately after initialization.
        if db.execute('PRAGMA user_version').fetchone()[0]>=SCHEMA_VERSION:
            db.execute("""INSERT INTO watch_hours
                SELECT 'all',gid,SUBSTR(COALESCE(utc,''),1,13)||':00Z',target,COUNT(*),SUM(units)
                FROM events GROUP BY gid,3,target
                UNION ALL
                SELECT scope,gid,hour,target,COUNT(*),SUM(units)
                FROM placement_events GROUP BY scope,gid,hour,target""")
            bump(db)

def aggregate_watch_hours(db):
    db.execute("""INSERT INTO watch_hours
        SELECT 'all',r.gid,r.hour,e.target,COUNT(*),SUM(e.units)
        FROM ready r CROSS JOIN events e ON e.trial_id=r.trial_id
        GROUP BY r.gid,r.hour,e.target
        UNION ALL
        SELECT e.scope,r.gid,r.hour,e.target,COUNT(*),SUM(e.units)
        FROM ready r CROSS JOIN placement_events e ON e.trial_id=r.trial_id
        GROUP BY e.scope,r.gid,r.hour,e.target
        ON CONFLICT(scope,gid,hour,target) DO UPDATE SET hits=hits+excluded.hits,units=units+excluded.units""")

def watch_quantities(db,scope,history=True,cutoff=''):
    hours="""SELECT gid,hour,SUM(CASE WHEN target='wish' THEN units ELSE 0 END),
        SUM(CASE WHEN target='rod' THEN units ELSE 0 END),
        SUM(CASE WHEN target='jure' THEN units ELSE 0 END)
        FROM watch_hours WHERE scope=? AND hour>=? GROUP BY gid,hour ORDER BY hour,gid"""
    hourly=[list(r) for r in db.execute(hours,(scope,cutoff))]
    if scope=='all':
        source="events"; where="1"; args=()
    else:
        source="placement_events"; where="scope=?"; args=(scope,)
    jure_history=[list(r) for r in db.execute(
        f"SELECT gid,utc,target,units FROM {source} WHERE {where} AND target='jure' ORDER BY utc DESC,trial_id LIMIT 500",args)] if history else []
    return hourly,jure_history

def export(db,out,limit=20,history=True,hour_days=0):
    out=Path(out)
    if hour_days<0 or limit<=0: raise ValueError('max_json_mib は正の値、public_hour_days は0以上にしてください。')
    recent=db.execute('SELECT MAX(hour) FROM hours').fetchone()[0] if hour_days else None
    cutoff=''
    if hour_days and recent:
        try:
            cutoff=(dt.datetime.fromisoformat(recent.replace('Z','+00:00'))-dt.timedelta(days=hour_days)).strftime('%Y-%m-%dT%H:00Z')
        except ValueError: pass
    signature=json.dumps([str(out.resolve()),meta_get(db,'revision'),limit,history,hour_days,cutoff])
    if out.is_file():
        st=out.stat()
        if meta_get(db,'export_cache')==json.dumps([signature,st.st_size,st.st_mtime_ns]):
            return st.st_size
    def cache():
        st=out.stat()
        with db: meta_set(db,'export_cache',json.dumps([signature,st.st_size,st.st_mtime_ns]))
        return st.st_size
    cohorts=[]
    for r in db.execute('SELECT * FROM cohorts ORDER BY gid'):
        cohorts.append({'id':r['gid'],**json.loads(r['dims']),'label':r['label'],'floors':r['floors'],'objects':r['objects'],'units':r['units']})
    data={'version':2,'demo':False,'updated':dt.datetime.now(dt.timezone.utc).isoformat(),'cohorts':cohorts,'stats':[list(r) for r in db.execute('SELECT * FROM stats ORDER BY gid,kind,item_id,spell_id')],'hours':[list(r) for r in db.execute('SELECT * FROM hours WHERE hour>=? ORDER BY hour,gid',(cutoff,))],'history':[list(r) for r in db.execute("SELECT gid,utc,target,units FROM events WHERE target<>'jure' ORDER BY utc DESC,trial_id,target LIMIT 500")] if history else [],'history_enabled':history,'pending':db.execute('SELECT COUNT(*) FROM pending').fetchone()[0]}
    # Same v2 JSON row contract; the distinct effect kind avoids altering wish/book counts.
    data['quantity_targets']=['wish','rod','jure']
    data['hour_cutoff']=cutoff or None
    data['hour_window_days']=hour_days
    data['hour_units'],data['jure_history']=watch_quantities(db,'all',history,cutoff)
    data['effect_details']=1
    data['shrine_details']=2
    data['stats'].extend(effect_export(db,'all'))
    data['stats'].extend(shrine_export(db,'all'))
    # Publish only aggregates, not individual installed-state records.
    data['placement']={}
    for scope in PLACEMENTS:
        data['placement'][scope]={
            'totals':[list(r) for r in db.execute(
                "SELECT gid,SUM(objects),SUM(units) FROM placement_stats WHERE scope=? AND kind='item' GROUP BY gid ORDER BY gid",(scope,))],
            'stats':[list(r) for r in db.execute(
                'SELECT gid,kind,item_id,spell_id,name,spell_name,alias,hits,objects,units FROM placement_stats WHERE scope=? ORDER BY gid,kind,item_id,spell_id',(scope,))],
            'hour_hits':[list(r) for r in db.execute(
                "SELECT gid,hour,SUM(CASE WHEN target='wish' THEN hits ELSE 0 END),SUM(CASE WHEN target='rod' THEN hits ELSE 0 END) FROM watch_hours WHERE scope=? AND hour>=? AND target<>'jure' GROUP BY gid,hour ORDER BY hour,gid",(scope,cutoff))],
            'history':[list(r) for r in db.execute(
                "SELECT gid,utc,target,units FROM placement_events WHERE scope=? AND target<>'jure' ORDER BY utc DESC,trial_id,target LIMIT 500",(scope,))] if history else [],
        }
        data['placement'][scope]['stats'].extend(effect_export(db,scope))
        data['placement'][scope]['stats'].extend(shrine_export(db,scope))
        data['placement'][scope]['hour_units'],data['placement'][scope]['jure_history']=watch_quantities(db,scope,history,cutoff)
    out=Path(out)
    if out.exists():
        try:
            old=json.loads(out.read_text(encoding='utf-8')); old.pop('updated',None)
            if old=={k:v for k,v in data.items() if k!='updated'} and out.stat().st_size<=limit*1024*1024: return cache()
        except (OSError,ValueError): pass
    b=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    if len(b)>limit*1024*1024: raise ValueError(f'公開JSONが上限 {limit} MiB を超えました。既存公開データは維持します。')
    out=Path(out); out.parent.mkdir(parents=True,exist_ok=True); tmp=out.with_suffix('.tmp'); tmp.write_bytes(b); tmp.replace(out)
    if len(b)>limit*1024*1024*0.8: print(f'注意: 公開JSONが上限の80%を超えました。public_hour_daysなどを確認してください。',flush=True)
    return cache()

def connect(path):
    db=sqlite3.connect(path,timeout=10); db.row_factory=sqlite3.Row; return db

@contextmanager
def update_lock(state):
    # OS advisory lock is released even after termination. Never unlink it.
    with (state/'update.lock').open('a+b') as handle:
        if handle.tell()==0: handle.write(b'0'); handle.flush()
        handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('別の集計・公開処理が実行中です。現在の処理が完了してから実行してください。') from exc
        try: yield
        finally:
            handle.seek(0)
            if os.name=='nt': msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(handle.fileno(),fcntl.LOCK_UN)

def update(folder,state,out,limit,history,hour_days=0,publish=False):
    folder=Path(folder).resolve(); state=Path(state).resolve(); state.mkdir(parents=True,exist_ok=True)
    if not list(folder.glob('floors_*.csv')): raise ValueError('v2の floors_*.csv がありません。記録フォルダを確認してください。')
    with update_lock(state):
        with closing(connect(state/'analytics.sqlite3')) as db, db:
            init(db)
            # A floor marker represents a completed write to the item log.
            f=ingest(db,folder,'floors',FLOOR_FIELDS,FLOOR_INTS)
            i=ingest(db,folder,'items',ITEM_FIELDS,ITEM_INTS)
            n=aggregate(db); size=export(db,out,limit,history,hour_days)
            print(f'取り込み: floors {f:,}, items {i:,} / 新規有効試行 {n:,} / JSON {size:,} bytes',flush=True)
        if publish: git_publish()
    return n

def git_publish():
    def git(*a):
        try: return subprocess.run(['git',*a],cwd=ROOT,check=True,text=True,capture_output=True,timeout=120)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f'git {a[0]} failed: {exc.stderr.strip() or exc.stdout.strip()}') from exc
    branch=git('branch','--show-current').stdout.strip()
    if not branch: raise RuntimeError('Gitのブランチを確認してください（detached HEAD）。')
    upstream=git('rev-parse','--abbrev-ref','--symbolic-full-name','@{upstream}').stdout.strip()
    remote=git('config','--get',f'branch.{branch}.remote').stdout.strip()
    dest=git('config','--get',f'branch.{branch}.merge').stdout.strip()
    if not remote or remote=='.' or not dest.startswith('refs/heads/'):
        raise RuntimeError('GitHubの公開用ブランチのupstreamを確認してください。')
    if git('ls-files','--','private','settings.json','*.csv','*.sqlite3*').stdout.strip():
        raise RuntimeError('生ログ・設定・DBがGitで追跡されています。公開前に手動で確認してください。')
    status=git('status','--porcelain','--untracked-files=no').stdout.splitlines()
    if any(line not in (' M docs/data.json','M  docs/data.json','MM docs/data.json') for line in status):
        raise RuntimeError('data.json以外の変更があります。先に手動で整理してください。')
    # Check each unpushed commit, not just net diff (reverted private files also matter).
    changed={line for line in git('log','--format=','--name-only',f'{upstream}..HEAD').stdout.splitlines() if line.strip()}
    if changed-{'docs/data.json'}:
        raise RuntimeError('data.json以外の未公開コミットがあります。内容を確認して手動で公開してください。')
    git('add','--','docs/data.json')
    if git('diff','--cached','--name-only').stdout.strip()=='docs/data.json':
        git('commit','-m','Update analytics snapshot','--','docs/data.json')
    if git('rev-list','--count',f'{upstream}..HEAD').stdout.strip()!='0':
        git('push',remote,'HEAD:'+dest)

def config():
    c=json.loads((ROOT/'settings.json').read_text(encoding='utf-8-sig'))
    if not isinstance(c,dict): raise ValueError('settings.json はJSONオブジェクトにしてください。')
    if not isinstance(c.get('publish_history',True),bool):
        raise ValueError('publish_history は true または false にしてください。')
    for k,default,minimum in [('interval_seconds',900,1),('max_json_mib',20,1),('public_hour_days',0,0)]:
        value=c.get(k,default)
        if type(value) is not int or value<minimum: raise ValueError(f'{k} は {minimum} 以上の整数にしてください。')
    return c

def main():
    p=argparse.ArgumentParser(); p.add_argument('--loop',action='store_true'); p.add_argument('--publish',action='store_true'); a=p.parse_args(); c=config()
    if not c.get('log_folder'): raise SystemExit('settings.json の log_folder を設定してください。')
    interval=max(600,int(c.get('interval_seconds',900)))
    while True:
        try:
            n=update(c['log_folder'],ROOT/'private',ROOT/'docs/data.json',int(c.get('max_json_mib',20)),bool(c.get('publish_history',True)),int(c.get('public_hour_days',0)),a.publish)
        except Exception as e:
            print('ERROR:',e,flush=True)
            if not a.loop: raise
        if not a.loop: break
        time.sleep(interval)
if __name__=='__main__': main()
