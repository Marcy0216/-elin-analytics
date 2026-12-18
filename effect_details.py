"""Effect breakdown for v2 logs: keep item and spell totals unchanged."""
import json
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
    db.executemany('INSERT OR REPLACE INTO effect_catalog VALUES (?,?,?)',
                   ((int(k), *v) for k, v in data['elements'].items()))
    db.execute(f"""CREATE VIEW IF NOT EXISTS valid_effect_items AS
        SELECT i.*, {EFFECT_ID} AS effect_id, {NAME} AS effect_name_jp, {ALIAS} AS effect_alias
        FROM valid_items i LEFT JOIN effect_catalog e ON e.id=({REF})
        WHERE {FILTER}""")
    return data['game_version']

def aggregate_effects(db):
    """Accumulate all/floor/installed in one pass; dedupe hits per trial."""
    db.execute('DROP TABLE IF EXISTS temp.effect_ready')
    db.execute(f"""CREATE TEMP TABLE effect_ready AS
        SELECT r.gid,i.trial_id,i.item_id,i.item_name_jp,i.unit_count,
               {EFFECT_ID} AS effect_id, {NAME} AS effect_name,
               {ALIAS} AS alias,
               CASE LOWER(TRIM(COALESCE(i.installed,'')))
                   WHEN 'false' THEN 'floor' WHEN '0' THEN 'floor'
                   WHEN 'true' THEN 'installed' WHEN '1' THEN 'installed'
               END AS placement
        FROM ready r JOIN items i USING(trial_id)
        LEFT JOIN effect_catalog e ON e.id=({REF}) WHERE {FILTER}""")
    db.execute("""INSERT INTO effect_stats
        SELECT scope,gid,item_id,effect_id,MAX(item_name_jp),MAX(effect_name),MAX(alias),
               COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM (
          SELECT 'all' AS scope,* FROM effect_ready
          UNION ALL
          SELECT placement AS scope,* FROM effect_ready WHERE placement IS NOT NULL
        ) GROUP BY scope,gid,item_id,effect_id
        ON CONFLICT(scope,gid,item_id,effect_id) DO UPDATE SET
        hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units""")
    db.execute('DROP TABLE temp.effect_ready')

def init_effects(db):
    """Atomic backfill of prior valid trials; raw rows and cursors untouched."""
    # Never touch the catalog on every poll. First migration and all rows commit
    # together, so an interruption does not leave a partially initialized table.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='effect_stats'").fetchone():
        return
    db.execute('BEGIN')
    try:
        ensure_catalog(db)
        db.execute("""CREATE TABLE effect_stats(
          scope TEXT,gid TEXT,item_id TEXT,effect_id TEXT,name TEXT,effect_name TEXT,
          alias TEXT,hits INTEGER,objects INTEGER,units INTEGER,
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
        db.commit()
    except BaseException:
        db.rollback()
        raise

def effect_export(db,scope):
    return [list(r) for r in db.execute("""SELECT gid,'effect',item_id,effect_id,name,effect_name,
         alias,hits,objects,units FROM effect_stats WHERE scope=?
         ORDER BY gid,item_id,effect_id""",(scope,))]
