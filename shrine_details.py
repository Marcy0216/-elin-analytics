"""Shrine breakdown with display-only normalization; raw logs stay intact."""
import re

# All vanilla shrines use statue_power; ref_val is a list index, including 0.
FILTER = "i.item_id='statue_power'"
REF = "COALESCE(CAST(i.ref_val AS TEXT),'unknown')"
DISPLAY = "s.clean_name"
VARIANT = f"({REF}) || ':' || ({DISPLAY})"
NAME = f"""CASE WHEN ({DISPLAY})='' OR LOWER({DISPLAY}) IN ('祠','★祠','shrine','statue_power')
                    THEN '祠（詳細名不明）'
                    ELSE ({DISPLAY}) END"""
ALIAS = "'ref_val=' || " + REF
PLACEMENT = """CASE LOWER(TRIM(COALESCE(i.installed,'')))
    WHEN 'false' THEN 'floor' WHEN '0' THEN 'floor'
    WHEN 'true' THEN 'installed' WHEN '1' THEN 'installed' END"""

# Unity/TMP formatting only. Do not strip arbitrary text in brackets or ★.
_RICH_TEXT = re.compile(
    r'\\?</?(?:color|alpha|size|b|i|u|s|mark|sub|sup|font|font-weight|style|voffset|align|link|nobr|noparse|cspace|mspace|indent|line-height|margin|width|rotate|gradient)(?:\s*=[^<>]*|\s+[^<>]*)?\s*>',
    re.IGNORECASE)
_UID_SUFFIX = re.compile(r'\s*[（(]\s*UID\s*[:：]\s*[+-]?[0-9]+\s*[）)]\s*$', re.IGNORECASE)


def normalize_shrine_name(value):
    """Keep the shrine name/material exactly; remove formatting & trailing UIDs."""
    name = _RICH_TEXT.sub('', value or '').strip()
    while True:
        clean = _UID_SUFFIX.sub('', name).strip()
        if clean == name:
            return name
        name = clean


def _exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone() is not None


def _populate_names(db, backfill=False):
    # Store only shrine names. No Python UDF is required to read SQL views later.
    db.create_function('normalize_shrine_name', 1, normalize_shrine_name, deterministic=True)
    if backfill:
        index = 'items_id' if _exists(db, 'items_id') else 'items_id_idx'
        source = f'items i INDEXED BY {index} CROSS JOIN valid_trials r ON r.trial_id=i.trial_id'
    else:
        source = 'ready r CROSS JOIN items i NOT INDEXED ON i.trial_id=r.trial_id'
    db.execute(f"""INSERT INTO shrine_names
        SELECT i.trial_id,i.item_seq,normalize_shrine_name(i.display_name)
        FROM {source} WHERE {FILTER}
        ON CONFLICT(trial_id,item_seq) DO NOTHING""")


def ensure_shrine_view(db):
    # A savepoint also protects standalone schema_v2 migrations; it nests
    # inside analytics.init_shrines' transaction without committing it.
    db.execute('SAVEPOINT ensure_shrine_view')
    try:
        if not _exists(db, 'shrine_names'):
            db.execute("""CREATE TABLE shrine_names(
                trial_id TEXT,item_seq INTEGER,clean_name TEXT NOT NULL,
                PRIMARY KEY(trial_id,item_seq)) WITHOUT ROWID""")
            _populate_names(db, backfill=True)
            # Replace the v2.7 view, including in standalone databases.
            db.execute('DROP VIEW IF EXISTS valid_shrine_items')
        db.execute(f"""CREATE VIEW IF NOT EXISTS valid_shrine_items AS
            SELECT i.*, {VARIANT} AS shrine_variant_id,
                   {NAME} AS shrine_name_jp, {ALIAS} AS shrine_ref
            FROM valid_items i JOIN shrine_names s USING(trial_id,item_seq)
            WHERE {FILTER}""")
        db.execute('RELEASE ensure_shrine_view')
    except BaseException:
        db.execute('ROLLBACK TO ensure_shrine_view')
        db.execute('RELEASE ensure_shrine_view')
        raise


def _aggregate(db, backfill=False):
    # Iterate only the normalized shrine records, or the new ready trials.
    if backfill:
        source = """shrine_names s CROSS JOIN items i ON i.trial_id=s.trial_id AND i.item_seq=s.item_seq
                    CROSS JOIN valid_trials r ON r.trial_id=s.trial_id"""
    else:
        source = """ready r CROSS JOIN shrine_names s ON s.trial_id=r.trial_id
                    CROSS JOIN items i ON i.trial_id=s.trial_id AND i.item_seq=s.item_seq"""
    db.execute(f"""WITH shrines AS (
        SELECT r.gid,i.trial_id,i.unit_count,
               {VARIANT} AS variant_id,{NAME} AS name,{ALIAS} AS alias,
               {PLACEMENT} AS placement
        FROM {source} WHERE {FILTER}
    ), scoped AS (
        SELECT 'all' AS scope,* FROM shrines
        UNION ALL
        SELECT placement AS scope,* FROM shrines WHERE placement IS NOT NULL
    )
    INSERT INTO shrine_stats_v2
        SELECT scope,gid,variant_id,MAX(name),MAX(alias),
               COUNT(DISTINCT trial_id),COUNT(*),SUM(unit_count)
        FROM scoped GROUP BY scope,gid,variant_id
        ON CONFLICT(scope,gid,variant_id) DO UPDATE SET
            hits=hits+excluded.hits,objects=objects+excluded.objects,units=units+excluded.units""")


def aggregate_shrines(db):
    _populate_names(db)
    _aggregate(db)


def init_shrines(db):
    """One-time atomic backfill from v2.6/v2.7, including UID-split records."""
    if _exists(db, 'shrine_stats_v2'):
        return
    db.execute('BEGIN')
    try:
        db.execute('DROP VIEW IF EXISTS valid_shrine_items')
        db.execute('DROP TABLE IF EXISTS shrine_names')
        db.execute('DROP TABLE IF EXISTS shrine_stats')
        print('祠の名前からUID・装飾タグを除去して既存有効ログを再集計中…（初回のみ）', flush=True)
        ensure_shrine_view(db)
        db.execute("""CREATE TABLE shrine_stats_v2(
            scope TEXT,gid TEXT,variant_id TEXT,name TEXT,alias TEXT,
            hits INTEGER,objects INTEGER,units INTEGER,
            PRIMARY KEY(scope,gid,variant_id)) WITHOUT ROWID""")
        _aggregate(db, backfill=True)
        db.commit()
    except BaseException:
        db.rollback()
        raise


def shrine_export(db, scope):
    # 'spell_id' slot is a variant key for kind=shrine; not a magic Element ID.
    return [list(r) for r in db.execute("""SELECT gid,'shrine','statue_power',
        variant_id,name,'',alias,hits,objects,units FROM shrine_stats_v2
        WHERE scope=? ORDER BY gid,variant_id""", (scope,))]
