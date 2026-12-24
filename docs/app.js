'use strict';
const $=id=>document.getElementById(id), nf=new Intl.NumberFormat('ja-JP'), fmt=n=>nf.format(n);
function ratio(n,d){return d>0?n/d:null}
function metrics(hits,units,floors){return {hits,units,rate:ratio(100*hits,floors),perTrial:ratio(units,floors),perUnit:units>0&&floors>0?floors/units:null,perHit:hits>0&&floors>0?floors/hits:null}}
function fmtMetric(v){if(v===null||!Number.isFinite(v))return '—';if(v!==0&&Math.abs(v)<1e-7)return v.toExponential(3);return v.toLocaleString('ja-JP',{maximumFractionDigits:7})}
const pct=(h,n)=>n?fmtMetric(100*h/n)+'%':'—';
const withUnit=(v,unit)=>v===null||!Number.isFinite(v)?'—':fmtMetric(v)+unit;
const labels={game_version:'ゲームバージョン',zone_id:'ゾーンID',floor_lv:'階層',danger_lv:'危険度',content_lv:'ContentLv',biome:'バイオーム',domains:'専門領域',use_domain:'専門領域抽選',prebuilt_bp:'事前生成BP',game_debug:'ゲームデバッグ',lv_mod:'魔法抽選Lv補正',zone_type:'ゾーンクラス',session:'セッション'};
let data=null, filtered=[], rows=[], page=0, sqlData=null, favorites=new Set();try{favorites=new Set(JSON.parse(localStorage.getItem('elin-favorites')||'[]'))}catch{}
const placementNames={all:'すべて',floor:'床落ちのみ',installed:'設置物のみ'};
function placementMode(){return data?.version===2?$('placement').value:'all'}
function placementData(){return placementMode()==='all'?null:data.placement[placementMode()]}
function activeStats(){let stats=placementData()?.stats??data.stats;return data.shrine_details===1?stats.filter(r=>r[1]!=='shrine'):stats}
function activeHistory(){let v=placementData()??data;return [...(v.history??[]),...(v.jure_history??[])].sort((a,b)=>String(b[1]).localeCompare(String(a[1]))).slice(0,500)}
function placementTotals(cohorts,mode=placementMode()){if(mode==='all'||data.version===1)return [sum(cohorts,'objects'),sum(cohorts,'units')];let ids=new Set(cohorts.map(c=>c.id));return data.placement[mode].totals.reduce((a,[id,o,u])=>ids.has(id)?[a[0]+o,a[1]+u]:a,[0,0])}
const watchNames={wish:'願いの魔法書',rod:'願いの杖',jure:'ジュア水'};
const watchIds={wish:'372 8390 SpWish',rod:'rod_wish',jure:'water_jure'};
const watchOrder=Object.keys(watchNames);
function isWatch(r){return r.kind==='watch'&&watchOrder.includes(r.spell)}
function mirrorWatch(r){return r.kind==='item'&&r.id==='water_jure'?'jure':r.kind==='item'&&r.id==='rod_wish'?'rod':r.kind==='spell'&&String(r.spell)==='8390'?'wish':null}
const kindNames={item:'アイテム合計',spell:'魔法書別',effect:'効果別',shrine:'祠の種類・素材別',watch:'注目対象'};
function rowName(r){return r.kind==='item'&&r.id==='statue_power'?'祠（全体）':r.name+(r.spellName?' / '+r.spellName:'')}
function compareRow(r){const sel=$('compareTarget');let v=r.kind==='watch'&&[...watchOrder,'books'].includes(r.spell)?r.spell:'row:'+key(r);for(let o of [...sel.options])if(o.value.startsWith('row:'))o.remove();if(v.startsWith('row:'))sel.append(new Option(rowName(r),v));sel.value=v;$('comparisonPanel').open=true;renderComparison();$('comparisonPanel').scrollIntoView({block:'start',behavior:'smooth'})}
function compareMatch(s,target){if(target==='jure')return s[1]==='item'&&s[2]==='water_jure';if(target.startsWith('item:'))return s[1]==='item'&&s[2]===target.slice(5);if(target.startsWith('row:'))return target.slice(4)===JSON.stringify([s[1],s[2],s[3]]);return s[1]==='watch'&&s[3]===target}
function el(tag,text,cls){let e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e}
function sum(a,k){return a.reduce((s,r)=>s+(r[k]||0),0)}
function time(s){if(!s)return '—';let d=new Date(s);return isNaN(d)?s:d.toLocaleString('ja-JP')}
function key(r){return JSON.stringify([r.kind,r.id,r.spell])}
function groupStats(cohorts){let ids=new Set(cohorts.map(c=>c.id)), map=new Map();for(let s of activeStats()){if(!ids.has(s[0]))continue;let r={kind:s[1],id:s[2],spell:s[3],name:s[4]||s[2],spellName:s[5],alias:s[6],hits:s[7],objects:s[8],units:s[9]};let k=key(r), old=map.get(k);if(old){old.hits+=r.hits;old.objects+=r.objects;old.units+=r.units}else map.set(k,r)}for(let [spell,name] of Object.entries(watchNames)){let r={kind:'watch',id:'',spell,name,spellName:'',alias:spell==='wish'?'SpWish':'',hits:0,objects:0,units:0};if(spell==='jure'){let j=map.get(JSON.stringify(['item','water_jure','']));if(j){r.hits=j.hits;r.objects=j.objects;r.units=j.units}}if(!map.has(key(r)))map.set(key(r),r)}return [...map.values()]}
function watchStat(stats,which){return stats.find(r=>r.kind==='watch'&&r.spell===which)||{hits:0,units:0,objects:0}}
function buildFilters(){let prev=Object.fromEntries([...$('filters').querySelectorAll('select')].map(e=>[e.dataset.key,e.value]));$('filters').replaceChildren();for(let [k,label] of Object.entries(labels)){let values=[...new Set(data.cohorts.map(c=>String(c[k]??'')))].sort((a,b)=>a.localeCompare(b,'ja',{numeric:true}));let wrap=el('label',label), sel=el('select');sel.dataset.key=k;sel.append(new Option('すべて','*'));for(let v of values)sel.append(new Option(v||'（空欄）','v:'+v));if([...sel.options].some(o=>o.value===prev[k]))sel.value=prev[k];sel.onchange=()=>render();wrap.append(sel);$('filters').append(wrap)}}
function wilson(h,n){if(!n)return '—';let p=h/n,z=1.96,den=1+z*z/n,mid=(p+z*z/(2*n))/den,delta=z*Math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den;return pct(Math.max(0,mid-delta),1)+' – '+pct(Math.min(1,mid+delta),1)}
function render(){
 if(!data)return;
 let criteria=[...$('filters').querySelectorAll('select')].filter(e=>e.value!=='*');
 filtered=data.cohorts.filter(c=>criteria.every(e=>'v:'+String(c[e.dataset.key]??'')===e.value));
 let n=sum(filtered,'floors');rows=groupStats(filtered);
 let [objects,units]=placementTotals(filtered),mode=placementMode();
 let unknown=data.version===2?sum(filtered,'units')-placementTotals(filtered,'floor')[1]-placementTotals(filtered,'installed')[1]:0;
 $('scope').textContent='総生成 '+fmt(n)+' 回 / 総アイテム '+fmt(units)+' 個 / '+fmt(objects)+' スタック / '+fmt(filtered.length)+' 条件'+(unknown>0?' | 設置状態不明 '+fmt(unknown)+' 個（すべてにのみ含む）':'');
 $('filterSummary').textContent=criteria.length?'詳細な分析条件（'+criteria.map(e=>labels[e.dataset.key]+': '+(e.value.slice(2)||'空欄')).join(' / ')+'）':'詳細な分析条件';
 page=0;renderWatchTable();renderTable();renderChart();renderComparison();renderHistory()
}
function currentRows(){
 let q=$('search').value.trim().toLowerCase(),kind=$('kind').value,sort=$('sort').value,favOnly=$('favoriteOnly').value==='yes';
 let aliases=new Map();
 for(let r of rows){let w=mirrorWatch(r);if(w)aliases.set(w,(aliases.get(w)||'')+' '+[r.name,r.spellName,r.alias,r.id,r.spell].join(' '))}
 let list=rows.filter(r=>(kind==='all'||r.kind===kind)&&(!favOnly||favorites.has(key(r)))&&[rowName(r),r.name,r.spellName,r.alias,r.id,r.spell,r.kind==='shrine'?kindNames.shrine:'',isWatch(r)?watchIds[r.spell]+' '+(aliases.get(r.spell)||''):''].join(' ').toLowerCase().includes(q));
 // Prefer a named watch row to an identical raw row in the all-items list.
 // Explicit item/spell filters and favorites-only preserve the raw rows.
 if(kind==='all'&&!favOnly){
  let visible=new Map(list.filter(isWatch).map(r=>[r.spell,r]));
  list=list.filter(r=>{let w=visible.get(mirrorWatch(r));return !w||favorites.has(key(r))||r.units!==w.units||r.objects!==w.objects||r.hits!==w.hits})
 }
 return list.sort((a,b)=>(sort==='name'?rowName(a).localeCompare(rowName(b),'ja'):sort==='rare'?a.hits-b.hits:sort==='units'?b.units-a.units||b.hits-a.hits:sort==='unitsRare'?(a.units===0)-(b.units===0)||a.units-b.units||a.hits-b.hits:b.hits-a.hits))
}
function syncReferenceColumns(){
 for(let id of ['watchScroll','listScroll'])$(id).classList.toggle('show-reference',$('showReference').checked);
}
function comparisonButton(r){
 let c=el('button','比較','secondary small');c.type='button';c.title='この種類を条件別比較に設定';c.onclick=()=>compareRow(r);return c
}
function appendMetricCells(tr,r,n){
 let m=metrics(r.hits,r.units,n);
 [fmt(r.units),fmt(n),fmtMetric(m.perUnit),fmtMetric(m.perTrial),fmt(r.objects),fmt(r.hits),pct(r.hits,n)].forEach((v,i)=>tr.append(el('td',v,i>=4?'reference-col':undefined)))
}
function renderWatchTable(){
 let n=sum(filtered,'floors'),host=$('watchResults');
 host.replaceChildren();
 for(let spell of watchOrder){
  let r=watchStat(rows,spell),tr=el('tr'),name=el('td');
  name.append(el('b',watchNames[spell]));
  tr.append(name);appendMetricCells(tr,r,n);host.append(tr)
 }
 syncReferenceColumns()
}
function renderTable(){
 let list=currentRows(),n=sum(filtered,'floors'),pages=Math.max(1,Math.ceil(list.length/50));
 page=Math.min(page,pages-1);
 syncReferenceColumns();
 $('effectNote').hidden=$('kind').value!=='effect';
 $('shrineNote').hidden=$('kind').value!=='shrine';
 $('shrineNote').textContent=data?.shrine_details===2?'UID・装飾タグを除いた表示名とref_valで集計。槌の祠は表示名の変換先素材を使用します。本体素材とは別です。祠全体はアイテム合計をご覧ください。':'祠の詳細は未集計、または旧集計です。PCで v2.8 の UpdateOnce.bat を実行して公開データを更新してください。';
 $('resultCount').textContent=fmt(list.length)+' 件（アイテム合計・魔法／効果／祠別・注目対象は重複する場合があります）';
 $('results').replaceChildren();
 for(let r of list.slice(page*50,page*50+50)){
  let tr=el('tr'),td=el('td'),b=el('button',favorites.has(key(r))?'★':'☆','star');
  b.setAttribute('aria-label',rowName(r)+'のお気に入り切替');
  b.onclick=()=>{let k=key(r);favorites.has(k)?favorites.delete(k):favorites.add(k);try{localStorage.setItem('elin-favorites',JSON.stringify([...favorites]))}catch{}renderTable()};
  td.append(b);tr.append(td);
  let name=el('td'),sub=isWatch(r)?['注目対象',watchIds[r.spell]]:[kindNames[r.kind]||r.kind,r.id,r.alias,r.kind==='shrine'?'':r.spell];
  name.append(el('b',rowName(r)),el('div',sub.filter(Boolean).join(' · '),'small'));
  name.append(comparisonButton(r));tr.append(name);appendMetricCells(tr,r,n);
  $('results').append(tr)
 }
 $('page').textContent=(page+1)+' / '+pages;$('prev').disabled=page===0;$('next').disabled=page>=pages-1
}
function svg(tag,attrs,text){let e=document.createElementNS('http://www.w3.org/2000/svg',tag);for(let [k,v] of Object.entries(attrs))e.setAttribute(k,v);if(text!==undefined)e.textContent=text;return e}
function chartPoints(){let ids=new Set(filtered.map(c=>c.id)),m=new Map(),mode=$('trend').value;
for(let [id,h,n] of data.hours){if(!ids.has(id))continue;m.set(h,(m.get(h)||0)+n)}
const floorCounts=new Map(m),q=mode.endsWith('_units'),k=mode.slice(0,-6);
if(q){let hourUnits=(placementData()??data).hour_units;if(!Array.isArray(hourUnits)||(k==='jure'&&!data.quantity_targets?.includes('jure')))return null;
let totals=new Map([...m.keys()].map(h=>[h,0]));const index={wish:2,rod:3,jure:4}[k];
for(let a of hourUnits){if(ids.has(a[0])&&totals.has(a[1]))totals.set(a[1],totals.get(a[1])+(a[index]||0))}
m=totals}
let total=0,generated=0;return [...m.entries()].sort().map(([h,v])=>[h,mode==='floors'?v:(total+=v),generated+=(floorCounts.get(h)||0)])
}
function renderChart(){let pts=chartPoints(),host=$('chart'),byTrials=$('trend').value.endsWith('_units');host.replaceChildren();$('chartNote').textContent=byTrials?'横軸は実際の累計生成回数。各時間帯の終了時点の累計値（厳密な出現時の試行番号ではありません）。':'時刻は閲覧端末のローカル時間。記録された時間帯のみ表示。';if(data.hour_cutoff)$('chartNote').textContent+=' 公開範囲: '+time(data.hour_cutoff)+' 以降（この範囲内の生成回数・個数の累計。上の集計表は全期間）。';if(pts===null){host.append(el('p','累計個数の時系列は未更新です。PCで UpdateOnce.bat を実行し公開データを更新してください。','small'));return}if(!pts.length){host.append(el('p','データなし','small'));return}let w=700,h=245,l=66,r=18,t=15,b=38,rawMax=pts.reduce((max,p)=>Math.max(max,p[1]),1),step=Math.max(1,Math.ceil(rawMax/4)),max=Math.ceil(rawMax/step)*step,times=pts.map(p=>byTrials?p[2]:Date.parse(p[0])),first=times[0],last=times.at(-1),x=i=>l+(w-l-r)*(last>first?(times[i]-first)/(last-first):.5),y=v=>t+(h-t-b)*(1-v/max);let s=svg('svg',{viewBox:`0 0 ${w} ${h}`,role:'img','aria-label':'生成推移グラフ'});for(let v=0;v<=max;v+=step){s.append(svg('line',{x1:l,x2:w-r,y1:y(v),y2:y(v),stroke:'currentColor',opacity:.13}),svg('text',{x:l-8,y:y(v)+4,'text-anchor':'end','font-size':11,fill:'currentColor'},fmt(Math.round(v))))}let path=pts.map((p,i)=>(i?'L':'M')+x(i)+','+y(p[1])).join(' ');s.append(svg('path',{d:path,fill:'none',stroke:'#2c9b79','stroke-width':2.5}));if(pts.length<150)pts.forEach((p,i)=>{let c=svg('circle',{cx:x(i),cy:y(p[1]),r:3,fill:'#2c9b79'});c.append(svg('title',{},(byTrials?fmt(p[2])+' 回生成 / ':time(p[0])+' : ')+fmt(p[1])+(byTrials?' 個':'')));s.append(c)});for(let i of [...new Set([0,Math.floor((pts.length-1)/2),pts.length-1])])s.append(svg('text',{x:x(i),y:h-10,'text-anchor':i===0?'start':i===pts.length-1?'end':'middle','font-size':11,fill:'currentColor'},byTrials?fmt(pts[i][2])+' 回':time(pts[i][0]).replace(/:\d\d$/,'')));host.append(s)}
const compareMetrics={
 rate:{label:'出現率（%）',unit:'%',note:'全有効生成フロアに対する、1個以上出現したフロアの割合。'},
 perTrial:{label:'1回あたり平均個数',unit:' 個',note:'実際の総出現個数÷総生成回数。複数個出現すれば1を超えることもあります。'},
 perUnit:{label:'1個あたり（回）',unit:' 回',note:'実際の総生成回数÷総出現個数。少ないほど高効率。出現0個の場合は算出不可。'},
 units:{label:'総出現個数',unit:' 個',note:'実測の出現個数。生成回数が異なる条件は1個あたりの平均生成回数も確認。'},
 hits:{label:'出現フロア数',unit:' 階',note:'1個以上出現したフロア数。同じ階の複数個は1階と数える。'}
};
function renderComparison(){
 let dim=$('compareDim').value,target=$('compareTarget').value,metric=$('compareMetric').value||'units',groups=new Map(),gidMap=new Map();
 for(let c of filtered){let k=String(c[dim]??''),a=groups.get(k)||{n:0,h:0,u:0};a.n+=c.floors;groups.set(k,a);gidMap.set(c.id,k)}
 for(let s of activeStats()){if(compareMatch(s,target)&&gidMap.has(s[0])){let a=groups.get(gidMap.get(s[0]));a.h+=s[7];a.u+=s[9]}}
 let list=[...groups].sort((a,b)=>a[0].localeCompare(b[0],'ja',{numeric:true})).map(([k,a])=>[k,a,metrics(a.h,a.u,a.n)[metric]]);
 let max=list.reduce((m,[,,v])=>v!==null&&Number.isFinite(v)?Math.max(m,v):m,0);
 let meta=compareMetrics[metric];$('compareNote').textContent=meta.note;$('comparison').replaceChildren();
 if(!list.length){$('comparison').append(el('p','該当するフロアなし','small'));return}
 for(let [k,a,v] of list){
  let row=el('div',undefined,'barrow'),track=el('div',undefined,'track'),bar=el('div',undefined,'fill');
  bar.style.width=(max&&v!==null?100*v/max:0)+'%';track.append(bar);
  let label=metric==='rate'?`${pct(a.h,a.n)} (${fmt(a.h)}/${fmt(a.n)})`:withUnit(v,meta.unit);
  let name=el('div');name.append(el('span',k||'（空欄）'),el('div',fmt(a.u)+' 個 / '+fmt(a.n)+' 回','small'));row.append(name,track,el('span',label,'compare-value'));row.setAttribute('title',`${fmt(a.n)} 生成階 / ${fmt(a.h)} 出現階 / ${fmt(a.u)} 個`);$('comparison').append(row)
 }
}
function renderHistory(){let ids=new Map(filtered.map(c=>[c.id,c]));$('history').replaceChildren();if(!data.history_enabled){$('history').append(el('p','公開履歴は無効です。','small'));return}for(let [id,utc,target,units] of activeHistory().filter(r=>ids.has(r[0])).slice(0,100)){let c=ids.get(id),row=el('div',undefined,'event'),a=el('div');a.append(el('b',(watchNames[target]||target)+' × '+fmt(units)),el('div',(c.label||c.zone_id)+' / 危険度 '+c.danger_lv,'small'));row.append(a,el('span',time(utc),'small'));$('history').append(row)}if(!$('history').children.length)$('history').append(el('p','該当する履歴なし','small'))}
function csvDownload(header,records,name){let safe=v=>{let s=String(v??'');if(/^[=+@\-\t\r\n]/.test(s)&&typeof v!=='number')s="'"+s;return '"'+s.replaceAll('"','""')+'"'};let blob=new Blob(['\ufeff',[header,...records].map(r=>r.map(safe).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}),url=URL.createObjectURL(blob),a=el('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
async function load(){try{let r=await fetch('data.json?t='+Date.now(),{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);let next=await r.json();if(![1,2].includes(next.version))throw Error('未対応のデータ形式');if(next.version===2&&['floor','installed'].some(k=>!next.placement?.[k]||['totals','stats','hour_hits','history'].some(a=>!Array.isArray(next.placement[k][a]))))throw Error('設置状態別のデータが不正です');data=next;$('effectNote').textContent=data.effect_details?'効果別の名称はEA 23.365のElement参照表またはログの名称を使用。未知ID・未記録は区別します。':'効果別は未集計です。更新版でPCのUpdateOnce.batを実行してください。';$('placement').disabled=data.version===1;if(data.version===1&&$('placement').value!=='all'){$('placement').value='all';updatePlacementPreset()}$('placementNote').textContent=data.version===1?'旧形式のデータです。PCで UpdateOnce.bat を実行して公開データを更新してください。':'入手効率の分母は全生成フロア。床落ち＝IsInstalled が false。設置状態不明は「すべて」にのみ含まれます。';$('status').className='status';$('status').textContent=(data.demo?'デモデータ（架空） | ':'')+(data.updated?'最終集計: '+time(data.updated):'まだ集計データがありません')+` | 未完了試行 ${fmt(data.pending||0)}`;buildFilters();render()}catch(e){$('status').className='status err';$('status').textContent='読み込み失敗: '+e.message}}
$('refresh').onclick=load;$('placement').onchange=()=>{render();updatePlacementPreset()};$('reset').onclick=()=>{for(let s of $('filters').querySelectorAll('select'))s.value='*';$('placement').value='all';render();updatePlacementPreset()};for(let id of ['search','kind','sort','favoriteOnly'])$(id).addEventListener(id==='search'?'input':'change',()=>{page=0;renderTable()});$('showReference').onchange=syncReferenceColumns;$('prev').onclick=()=>{page--;renderTable()};$('next').onclick=()=>{page++;renderTable()};$('trend').onchange=renderChart;$('compareDim').onchange=$('compareTarget').onchange=$('compareMetric').onchange=renderComparison;$('export').onclick=()=>{let n=sum(filtered,'floors');csvDownload(['placement_scope','kind','item_id','spell_id','name','spell_name','alias','floors','hit_floors','floor_rate_percent','objects','units','units_per_floor','floors_per_unit','floors_per_hit'],currentRows().map(r=>{let m=metrics(r.hits,r.units,n);return [placementMode(),r.kind,r.id,r.spell,r.kind==='item'&&r.id==='statue_power'?rowName(r):r.name,r.spellName,r.alias,n,r.hits,m.rate,r.objects,r.units,m.perTrial,m.perUnit,m.perHit]}),'elin-summary-'+placementMode()+'.csv')};
function placementSql(){let mode=placementMode(),condition=mode==='floor'?"WHERE LOWER(TRIM(COALESCE(installed,''))) IN ('false','0')":mode==='installed'?"WHERE LOWER(TRIM(COALESCE(installed,''))) IN ('true','1')":"";return "WITH total AS (SELECT COUNT(*) AS floors FROM valid_floors), counts AS (SELECT item_id,MAX(item_name_jp) AS item_name_jp,COUNT(DISTINCT trial_id) AS hit_floors,COUNT(*) AS stacks,SUM(unit_count) AS units FROM valid_items "+condition+" GROUP BY item_id) SELECT counts.*,total.floors,100.0*hit_floors/NULLIF(floors,0) AS floor_rate_percent,1.0*units/NULLIF(floors,0) AS units_per_floor,1.0*floors/NULLIF(units,0) AS floors_per_unit,1.0*floors/NULLIF(hit_floors,0) AS floors_per_hit FROM counts CROSS JOIN total ORDER BY units DESC"}
function effectSql(){let mode=placementMode(),condition=mode==='floor'?"WHERE LOWER(TRIM(COALESCE(installed,''))) IN ('false','0')":mode==='installed'?"WHERE LOWER(TRIM(COALESCE(installed,''))) IN ('true','1')":"";return "WITH total AS (SELECT COUNT(*) AS floors FROM valid_floors), counts AS (SELECT item_id,MAX(item_name_jp) AS item_name_jp,effect_id,MAX(effect_name_jp) AS effect_name_jp,MAX(effect_alias) AS effect_alias,COUNT(DISTINCT trial_id) AS hit_floors,COUNT(*) AS stacks,SUM(unit_count) AS units FROM valid_effect_items "+condition+" GROUP BY item_id,effect_id) SELECT counts.*,total.floors,1.0*units/NULLIF(floors,0) AS units_per_floor,1.0*floors/NULLIF(units,0) AS floors_per_unit FROM counts CROSS JOIN total ORDER BY units DESC"}
function shrineSql(){let mode=placementMode(),condition=mode==='floor'?"WHERE LOWER(TRIM(COALESCE(installed,''))) IN ('false','0')":mode==='installed'?"WHERE LOWER(TRIM(COALESCE(installed,''))) IN ('true','1')":"";return "WITH total AS (SELECT COUNT(*) AS floors FROM valid_floors), counts AS (SELECT shrine_variant_id,MAX(shrine_name_jp) AS shrine_name,MAX(shrine_ref) AS shrine_ref,COUNT(DISTINCT trial_id) AS hit_floors,COUNT(*) AS stacks,SUM(unit_count) AS units FROM valid_shrine_items "+condition+" GROUP BY shrine_variant_id) SELECT counts.*,total.floors,1.0*units/NULLIF(floors,0) AS units_per_floor,1.0*floors/NULLIF(units,0) AS floors_per_unit FROM counts CROSS JOIN total ORDER BY units DESC"}
function updatePlacementPreset(){if(!$('local').hidden){if($('preset').value==='placement')$('sql').value=placementSql();if($('preset').value==='effects')$('sql').value=effectSql();if($('preset').value==='shrines')$('sql').value=shrineSql()}}
const presets={wish:"SELECT f.local_time,f.zone_name,f.floor_lv,f.danger_lv,i.* FROM valid_items i JOIN valid_floors f USING(trial_id) WHERE (i.spell_id=8390 AND (i.item_id='372' OR LOWER(TRIM(COALESCE(i.trait,''))) LIKE '%spellbook%')) OR i.item_id='rod_wish' ORDER BY f.utc DESC",quality:"SELECT rarity,quality_lv,COUNT(*) stacks,SUM(unit_count) units FROM valid_items GROUP BY rarity,quality_lv ORDER BY units DESC",materials:"SELECT material_name_jp,COUNT(*) stacks,SUM(unit_count) units FROM valid_items GROUP BY material_name_jp ORDER BY units DESC",coords:"SELECT x,z,COUNT(*) stacks FROM valid_spellbook_items WHERE spell_id=8390 GROUP BY x,z ORDER BY stacks DESC",floors:"SELECT * FROM valid_floors ORDER BY utc DESC"};
async function localInit(){if(!['localhost','127.0.0.1'].includes(location.hostname))return;try{let r=await fetch('/api/status');if(!r.ok||!(await r.json()).local)return;$('local').hidden=false;$('sql').value=presets.wish;$('preset').onchange=()=>{$('sql').value=$('preset').value==='placement'?placementSql():$('preset').value==='effects'?effectSql():$('preset').value==='shrines'?shrineSql():presets[$('preset').value]};$('runSql').onclick=async()=>{$('sqlStatus').textContent='実行中…';$('runSql').disabled=true;$('sqlResults').replaceChildren();$('heatmap').replaceChildren();sqlData=null;try{let r=await fetch('/api/sql',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sql:$('sql').value})});let d=await r.json();if(!r.ok)throw Error(d.error);sqlData=d;$('sqlStatus').textContent=fmt(d.rows.length)+' 行'+(d.truncated?'（行数またはサイズ上限。SQLで絞り込んでください）':'');let table=el('table'),head=el('tr');d.columns.forEach(c=>head.append(el('th',c)));let thead=el('thead');thead.append(head);table.append(thead);let body=el('tbody');for(let row of d.rows){let tr=el('tr');row.forEach(v=>tr.append(el('td',v??'')));body.append(tr)}table.append(body);$('sqlResults').append(table);if(d.columns.join(',')==='x,z,stacks')heat(d.rows)}catch(e){$('sqlStatus').textContent='エラー: '+e.message}finally{$('runSql').disabled=false}};$('sqlCsv').onclick=()=>{if(sqlData)csvDownload(sqlData.columns,sqlData.rows,'elin-detail.csv')}}catch{}}
function heat(rows){let valid=rows.filter(r=>Number.isInteger(r[0])&&Number.isInteger(r[1]));if(!valid.length)return;let xs=valid.map(r=>r[0]),zs=valid.map(r=>r[1]),xmin=Math.min(...xs),zmin=Math.min(...zs),w=Math.max(...xs)-xmin+1,h=Math.max(...zs)-zmin+1,max=Math.max(...valid.map(r=>r[2]));if(w*h>65536)return;let s=svg('svg',{viewBox:`0 0 ${w} ${h}`,role:'img','aria-label':'生成座標ヒートマップ'});for(let [x,z,n] of valid){let rect=svg('rect',{x:x-xmin,y:z-zmin,width:1,height:1,fill:'#2c9b79',opacity:.15+.85*n/max});rect.append(svg('title',{},`(${x}, ${z}): ${n}`));s.append(rect)}$('heatmap').append(s)}
load();localInit();setInterval(load,60000);
