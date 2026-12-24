/* Node.js smoke test for core dashboard logic without a browser or npm packages. */
const fs = require('fs'), vm = require('vm'), assert = require('assert'), path=require('path');
const nodes=new Map();
function node(id=''){
 if(id&&nodes.has(id))return nodes.get(id);
 const e={id,value:'',hidden:false,checked:false,children:[],options:[],dataset:{},style:{},classList:{toggle(){}},
 append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items},addEventListener(){},setAttribute(){},querySelectorAll(){return []},scrollIntoView(){},remove(){},textContent:''};
 if(id)nodes.set(id,e);return e
}
const context=vm.createContext({document:{getElementById:node,createElement:()=>node(),createElementNS:()=>node()},
 location:{hostname:'test.invalid'},localStorage:{getItem:()=>null,setItem(){}},fetch:()=>new Promise(()=>{}),setInterval:()=>{},console,assert});
const code=fs.readFileSync(path.join(__dirname,'docs/app.js'),'utf8');
vm.runInContext(code,context);
vm.runInContext(`
data={version:2,cohorts:[{id:'g',floors:2,objects:3,units:7}],stats:[
 ['g','watch','','wish','願いの魔法書','','SpWish',1,1,2],
 ['g','item','water_jure','','ジュア水','','',1,1,3],
 ['g','shrine','statue_power','2:★祠《休息》','★祠《休息》','','ref_val=2',1,1,2]],
 hours:[['g','2026-12-24T00:00Z',2,1,0]],quantity_targets:['wish','rod','jure'],
 hour_units:[['g','2026-12-24T00:00Z',2,0,3]],hour_cutoff:'2026-12-01T00:00Z',
 shrine_details:2,placement:{floor:{stats:[['g','watch','','wish','願いの魔法書','','SpWish',1,1,2]],totals:[['g',1,2]],hour_units:[['g','2026-12-24T00:00Z',2,0,0]],history:[]},installed:{stats:[],totals:[],hour_units:[],history:[]}}};
filtered=data.cohorts;$('placement').value='all';$('kind').value='shrine';$('sort').value='units';
rows=groupStats(filtered);
assert.equal(currentRows().length,1);
assert.equal(currentRows()[0].name,'★祠《休息》');
assert.equal(watchStat(rows,'jure').units,3);
$('trend').value='wish_units'; assert.equal(chartPoints()[0][1],2);
$('trend').value='jure_units'; assert.equal(chartPoints()[0][1],3);
renderChart();assert.ok($('chartNote').textContent.includes('公開範囲'));
$('placement').value='floor';rows=groupStats(filtered);
assert.equal(watchStat(rows,'wish').units,2);
assert.equal(watchStat(rows,'jure').units,0);
assert.equal(placementTotals(filtered,'floor')[1],2);
assert.equal(chartPoints()[0][1],0);
`,context);
console.log('Dashboard JavaScript smoke test: PASS');
