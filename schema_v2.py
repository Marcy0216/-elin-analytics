#!/usr/bin/env python3
"""Build a disk-backed SQLite database and split CSV summaries from v2 logs."""
import argparse
import csv
import sqlite3
import sys
from pathlib import Path
from effect_details import ensure_catalog
from shrine_details import ensure_shrine_view

FLOOR_FIELDS = ['trial_id', 'session_id', 'trial_seq', 'utc', 'local_time', 'game_version', 'map_version', 'zone_id', 'zone_name', 'zone_type', 'zone_uid', 'floor_lv', 'danger_lv', 'content_lv', 'biome', 'map_seed', 'map_size', 'width', 'height', 'room_count', 'pc_lv', 'pc_fame', 'domains', 'use_domain', 'lv_mod', 'game_debug', 'prebuilt_bp', 'generate_calls', 'total_objects', 'total_units', 'spellbooks', 'wish_books', 'wish_rods']
ITEM_FIELDS = ['trial_id', 'session_id', 'trial_seq', 'item_seq', 'item_id', 'item_uid', 'item_name_jp', 'display_name', 'trait', 'category', 'unit_count', 'ref_val', 'ref_card', 'ref_name', 'spell_id', 'spell_name_jp', 'spell_alias', 'spell_lv', 'spell_chance', 'gen_lv', 'lv', 'rarity', 'rarity_value', 'quality', 'quality_lv', 'enc_lv', 'blessed_state', 'material_id', 'material_name_jp', 'idt_state', 'identified', 'charges', 'x', 'z', 'installed', 'masked', 'npc_property']
FLOOR_INTS = set("trial_seq game_version map_version zone_uid floor_lv danger_lv content_lv map_seed map_size width height room_count pc_lv pc_fame lv_mod generate_calls total_objects total_units spellbooks wish_books wish_rods".split())
ITEM_INTS = set("trial_seq item_seq item_uid unit_count ref_val spell_id spell_lv spell_chance gen_lv lv rarity_value quality quality_lv enc_lv material_id idt_state charges x z".split())
GROUP = "game_version zone_id zone_type floor_lv danger_lv content_lv biome domains use_domain lv_mod game_debug prebuilt_bp".split()
MAX_ROWS = 500000

# v2 log compatibility: the vanilla random book ID is known even in older
# logs without trait metadata. Mod books are accepted by their book trait.
BOOK_KIND_SQL = "(i.item_id='372' OR LOWER(TRIM(COALESCE(i.trait,''))) LIKE '%spellbook%')"
BOOK_SQL = f"(i.spell_id>0 AND {BOOK_KIND_SQL})"


def create_table(db, name, fields, ints, key):
    cols = ','.join(f'"{c}" {"INTEGER" if c in ints else "TEXT"}' for c in fields)
    db.execute(f'CREATE TABLE {name} ({cols}, PRIMARY KEY ({key})) WITHOUT ROWID')


def load(db, folder, name, fields, ints):
    files = sorted(folder.glob(name + '_*.csv'))
    sql = f'INSERT INTO {name} VALUES (' + ','.join('?' for _ in fields) + ')'
    count = bad = 0
    for path in files:
        with path.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.reader(f, strict=True)
            if next(reader, None) != fields:
                raise ValueError(f'Unexpected CSV schema: {path}')
            batch = []
            try:
                for row in reader:
                    try:
                        if len(row) != len(fields) or not row[0] or not row[1]:
                            raise ValueError('incomplete row')
                        vals = [(int(v) if v else None) if k in ints else v for k,v in zip(fields,row)]
                        if vals[2] is None or vals[2] < 1:
                            raise ValueError('invalid trial sequence')
                        if name == 'items' and (vals[3] is None or vals[3] < 1 or vals[10] is None or vals[10] <= 0):
                            raise ValueError('invalid item row')
                        if name == 'floors' and any(vals[fields.index(k)] is None or vals[fields.index(k)] < 0 for k in ('total_objects','total_units')):
                            raise ValueError('invalid floor row')
                        batch.append(vals)
                    except (ValueError, TypeError):
                        bad += 1
                        continue
                    if len(batch) >= 4096:
                        db.executemany(sql,batch)
                        count += len(batch)
                        batch.clear()
            except csv.Error as e:
                bad += 1
                print(f'{path}: CSV parse stopped at line {reader.line_num}: {e}',file=sys.stderr)
            if batch:
                db.executemany(sql,batch)
                count += len(batch)
        db.commit()
    print(f'{name}: {count:,} rows, {bad:,} malformed rows skipped, {len(files)} files')


def validate(db):
    db.executescript("""
    CREATE TABLE valid_trials AS
    SELECT f.trial_id FROM floors f LEFT JOIN (
      SELECT trial_id, COUNT(*) AS objects, SUM(unit_count) AS units,
             MIN(item_seq) AS lo, MAX(item_seq) AS hi,
             MIN(session_id) AS session_lo, MAX(session_id) AS session_hi,
             MIN(trial_seq) AS seq_lo, MAX(trial_seq) AS seq_hi
      FROM items GROUP BY trial_id
    ) i USING (trial_id)
    WHERE f.total_objects=COALESCE(i.objects,0)
      AND f.total_units=COALESCE(i.units,0)
      AND (f.total_objects=0 OR (i.lo=1 AND i.hi=f.total_objects
        AND i.session_lo=f.session_id AND i.session_hi=f.session_id
        AND i.seq_lo=f.trial_seq AND i.seq_hi=f.trial_seq));
    CREATE UNIQUE INDEX valid_trial_idx ON valid_trials(trial_id);
    CREATE VIEW valid_floors AS SELECT f.* FROM floors f JOIN valid_trials v USING(trial_id);
    CREATE VIEW valid_items AS SELECT i.* FROM items i JOIN valid_trials v USING(trial_id);
    CREATE INDEX items_id_idx ON items(item_id, spell_id);
    CREATE INDEX items_spell_idx ON items(spell_alias);
    """)
    n = db.execute('SELECT COUNT(*) FROM valid_trials').fetchone()[0]
    total = db.execute('SELECT COUNT(*) FROM floors').fetchone()[0]
    print(f'{n:,} valid floors; {total-n:,} incomplete floors excluded')


def summarize(db, folder, groups, uid):
    # Only the aggregation uses SQL temporary tables; no per-trial Python dict.
    db.execute('DROP TABLE IF EXISTS temp.selected')
    where = ' WHERE zone_uid=?' if uid is not None else ''
    db.execute('CREATE TEMP TABLE selected AS SELECT * FROM valid_floors'+where, (uid,) if uid is not None else ())
    cols = ','.join('"'+k+'"' for k in groups)
    db.execute('CREATE TEMP TABLE grouped AS SELECT '+cols+', COUNT(*) AS n FROM selected GROUP BY '+cols)
    db.execute('CREATE TEMP TABLE trial_group AS SELECT s.trial_id,g.rowid AS gid FROM selected s JOIN grouped g ON '+ ' AND '.join(f's."{k}" IS g."{k}"' for k in groups))
    db.execute('CREATE UNIQUE INDEX temp.trial_group_idx ON trial_group(trial_id)')
    ensure_catalog(db)
    ensure_shrine_view(db)
    # per-floor presence is distinct from count of stacks or units.
    db.executescript(f"""
    CREATE TEMP TABLE hits AS
    SELECT tg.gid, 'item' AS kind, i.item_id, '' AS spell_id,
           MAX(i.item_name_jp) AS item_name, '' AS spell_name, '' AS spell_alias,
           COUNT(DISTINCT i.trial_id) AS hit_floors, COUNT(*) AS objects, SUM(i.unit_count) AS units
    FROM trial_group tg JOIN valid_items i USING(trial_id) GROUP BY tg.gid,i.item_id
    UNION ALL
    SELECT tg.gid,'spell',i.item_id,CAST(i.spell_id AS TEXT),MAX(i.item_name_jp),MAX(i.spell_name_jp),MAX(i.spell_alias),COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count)
    FROM trial_group tg JOIN valid_items i USING(trial_id) WHERE {BOOK_SQL} GROUP BY tg.gid,i.item_id,i.spell_id
    UNION ALL
    SELECT tg.gid,'effect',i.item_id,i.effect_id,MAX(i.item_name_jp),MAX(i.effect_name_jp),MAX(i.effect_alias),COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count)
    FROM trial_group tg JOIN valid_effect_items i USING(trial_id) GROUP BY tg.gid,i.item_id,i.effect_id
    UNION ALL
    SELECT tg.gid,'shrine',i.item_id,i.shrine_variant_id,MAX(i.shrine_name_jp),'',MAX(i.shrine_ref),COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count)
    FROM trial_group tg JOIN valid_shrine_items i USING(trial_id) GROUP BY tg.gid,i.item_id,i.shrine_variant_id
    UNION ALL
    SELECT tg.gid,'all_spellbooks','','','魔法書（全種）','','',COUNT(DISTINCT i.trial_id),COUNT(*),SUM(i.unit_count)
    FROM trial_group tg JOIN valid_items i USING(trial_id) WHERE {BOOK_KIND_SQL} GROUP BY tg.gid;
    CREATE INDEX temp.hits_idx ON hits(gid,kind,item_id,spell_id);
    """)
    fixed = [('item','372','','ランダム魔法書','',''),('item','rod_wish','','願いの杖','',''),('spell','372','8390','魔法書','願い','SpWish'),('all_spellbooks','','','魔法書（全種）','','')]
    for kind,item,spell,name,sname,alias in fixed:
        db.execute('INSERT INTO hits SELECT g.rowid,?,?,?,?,?,?,0,0,0 FROM grouped g WHERE NOT EXISTS (SELECT 1 FROM hits h WHERE h.gid=g.rowid AND h.kind=? AND h.item_id=? AND h.spell_id=?)',(kind,item,spell,name,sname,alias,kind,item,spell))
    header = groups+['kind','item_id','spell_id','item_name_jp','spell_name_jp','spell_alias','floors','hit_floors','floor_rate_percent','total_objects','total_units','avg_units_per_floor','expected_floors_per_hit']
    out = folder/'summary_export'
    out.mkdir(exist_ok=True)
    for old in out.glob('summary_*.csv'):
        old.unlink()
    count=0
    stream=None
    try:
        for r in db.execute('SELECT '+','.join('g."'+k+'"' for k in groups)+',h.kind,h.item_id,h.spell_id,h.item_name,h.spell_name,h.spell_alias,g.n,h.hit_floors,h.objects,h.units FROM grouped g JOIN hits h ON h.gid=g.rowid ORDER BY g.rowid,h.hit_floors DESC,h.kind,h.item_id,h.spell_id'):
            if count % MAX_ROWS == 0:
                if stream: stream.close()
                stream=(out/f'summary_{count//MAX_ROWS+1:06d}.csv').open('w',encoding='utf-8-sig',newline='')
                writer=csv.writer(stream); writer.writerow(header)
            n,h,o,u=r[-4:]
            writer.writerow([*r[:-2],f'{100*h/n:.9f}',o,u,f'{u/n:.9f}',f'{n/h:.4f}' if h else ''])
            count+=1
    finally:
        if stream: stream.close()
    if count==0:
        with (out/'summary_000001.csv').open('w',encoding='utf-8-sig',newline='') as f: csv.writer(f).writerow(header)
    print(f'{count:,} summary rows in {out}')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',nargs='?',type=Path,default=Path('.'))
    p.add_argument('--group-by',default=','.join(GROUP),help='comma-separated floor columns')
    p.add_argument('--zone-uid',type=int)
    p.add_argument('--reuse-db',action='store_true',help='use previously imported database (does not import new CSVs)')
    args=p.parse_args()
    groups=list(dict.fromkeys(s.strip() for s in args.group_by.split(',') if s.strip()))
    if not groups or any(k not in FLOOR_FIELDS for k in groups): p.error('invalid group-by columns')
    folder=args.folder.resolve(); dest=folder/'analysis.sqlite3'; temp=folder/'analysis.building.sqlite3'
    if not args.reuse_db:
        if not list(folder.glob('floors_*.csv')): p.error('no v2 floor CSVs found')
        if temp.exists(): temp.unlink()
        with sqlite3.connect(temp) as db:
            db.execute('PRAGMA temp_store=FILE')
            create_table(db,'floors',FLOOR_FIELDS,FLOOR_INTS,'trial_id')
            create_table(db,'items',ITEM_FIELDS,ITEM_INTS,'trial_id,item_seq')
            load(db,folder,'floors',FLOOR_FIELDS,FLOOR_INTS)
            load(db,folder,'items',ITEM_FIELDS,ITEM_INTS)
            validate(db)
        db.close(); temp.replace(dest)
    elif not dest.is_file(): p.error('analysis.sqlite3 not found')
    with sqlite3.connect(dest) as db:
        db.execute('PRAGMA temp_store=FILE')
        summarize(db,folder,groups,args.zone_uid)
    db.close()

if __name__=='__main__': main()
