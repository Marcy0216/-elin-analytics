"""Regression tests for v2.8, in addition to the original v2.7.1 suite."""
import csv
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import analytics as a
import effect_details as effects
from schema_v2 import FLOOR_FIELDS, ITEM_FIELDS


class TestV28(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.logs=self.root/'logs'; self.logs.mkdir()
        self.state=self.root/'state'
        self.out=self.root/'data.json'

    def write(self,kind,rows,part=1,append=False):
        p=self.logs/f'{kind}_{part:06}.csv'
        fields=FLOOR_FIELDS if kind=='floors' else ITEM_FIELDS
        header=not append or not p.exists()
        with p.open('a' if append else 'w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=fields)
            if header: w.writeheader()
            w.writerows(rows)
        return p

    def floor(self,t,items,utc='2026-12-24T00:00:00Z',**kw):
        f=dict(trial_id=t,session_id='s',trial_seq=1,utc=utc,zone_id='void',
               total_objects=len(items),total_units=sum(i['unit_count'] for i in items))
        f.update(kw); return f

    def item(self,t,k=1,id='372',n=1,spell=None,trait='',**kw):
        d=dict(trial_id=t,session_id='s',trial_seq=1,item_seq=k,item_id=id,
               unit_count=n,spell_id=spell,trait=trait,installed='False')
        d.update(kw);return d

    def update(self,days=0):
        return a.update(self.logs,self.state,self.out,20,True,days)

    def data(self):
        return json.loads(self.out.read_text())

    def db(self):
        return a.connect(self.state/'analytics.sqlite3')

    def stats(self,scope,kind,key):
        d=self.data();rows=d['stats'] if scope=='all' else d['placement'][scope]['stats']
        return [r for r in rows if r[1]==kind and r[3]==key]

    def test_watch_sources_and_nonbook_effect(self):
        items=[self.item('a',spell=8390,n=2),
               self.item('a',2,id='scroll_random',spell=8390,trait='TraitScrollRandom',n=3),
               self.item('a',3,id='mod_book',spell=8390,trait='TraitBaseSpellbook',n=4),
               self.item('a',4,id='372',n=1),
               self.item('a',5,id='rod_wish',n=3,installed='True')]
        self.write('floors',[self.floor('a',items,wish_books=999,wish_rods=999)])
        self.write('items',items)
        self.assertEqual(self.update(),1)
        d=self.data()
        self.assertEqual(self.stats('all','watch','wish')[0][7:],[1,2,6])
        self.assertEqual(self.stats('all','watch','books')[0][7:],[1,3,7])
        self.assertEqual(sum(r[2] for r in d['hour_units']),6)
        self.assertEqual(sum(r[3] for r in d['hour_units']),3)
        self.assertEqual(d['hours'][0][3:],[1,1])
        self.assertEqual(sum(r[3] for r in d['history'] if r[2]=='wish'),6)
        self.assertFalse(any(r[1]=='spell' and r[2]=='scroll_random' for r in d['stats']))

    def test_late_item_and_conflicting_duplicate_block(self):
        i=self.item('a',id='apple')
        self.write('floors',[self.floor('a',[i])])
        self.write('items',[i]); self.update(); original=self.out.read_bytes()
        self.write('items',[i],part=2) # exact duplicate, no counting
        self.assertEqual(self.update(),0)
        self.assertEqual(original,self.out.read_bytes())
        self.write('items',[self.item('a',id='pearl')],part=3)
        with self.assertRaisesRegex(ValueError,'競合'): self.update()
        (self.logs/'items_000003.csv').unlink()
        self.write('items',[self.item('a',2,id='water_jure')],part=4)
        with self.assertRaisesRegex(sqlite3.IntegrityError,'late item'): self.update()
        self.assertEqual(original,self.out.read_bytes())
        with self.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM valid_items").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM items").fetchone()[0],1)

    def test_same_size_rewrite_rejected(self):
        i=self.item('a',id='apple')
        self.write('floors',[self.floor('a',[i])])
        path=self.write('items',[i]);self.update(); original=self.out.read_bytes();st=path.stat()
        self.write('items',[self.item('a',id='pearl')])
        self.assertEqual(path.stat().st_size,st.st_size)
        os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns+2_000_000_000))
        with self.assertRaisesRegex(ValueError,'変更・短縮'): self.update()
        self.assertEqual(original,self.out.read_bytes())

    def test_malformed_complete_tail_is_error(self):
        i=self.item('a',id='apple'); self.write('floors',[self.floor('a',[i])])
        path=self.write('items',[i]); self.update(); original=self.out.read_bytes()
        with path.open('ab') as f: f.write(b'"bad"x\n')
        with self.assertRaisesRegex(ValueError,'CSV解析エラー'): self.update()
        self.assertEqual(original,self.out.read_bytes())

    def test_metadata_and_catalog_refresh(self):
        i=self.item('a',id='scroll_random',ref_val=999999)
        j=self.item('b',id='scroll_random',ref_val=999999,spell=999999,spell_name_jp='新名称',spell_alias='NewName')
        self.write('floors',[self.floor('a',[i]),self.floor('b',[j])])
        self.write('items',[i]);self.update()
        self.assertEqual(self.stats('all','effect','999999')[0][5],'Element #999999')
        self.write('items',[j],part=2);self.update()
        self.assertEqual(self.stats('all','effect','999999')[0][5:7],['新名称','NewName'])
        # Catalog change must update catalog-only names without changing counts.
        raw=json.loads(effects.CATALOG_PATH.read_text())
        raw['elements']['8200']=['更新テレポート','SpTeleport']
        newcat=self.root/'catalog.json';newcat.write_text(json.dumps(raw,ensure_ascii=False))
        k=self.item('c',id='rod_random',ref_val=8200)
        self.write('floors',[self.floor('c',[k])],part=2)
        self.write('items',[k],part=3);self.update()
        self.assertEqual(self.stats('all','effect','8200')[0][5],'テレポート')
        with patch.object(effects,'CATALOG_PATH',newcat):
            self.assertEqual(self.update(),0)
            self.assertEqual(self.stats('all','effect','8200')[0][5],'更新テレポート')
            self.assertEqual(self.stats('all','effect','999999')[0][5:7],['新名称','NewName'])

    def test_window_and_noop(self):
        i=self.item('a',id='water_jure',n=2)
        j=self.item('b',id='water_jure',n=3)
        self.write('floors',[self.floor('a',[i],utc='2026-01-01T00:00:00Z'),self.floor('b',[j])])
        self.write('items',[i,j]);self.update()
        whole=self.data();self.assertEqual(sum(r[4] for r in whole['hour_units']),5)
        stamp=self.out.stat().st_mtime_ns
        with patch('analytics.watch_quantities',side_effect=AssertionError('unchanged export should be skipped')):
            self.assertEqual(self.update(),0)
        self.assertEqual(self.out.stat().st_mtime_ns,stamp)
        self.update(30);short=self.data()
        self.assertEqual(sum(r[4] for r in short['hour_units']),3)
        self.assertEqual(whole['stats'],short['stats'])
        self.assertEqual(whole['cohorts'],short['cohorts'])
        self.assertTrue(short['hour_cutoff'])
        self.update(0)
        self.assertEqual(sum(r[4] for r in self.data()['hour_units']),5)

    def test_os_lock(self):
        self.state.mkdir()
        with a.update_lock(self.state):
            with self.assertRaisesRegex(RuntimeError,'実行中'):
                with a.update_lock(self.state): self.fail('nested lock')
        with a.update_lock(self.state): pass

    def test_v28_rebuild_and_rollback(self):
        i=self.item('a',id='water_jure')
        self.write('floors',[self.floor('a',[i])]);self.write('items',[i]);self.update()
        original=self.out.read_bytes()
        with self.db() as db:
            db.execute('PRAGMA user_version=0')
            db.execute("UPDATE stats SET units=999")
            db.execute("UPDATE events SET units=999")
        with patch('analytics.aggregate_batch',side_effect=RuntimeError('simulated failure')):
            with self.assertRaisesRegex(RuntimeError,'simulated failure'): self.update()
        with self.db() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT units FROM events').fetchone()[0],999)
        self.assertEqual(self.out.read_bytes(),original)
        self.assertEqual(self.update(),0)
        self.assertEqual(self.out.read_bytes(),original)
        with self.db() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],28)

    def test_sql_limits(self):
        from local_server import query
        if not hasattr(sqlite3.Connection,'setlimit'): self.skipTest('Python 3.11+ only')
        i=self.item('a',id='water_jure')
        self.write('floors',[self.floor('a',[i])]);self.write('items',[i]);self.update()
        dbfile=self.state/'analytics.sqlite3'
        self.assertEqual(query('SELECT COUNT(*) FROM valid_items',dbfile)['rows'],[[1]])
        with self.assertRaises(sqlite3.DatabaseError): query('DELETE FROM items',dbfile)
        with self.assertRaises(sqlite3.DatabaseError): query('SELECT randomblob(2000000)',dbfile)
        self.assertTrue(query('WITH RECURSIVE t(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM t WHERE n<2000) SELECT n FROM t',dbfile)['truncated'])

if __name__=='__main__': unittest.main()
