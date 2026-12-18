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

if __name__=='__main__': unittest.main()
