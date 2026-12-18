import csv,json,tempfile,unittest
from pathlib import Path
from analytics import *
class Test(unittest.TestCase):
    def test_incremental(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); logs=p/'logs';logs.mkdir(); state=p/'state';out=p/'data.json'
            def write(kind,fields,rows,mode='a',part=1):
                path=logs/f'{kind}_{part:06}.csv'; new=not path.exists()
                with path.open(mode,encoding='utf-8',newline='') as f:
                    w=csv.DictWriter(f,fieldnames=fields); 
                    if new:w.writeheader()
                    w.writerows(rows)
                return path
            def floor(t,seq,n,u,w=0,r=0,lv=2):return dict(trial_id=t,session_id='session',trial_seq=seq,utc=f'2026-12-17T0{seq}:00:00Z',zone_id='void',zone_name='すくつ',floor_lv=lv,danger_lv=50,total_objects=n,total_units=u,wish_books=w,wish_rods=r)
            def item(t,seq,num,units,id='372',spell=8390):return dict(trial_id=t,session_id='session',trial_seq=seq,item_seq=num,item_id=id,unit_count=units,item_name_jp='魔法書\nテスト',spell_id=spell,spell_alias='SpWish' if spell else '',spell_name_jp='願い' if spell else '')
            write('floors',FLOOR_FIELDS,[floor('a',1,2,3,3),floor('b',2,0,0),floor('c',3,1,1,0,1,3)])
            write('items',ITEM_FIELDS,[item('a',1,1,1),item('a',1,2,2)])
            self.assertEqual(update(logs,state,out,20,True),2)
            d=json.loads(out.read_text());self.assertEqual(sum(c['floors'] for c in d['cohorts']),2);self.assertEqual(d['pending'],1)
            wish=next(r for r in d['stats'] if r[1]=='watch' and r[3]=='wish');self.assertEqual(wish[7:],[1,2,3])
            self.assertEqual(update(logs,state,out,20,True),0)
            write('items',ITEM_FIELDS,[item('c',3,1,1,'rod_wish',None)],part=2)
            self.assertEqual(update(logs,state,out,20,True),1)
            d=json.loads(out.read_text());self.assertEqual(d['pending'],0);self.assertEqual(sum(c['floors'] for c in d['cohorts']),3)
            self.assertEqual(len(d['history']),2)
            self.assertEqual(update(logs,state,out,20,False),0);self.assertEqual(json.loads(out.read_text())['history'],[])
            # A partial physical line is not committed; next refresh reads complete record.
            f=logs/'floors_000001.csv'; import io
            s=io.StringIO(newline='');csv.DictWriter(s,fieldnames=FLOOR_FIELDS).writerow(floor('d',4,0,0)); b=s.getvalue().encode()
            with f.open('ab') as h:h.write(b[:len(b)//2])
            self.assertEqual(update(logs,state,out,20,True),0)
            with f.open('ab') as h:h.write(b[len(b)//2:])
            self.assertEqual(update(logs,state,out,20,True),1)
    def test_placement_and_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); logs=p/'logs'; logs.mkdir(); state=p/'state'; out=p/'data.json'
            def write(kind,fields,rows,part=1):
                with (logs/f'{kind}_{part:06}.csv').open('w',encoding='utf-8',newline='') as f:
                    w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
            def floor(t,seq,n,u,w=0,r=0,lv=2):
                return dict(trial_id=t,session_id='session',trial_seq=seq,utc=f'2026-12-17T0{seq}:00:00Z',zone_id='void',zone_name='すくつ',floor_lv=lv,danger_lv=50,total_objects=n,total_units=u,wish_books=w,wish_rods=r)
            def item(t,seq,k,n,installed,id='372',spell=8390):
                return dict(trial_id=t,session_id='session',trial_seq=seq,item_seq=k,item_id=id,unit_count=n,item_name_jp=id,spell_id=spell,installed=installed)
            # The same wish book appears in both states on the same trial.
            # Two floor stacks count as ONE floor. An unknown value is in all only.
            write('floors',FLOOR_FIELDS,[floor('a',1,5,18,10,3),floor('b',2,0,0),floor('c',3,2,8,2,6,3),floor('d',4,1,1,1)])
            write('items',ITEM_FIELDS,[item('a',1,1,2,'False'),item('a',1,2,3,'0'),item('a',1,3,5,'True'),item('a',1,4,3,'false','rod_wish',None),item('a',1,5,5,'','unknown',None),item('c',3,1,2,'1'),item('c',3,2,6,'TRUE','rod_wish',None)])
            self.assertEqual(update(logs,state,out,20,True),3)
            data=json.loads(out.read_text())
            self.assertEqual(data['version'],2)
            self.assertEqual(data['pending'],1)
            self.assertEqual(sum(c['floors'] for c in data['cohorts']),3)
            def totals(d,mode):
                return [sum(row[k] for row in d['placement'][mode]['totals']) for k in (1,2)]
            def stats(d,mode,target):
                rows=d['stats'] if mode=='all' else d['placement'][mode]['stats']
                return [sum(r[k] for r in rows if r[1]=='watch' and r[3]==target) for k in (7,8,9)]
            self.assertEqual(totals(data,'floor'),[3,8])
            self.assertEqual(totals(data,'installed'),[3,13])
            self.assertEqual(stats(data,'all','wish'),[2,4,12])
            self.assertEqual(stats(data,'floor','wish'),[1,2,5])
            self.assertEqual(stats(data,'installed','wish'),[2,2,7])
            self.assertEqual(stats(data,'floor','rod'),[1,1,3])
            self.assertEqual(stats(data,'installed','rod'),[1,1,6])
            self.assertEqual(sum(r[2] for r in data['placement']['floor']['hour_hits']),1)
            self.assertEqual(sum(r[2] for r in data['placement']['installed']['hour_hits']),2)
            self.assertEqual(len(data['placement']['floor']['history']),2)
            self.assertEqual(len(data['placement']['installed']['history']),3)
            # Simulate the exact v1 aggregate schema: preserve raw data / cursors / all-scope tables.
            with connect(state/'analytics.sqlite3') as db:
                db.execute('DROP TABLE placement_stats');db.execute('DROP TABLE placement_events')
            self.assertEqual(update(logs,state,out,20,True),0)
            self.assertEqual(json.loads(out.read_text()),data)
            # New logs after migration update both states without double-counting.
            write('items',ITEM_FIELDS,[item('d',4,1,1,'False')],part=2)
            self.assertEqual(update(logs,state,out,20,True),1)
            data=json.loads(out.read_text())
            self.assertEqual(totals(data,'floor'),[4,9])
            self.assertEqual(stats(data,'all','wish'),[3,5,13])
            self.assertEqual(stats(data,'floor','wish'),[2,3,6])
            self.assertEqual(stats(data,'installed','wish'),[2,2,7])
            self.assertEqual(update(logs,state,out,20,True),0)
            self.assertEqual(json.loads(out.read_text()),data)
            self.assertEqual(update(logs,state,out,20,False),0)
            data=json.loads(out.read_text())
            self.assertFalse(data['history'])
            self.assertFalse(data['placement']['floor']['history'])
            self.assertFalse(data['placement']['installed']['history'])
            self.assertEqual(sum(r[2] for r in data['placement']['floor']['hour_hits']),2)
            # Oversize export must not replace the last successful snapshot.
            before=out.read_bytes()
            with self.assertRaises(ValueError): update(logs,state,out,0,True)
            self.assertEqual(out.read_bytes(),before)

    def test_effects_backfill_and_incremental(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); logs=p/'logs'; logs.mkdir(); state=p/'state'; out=p/'data.json'
            def write(kind,fields,data,part=1):
                with (logs/f'{kind}_{part:06}.csv').open('w',encoding='utf-8',newline='') as f:
                    w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(data)
            def floor(t,seq,n,u,w=0):
                return dict(trial_id=t,session_id='session',trial_seq=seq,utc=f'2026-12-17T0{seq}:00:00Z',zone_id='void',zone_name='すくつ',floor_lv=-5,danger_lv=55,total_objects=n,total_units=u,wish_books=w,wish_rods=0)
            def item(t,seq,k,id,n,ref=None,trait='',installed='False',spell=None,spell_name='',alias=''):
                return dict(trial_id=t,session_id='session',trial_seq=seq,item_seq=k,item_id=id,unit_count=n,item_name_jp=id,ref_val=ref,trait=trait,installed=installed,spell_id=spell,spell_name_jp=spell_name,spell_alias=alias)
            # Multiple stacks and placements, unknown effect, unknown placement,
            # normal spellbook, unrelated refVal, and custom item with known trait.
            batch=[item('a',1,1,'scroll_random',2,8200,'TraitScrollRandom'),
                   item('a',1,2,'scroll_random',3,8200,'ScrollRandom','0'),
                   item('a',1,3,'scroll_random',4,8200,'','True'),
                   item('a',1,4,'rod_random',1,8200),
                   item('a',1,5,'1163',5,8400),
                   item('a',1,6,'perfume',2,999999),
                   item('a',1,7,'scroll_random',1,0),
                   item('a',1,8,'figure',2,8200),
                   item('a',1,9,'372',1,8390,'TraitSpellbookRandom',spell=8390,spell_name='願い',alias='SpWish'),
                   item('a',1,10,'mod_scroll',1,8250,'TraitScrollRandom','')]
            write('floors',FLOOR_FIELDS,[floor('a',1,len(batch),sum(i['unit_count'] for i in batch),1),floor('b',2,2,8),floor('pending',3,1,1)])
            batch2=[item('b',2,1,'scroll_random',6,8200),item('b',2,2,'scroll_random',2,8250)]
            write('items',ITEM_FIELDS,batch+batch2)
            self.assertEqual(update(logs,state,out,20,True),2)
            data=json.loads(out.read_text())
            def row(d,scope,id,effect):
                rows=d['stats'] if scope=='all' else d['placement'][scope]['stats']
                return next((r for r in rows if r[1:4]==['effect',id,effect]),None)
            self.assertEqual(row(data,'all','scroll_random','8200')[7:],[2,4,15])
            self.assertEqual(row(data,'floor','scroll_random','8200')[7:],[2,3,11])
            self.assertEqual(row(data,'installed','scroll_random','8200')[7:],[1,1,4])
            self.assertEqual(row(data,'all','scroll_random','8200')[5:7],['テレポート','SpTeleport'])
            self.assertEqual(row(data,'all','scroll_random','unknown')[7:],[1,1,1])
            self.assertEqual(row(data,'all','perfume','999999')[5],'Element #999999')
            self.assertIsNone(row(data,'all','figure','8200'))
            self.assertIsNone(row(data,'all','372','8390'))
            self.assertEqual(row(data,'all','mod_scroll','8250')[7:],[1,1,1])
            self.assertIsNone(row(data,'floor','mod_scroll','8250'))
            self.assertEqual(next(r for r in data['stats'] if r[1:4]==['watch','','books'])[9],1)
            self.assertEqual(next(r for r in data['stats'] if r[1:4]==['watch','','wish'])[9],1)
            self.assertEqual(data['pending'],1)
            # Re-create the actual v2.1 state without its new effect tables.
            # Rebuild must not re-read CSV or alter any unrelated aggregate.
            with connect(state/'analytics.sqlite3') as db:
                db.execute('DROP VIEW valid_effect_items')
                db.execute('DROP TABLE effect_stats')
                db.execute('DROP TABLE effect_catalog')
            self.assertEqual(update(logs,state,out,20,True),0)
            self.assertEqual(json.loads(out.read_text()),data)
            # Pending floor completes; effect summary adds one distinct hit/stack.
            write('items',ITEM_FIELDS,[item('pending',3,1,'scroll_random',1,8200)],part=2)
            self.assertEqual(update(logs,state,out,20,True),1)
            updated=json.loads(out.read_text())
            self.assertEqual(row(updated,'all','scroll_random','8200')[7:],[3,5,16])
            self.assertEqual(row(updated,'floor','scroll_random','8200')[7:],[3,4,12])
            self.assertEqual(update(logs,state,out,20,True),0)
            self.assertEqual(json.loads(out.read_text()),updated)
            with connect(state/'analytics.sqlite3') as db:
                self.assertEqual(db.execute("SELECT SUM(unit_count) FROM valid_effect_items WHERE item_id='scroll_random' AND effect_id='8200'").fetchone()[0],16)
                from schema_v2 import summarize
                summarize(db,logs,['zone_id'],None)
                with (logs/'summary_export'/'summary_000001.csv').open(encoding='utf-8-sig',newline='') as f:
                    hit=next(r for r in csv.DictReader(f) if r['kind']=='effect' and r['item_id']=='scroll_random' and r['spell_id']=='8200')
                self.assertEqual(hit['total_units'],'16')

    def test_jure_quantities_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);logs=p/'logs';logs.mkdir();state=p/'state';out=p/'data.json'
            def write(kind,fields,rows,part=1):
                with (logs/f'{kind}_{part:06}.csv').open('w',encoding='utf-8',newline='') as f:
                    w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
            def floor(t,seq,n,u,w=0,r=0):
                return dict(trial_id=t,session_id='session',trial_seq=seq,utc=f'2026-12-17T0{seq}:00:00Z',zone_id='void',zone_name='すくつ',floor_lv=-5,danger_lv=55,biome='Dungeon',total_objects=n,total_units=u,wish_books=w,wish_rods=r)
            def item(t,seq,k,id,n,installed='False',spell=None):
                return dict(trial_id=t,session_id='session',trial_seq=seq,item_seq=k,item_id=id,unit_count=n,item_name_jp=id,installed=installed,spell_id=spell)
            write('floors',FLOOR_FIELDS,[floor('a',1,6,20,2,1),floor('b',2,1,4),floor('pending',3,2,9)])
            write('items',ITEM_FIELDS,[item('a',1,1,'water_jure',3),item('a',1,2,'water_jure',4,'0'),item('a',1,3,'water_jure',8,'True'),item('a',1,4,'water_jure',2,''),item('a',1,5,'372',2,spell=8390),item('a',1,6,'rod_wish',1),item('b',2,1,'water_jure',4),item('pending',3,1,'water_jure',5)])
            self.assertEqual(update(logs,state,out,20,True),2)
            d=json.loads(out.read_text())
            self.assertEqual(d['quantity_targets'],['wish','rod','jure'])
            def scope(d,k):return d if k=='all' else d['placement'][k]
            def sums(d,k):
                return [sum(row[i] for row in scope(d,k)['hour_units']) for i in (2,3,4)]
            self.assertEqual(sums(d,'all'),[2,1,21])
            self.assertEqual(sums(d,'floor'),[2,1,11])
            self.assertEqual(sums(d,'installed'),[0,0,8])
            self.assertEqual([r[3] for r in d['jure_history']],[4,17])
            self.assertEqual([r[3] for r in d['placement']['floor']['jure_history']],[4,7])
            self.assertEqual([r[3] for r in d['placement']['installed']['jure_history']],[8])
            self.assertEqual(update(logs,state,out,20,True),0)
            self.assertEqual(json.loads(out.read_text()),d)
            write('items',ITEM_FIELDS,[item('pending',3,2,'water_jure',4)],part=2)
            self.assertEqual(update(logs,state,out,20,True),1)
            d=json.loads(out.read_text());self.assertEqual(sums(d,'all'),[2,1,30]);self.assertEqual(sums(d,'floor'),[2,1,20])
            self.assertEqual(update(logs,state,out,20,False),0)
            private=json.loads(out.read_text())
            self.assertEqual(sums(private,'all'),[2,1,30])
            self.assertEqual(private['jure_history'],[])
            self.assertEqual(private['placement']['floor']['jure_history'],[])

if __name__=='__main__': unittest.main()
