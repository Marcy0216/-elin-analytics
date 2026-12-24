"""Effect breakdown for v2 logs: keep item and spell totals unchanged."""
import json, hashlib
from pathlib import Path

CATALOG_PATH = Path(__file__).with_name('effect_elements.json')
SCOPES = ('all', 'floor', 'installed')
# Only classes whose source defines refVal as an Element ID. Never interpret
# arbitrary refVal values (figures, seeds, skins, etc.) as effects.
FILTER = """(i.item_id IN ('scroll','scroll_random','rod_random','1163','perfume')
 OR LOWER(COALESCE(i.trait,'')) IN (
 'scrollrandom','traitscrollrandom','rodrandom','traitrodrandom',
 'potionrandom','traitpotionrandom','perfume','traitperfume'))"""
REF = """CASE WHEN i.ref_val>0 THEN i.ref_val
                 WHEN i.spell_id>0 THEN i.spell_id END"""
EFFECT_ID = f"COALESCE(CAST(({REF}) AS TEXT),'unknown')"
# For new/custom logs, only use supplied metadata if it belongs to this ID.
NAME = f"""COALESCE(NULLIF(CASE WHEN i.spell_id=({REF}) THEN i.spell_name_jp END,''),
 e.name, CASE WHEN ({REF}) IS NULL THEN '効果不明（ref_valなし）'
 ELSE 'Element #'||({REF}) END)"""
ALIAS = f"""COALESCE(NULLIF(CASE WHEN i.spell_id=({REF}) THEN i.spell_alias END,''),
 e.alias,'')"""

def ensure_catalog(db):
    """Catalog is small; caller owns the transaction."""
    data = json.loads(CATALOG_PATH.read_text(encoding='utf-8'))
    db.execute('CREATE TABLE IF NOT EXISTS effect_catalog(id INTEGER PRIMARY KEY,name TEXT,alias TEXT)')
    db.execute("DELETE FROM effect_catalog")
    db.executemany('INSERT OR REPLACE INTO effect_catalog VALUES (?,?,?)',
                   ((int(k), *v) for k, v in data['elements'].items()))
    db.execute(f"""CREATE VIEW IF NOT EXISTS valid_effect_items AS
        SELECT i.*, {EFFECT_ID} AS effect_id, {NAME} AS effect_name_jp, {ALIAS} AS effect_alias
        FROM valid_items i LEFT JOIN effect_catalog e ON e.id=({REF})
        WHERE {FILTER}""")
    return data['game_version']

NAME_RANK = f"""CASE WHEN NULLIF(CASE WHEN i.spell_id=({REF}) THEN i.spell_name_jp END,'') IS NOT NULL THEN 2 WHEN e.name IS NOT NULL THEN 1 ELSE 0 END"""
ALIAS_RANK = f"""CASE WHEN NULLIF(CASE WHEN i.spell_id=({REF}) THEN i.spell_alias END,'') IS NOT NULL THEN 2 WHEN e.alias IS NOT NULL THEN 1 ELSE 0 END"""

def aggregate_effects(db):
    """Accumulate all/floor/installed in one pass; dedupe hits per trial."""
    db.execute('DROP TABLE IF EXISTS temp.effect_ready')
    db.execute(f"""CREATE TEMP TABLE effect_ready AS
        SELECT r.gid,i.trial_id,i.item_id,i.item_name_jp,i.unit_count,
               {EFFECT_ID} AS effect_id, {NAME} AS effect_name,
               {ALIAS} AS alias, {NAME_RANK} AS name_rank, {ALIAS_RANK} AS alias_rank,
               CASE LOWER(TRIM(COALESCE(i.installed,'')))
                   WHEN 'false' THEN 'floor' WHEN '0' THEN 'floor'
                   WHEN 'true' THEN 'installed' WHEN '1' THEN 'installed'
               END AS placement
        FROM ready r CROSS JOIN items i ON i.trial_id=r.trial_id
        LEFT JOIN effect_catalog e ON e.id=({REF}) WHERE {FILTER}""")
    # Ranking is persisted so incremental and backfilled results are identical.
    db.execute("""WITH grouped AS (
        SELECT scope,gid,item_id,effect_id,MAX(item_name_jp) AS item_name,
          MAX(printf('%d:%s',name_rank,effect_name)) AS name_key,
          MAX(printf('%d:%s',alias_rank,alias)) AS alias_key,
          COUNT(DISTINCT trial_id) AS hits,COUNT(*) AS objects,SUM(unit_count) AS units
        FROM (
          SELECT 'all' AS scope,* FROM effect_ready
          UNION ALL
          SELECT placement AS scope,* FROM effect_ready WHERE placement IS NOT NULL
        ) GROUP BY scope,gid,item_id,effect_id
    )
    INSERT INTO effect_stats
        SELECT scope,gid,item_id,effect_id,item_name,
          SUBSTR(name_key,3),SUBSTR(alias_key,3),hits,objects,units,
          CAST(SUBSTR(name_key,1,1) AS INTEGER),CAST(SUBSTR(alias_key,1,1) AS INTEGER)
        FROM grouped WHERE 1
        ON CONFLICT(scope,gid,item_id,effect_id) DO UPDATE SET
        name=MAX(name,excluded.name),
        effect_name=CASE WHEN (excluded.name_rank,excluded.effect_name)>(name_rank,effect_name)
                         THEN excluded.effect_name ELSE effect_name END,
        alias=CASE WHEN (excluded.alias_rank,excluded.alias)>(alias_rank,alias)
                   THEN excluded.alias ELSE alias END,
        name_rank=MAX(name_rank,excluded.name_rank),
        alias_rank=MAX(alias_rank,excluded.alias_rank),
        hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units""")
    db.execute('DROP TABLE temp.effect_ready')

def init_effects(db):
    """Atomic backfill of prior valid trials; raw rows and cursors untouched."""
    # Never touch the catalog on every poll. First migration and all rows commit
    # together, so an interruption does not leave a partially initialized table.
    digest=hashlib.sha256(CATALOG_PATH.read_bytes()).hexdigest()
    exists=db.execute("SELECT 1 FROM sqlite_master WHERE name='effect_stats'").fetchone()
    meta=db.execute("SELECT 1 FROM sqlite_master WHERE name='effect_build_meta'").fetchone()
    if exists and meta and {'name_rank','alias_rank'} <= {r[1] for r in db.execute('PRAGMA table_info(effect_stats)')}:
        r=db.execute('SELECT digest FROM effect_build_meta').fetchone()
        if r and r[0]==digest and db.execute("SELECT 1 FROM sqlite_master WHERE name='effect_catalog'").fetchone():
            return False
    db.execute('BEGIN')
    try:
        db.execute('DROP TABLE IF EXISTS effect_stats')
        db.execute('DROP VIEW IF EXISTS valid_effect_items')
        ensure_catalog(db)
        db.execute("""CREATE TABLE effect_stats(
          scope TEXT,gid TEXT,item_id TEXT,effect_id TEXT,name TEXT,effect_name TEXT,
          alias TEXT,hits INTEGER,objects INTEGER,units INTEGER,
          name_rank INTEGER NOT NULL,alias_rank INTEGER NOT NULL,
          PRIMARY KEY(scope,gid,item_id,effect_id)) WITHOUT ROWID""")
        db.execute('DROP TABLE IF EXISTS temp.ready')
        db.execute('CREATE TEMP TABLE ready(trial_id TEXT PRIMARY KEY,gid TEXT,hour TEXT) WITHOUT ROWID')
        last = ''
        total = db.execute('SELECT COUNT(*) FROM valid_trials').fetchone()[0]
        if total:
            print(f'巻物・杖・ポーション等の効果別集計を既存 {total:,} フロアから再構築中…（初回のみ）', flush=True)
        processed = 0
        while True:
            db.execute('DELETE FROM ready')
            db.execute("""INSERT INTO ready
                SELECT v.trial_id,v.gid,'' FROM valid_trials v
                WHERE v.trial_id>? ORDER BY v.trial_id LIMIT 10000""", (last,))
            count,last_new = db.execute('SELECT COUNT(*),MAX(trial_id) FROM ready').fetchone()
            if not count: break
            aggregate_effects(db)
            processed += count
            last = last_new
            if total:
                print(f'  効果別集計: {processed:,}/{total:,} フロア', flush=True)
        db.execute('CREATE TABLE IF NOT EXISTS effect_build_meta(digest TEXT NOT NULL)')
        db.execute('DELETE FROM effect_build_meta')
        db.execute('INSERT INTO effect_build_meta VALUES (?)',(digest,))
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='metadata'").fetchone():
            db.execute("DELETE FROM metadata WHERE key='export_cache'")
        db.commit()
        return True
    except BaseException:
        db.rollback()
        raise

def effect_export(db,scope):
    return [list(r) for r in db.execute("""SELECT gid,'effect',item_id,effect_id,name,effect_name,
         alias,hits,objects,units FROM effect_stats WHERE scope=?
         ORDER BY gid,item_id,effect_id""",(scope,))]
