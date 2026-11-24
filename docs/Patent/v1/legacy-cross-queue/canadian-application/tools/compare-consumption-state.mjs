/** Local comparative evidence. Uses the actual compiler, reader and coverage predicate.
 * Baselines/codecs/cache counters are explicit models, not deployed services.
 * Run: node --experimental-strip-types docs/patent/v1/canadian-application/tools/compare-consumption-state.mjs
 */
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync, writeFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {compileFeed, newLedger} from '../../../../../packages/shared/feed/compiler.ts';
import {FeedReader} from '../../../../../packages/shared/feed/reader.ts';
import {boundedCursors, catalogChunk, covered, emptyHistory, historyKey, mergeCursors} from '../../../../../packages/shared/feed/types.ts';

const namespace='11111111-1111-4111-8111-111111111111';
const epoch='22222222-2222-4222-8222-222222222222';
const publication=1791547200, N=10000;
const hash=text=>createHash('sha256').update(text).digest('hex');
const bytes=value=>Buffer.byteLength(JSON.stringify(value));
const make=(i,tags)=>({id:`item-${String(i).padStart(5,'0')}`,author_id:'fixture',author_name:'Fixture',
  url:`https://www.youtube.com/watch?v=${String(i).padStart(11,'0')}`,provider:'YouTube',
  video_id:String(i).padStart(11,'0'),title:`Item ${i}`,explanation:'Synthetic evidence',tags,
  status:'active',created_at:publication-N+i,updated_at:publication-N+i,score:0,comment_count:0});
const posts=Array.from({length:N},(_,i)=>make(i,[...new Set(['common',`topic-${i%8}`,
  `topic-${(i*7+Math.floor(i/8))%8}`,...(i%4===0?['primary']:[])])]));
const feed=await compileFeed(newLedger(namespace),posts,publication,'comparative-v1',hash);
const entries=new Map();
for(const file of Object.values(feed.manifest.catalog)) {
  for(const entry of Object.values(JSON.parse(feed.objects.get(file))))entries.set(entry.key,entry);
}
const descriptors=Object.values(feed.manifest.partitions).flatMap(p=>JSON.parse(feed.objects.get(p.index)).queues);
const normal=descriptors.filter(q=>q.layer==='normal');

class IdSet {
  values=new Set(); mutations=0;
  has(entry){return this.values.has(entry.key);}
  mark(entry){if(!this.values.has(entry.key)){this.values.add(entry.key);this.mutations++;}}
  json(){return {namespace,epoch,revision:0,ids:[...this.values].sort((a,b)=>a-b)};}
}
class Bitmap {
  data=Buffer.alloc(Math.ceil(N/8)); mutations=0;
  has(entry){return Boolean(this.data[entry.key>>3]&(1<<(entry.key&7)));}
  mark(entry){if(!this.has(entry)){this.data[entry.key>>3]|=1<<(entry.key&7);this.mutations++;}}
  json(){return {namespace,epoch,revision:0,size:N,bits:this.data.toString('base64')};}
}
class EagerRanges {
  values=new Map(); mutations=0; targetMutations=0;
  hasPosition(q,p){
    const ranges=this.values.get(q)||[];let lo=0,hi=ranges.length;
    while(lo<hi){const mid=(lo+hi)>>1;if(ranges[mid][1]<p)lo=mid+1;else hi=mid;}
    return lo<ranges.length&&ranges[lo][0]<=p;
  }
  has(entry){return entry.locations.some(([q,p])=>this.hasPosition(q,p));}
  add(q,p){
    if(this.hasPosition(q,p))return false;
    const ranges=this.values.get(q)||[];let lo=0,hi=ranges.length;
    while(lo<hi){const mid=(lo+hi)>>1;if(ranges[mid][0]<p)lo=mid+1;else hi=mid;}
    const left=lo>0&&ranges[lo-1][1]===p-1,right=lo<ranges.length&&ranges[lo][0]===p+1;
    if(left&&right){ranges[lo-1][1]=ranges[lo][1];ranges.splice(lo,1);}
    else if(left)ranges[lo-1][1]=p;
    else if(right)ranges[lo][0]=p;
    else ranges.splice(lo,0,[p,p]);
    this.values.set(q,ranges);this.mutations++;return true;
  }
  mark(entry,origin){for(const [q,p]of entry.locations)if(this.add(q,p)&&q!==origin.queue)this.targetMutations++;}
  json(){return {epoch,revision:0,ranges:Object.fromEntries([...this.values].map(([q,v])=>[historyKey(namespace,q),v]))};}
}

// Four benchmark-only binary codecs with the same 40-byte metadata header.
// The kind of record is supplied out-of-band to the decoder. Not website storage.
function header(count){const b=Buffer.alloc(40);Buffer.from(namespace.replaceAll('-',''),'hex').copy(b,0);
  Buffer.from(epoch.replaceAll('-',''),'hex').copy(b,16);b.writeUInt32LE(0,32);b.writeUInt32LE(count,36);return b;}
function encode(kind,model,history){
  let records=[];
  if(kind==='cursors')records=Object.entries(history.cursors).map(([q,p])=>[Number(q.slice(namespace.length+1)),p]).sort((a,b)=>a[0]-b[0]);
  if(kind==='ids'||kind==='ids64')records=[...model.values].sort((a,b)=>a-b);
  if(kind==='ranges')records=[...model.values].sort((a,b)=>Number(a[0])-Number(b[0]));
  const length=kind==='bitmap'?model.data.length:kind==='ids'?4*records.length:kind==='ids64'?8*records.length:
    kind==='cursors'?8*records.length:records.reduce((n,[,r])=>n+8+8*r.length,0);
  const out=Buffer.alloc(40+length);header(kind==='bitmap'?N:records.length).copy(out);let at=40;
  if(kind==='bitmap')model.data.copy(out,at);
  if(kind==='ids')for(const key of records){out.writeUInt32LE(key,at);at+=4;}
  if(kind==='ids64')for(const key of records){out.writeBigUInt64LE(BigInt(key),at);at+=8;}
  if(kind==='cursors')for(const [q,p]of records){out.writeUInt32LE(q,at);out.writeUInt32LE(p,at+4);at+=8;}
  if(kind==='ranges')for(const [q,ranges]of records){out.writeUInt32LE(Number(q),at);out.writeUInt32LE(ranges.length,at+4);at+=8;
    for(const [a,b]of ranges){out.writeUInt32LE(a,at);out.writeUInt32LE(b,at+4);at+=8;}}
  return out;
}
function decode(kind,data){
  const count=data.readUInt32LE(36);let at=40;
  if(kind==='bitmap'){const m=new Bitmap();m.data=Buffer.from(data.subarray(40));return m;}
  if(kind==='ids'){const m=new IdSet();for(let i=0;i<count;i++,at+=4)m.values.add(data.readUInt32LE(at));return m;}
  if(kind==='ids64'){const m=new IdSet();for(let i=0;i<count;i++,at+=8)m.values.add(Number(data.readBigUInt64LE(at)));return m;}
  if(kind==='cursors'){const cursors={};for(let i=0;i<count;i++,at+=8)cursors[historyKey(namespace,String(data.readUInt32LE(at)))]=data.readUInt32LE(at+4);return {cursors};}
  const m=new EagerRanges();for(let i=0;i<count;i++){const q=String(data.readUInt32LE(at)),n=data.readUInt32LE(at+4);at+=8;const r=[];
    for(let j=0;j<n;j++,at+=8)r.push([data.readUInt32LE(at),data.readUInt32LE(at+4)]);m.values.set(q,r);}return m;
}
function lookupMedian(predicate){
  const times=[];let hits=0;
  for(let pass=0;pass<6;pass++){const start=performance.now();let count=0;for(const entry of entries.values())if(predicate(entry))count++;
    const duration=performance.now()-start;if(pass)times.push(duration);hits=count;}
  times.sort((a,b)=>a-b);return {median_ms:Number(times[2].toFixed(3)),queries:N,hits};
}

function repository(compiled){
  const cache=new Map(),counters={logical_artifact_cache_misses:0,uncompressed_artifact_bytes:0,entry_inspections:0};
  const read=file=>{if(!cache.has(file)){const text=compiled.objects.get(file);assert.ok(text);cache.set(file,JSON.parse(text));
    counters.logical_artifact_cache_misses++;counters.uncompressed_artifact_bytes+=Buffer.byteLength(text);
    if(cache.size>100)cache.delete(cache.keys().next().value);}return cache.get(file);};
  return {counters,repo:{disabled:new Set(),bundle:async file=>read(file),entry:async key=>{
    counters.entry_inspections++;return read(compiled.manifest.catalog[catalogChunk(compiled.manifest,key)])[key];}}};
}
async function scenario(name,trace){
  const history={...emptyHistory(),epoch},seen=new Set(),ids=new IdSet(),bitmap=new Bitmap(),ranges=new EagerRanges();
  const {repo,counters}=repository(feed);let cursorMutations=0,sourceMutations=0,sourceTargetMutations=0,readerCalls=0;
  const open=(tags,queues=normal)=>new FeedReader(feed.manifest,queues,history,repo,
    {source:'YouTube',tags,sort:'new'},()=>cursorMutations++,`${name}-${readerCalls++}`);
  const accept=async(reader,item)=>{
    assert.equal(seen.has(item.entry.key),false,'a canonical repeat was emitted');
    for(const baseline of [ids,bitmap,ranges])assert.equal(baseline.has(item.entry),false);
    const before={...history.cursors},oldMutations=cursorMutations;
    assert.equal(await reader.acknowledge(item.origin),true);
    sourceMutations+=cursorMutations-oldMutations;
    for(const q of new Set([...Object.keys(before),...Object.keys(history.cursors)]))if(before[q]!==history.cursors[q])
      assert.equal(q,historyKey(namespace,item.origin.queue),'origin event mutated another queue');
    sourceTargetMutations+=Object.keys(history.cursors).filter(q=>q!==historyKey(namespace,item.origin.queue)&&before[q]!==history.cursors[q]).length;
    seen.add(item.entry.key);ids.mark(item.entry);bitmap.mark(item.entry);ranges.mark(item.entry,item.origin);
  };
  if(trace==='many-short-visits'){
    for(const q of normal){const reader=open([q.tag],[q]),page=await reader.page(1);if(page.items.length)await accept(reader,page.items[0]);}
  }else{
    const reader=open([trace==='fragmented-targets'?'primary':'common']);
    const target=trace==='fragmented-targets'?2500:2000;
    while(seen.size<target){const page=await reader.page(Math.min(12,target-seen.size));assert.ok(page.items.length||page.more);
      for(const item of page.items)await accept(reader,item);}
  }
  let falseSuppressions=0,repeats=0;
  for(const entry of entries.values()){
    const expected=seen.has(entry.key),actual=covered(entry,namespace,history.cursors);
    falseSuppressions+=actual&&!expected?1:0;repeats+=!actual&&expected?1:0;
    assert.equal(actual,expected);for(const m of [ids,bitmap,ranges])assert.equal(m.has(entry),expected);
  }
  const state={};
  for(const [kind,model]of [['cursors',null],['ranges',ranges],['ids',ids],['bitmap',bitmap]]){
    const binary=encode(kind,model,history),roundtrip=decode(kind,binary);
    for(const entry of entries.values())assert.equal(kind==='cursors'?covered(entry,namespace,roundtrip.cursors):roundtrip.has(entry),seen.has(entry.key));
    const json=kind==='cursors'?history:model.json();
    state[kind]={json_bytes:bytes(json),benchmark_binary_bytes:binary.length,
      logical_state_mutations:kind==='cursors'?cursorMutations:model.mutations,
      coverage_lookup:lookupMedian(entry=>kind==='cursors'?covered(entry,namespace,history.cursors):model.has(entry))};
  }
  const ids64=encode('ids64',ids,history),ids64Roundtrip=decode('ids64',ids64);
  for(const entry of entries.values())assert.equal(ids64Roundtrip.has(entry),seen.has(entry.key));
  state.ids.benchmark_binary_u64_bytes=ids64.length;
  const result={name,handled_items:seen.size,retained_cursors:Object.keys(history.cursors).length,
    stored_range_intervals:[...ranges.values.values()].reduce((n,r)=>n+r.length,0),
    origin_cursor_mutations:sourceMutations,origin_target_cursor_mutations:sourceTargetMutations,
    eager_target_occurrence_mutations:ranges.targetMutations,false_suppressions:falseSuppressions,
    handled_items_without_retained_proof:repeats,state,reader_fixture:counters};
  return {result,history,seen,ranges};
}

const sequential=await scenario('sequential-common-prefix','sequential');
const fragmented=await scenario('primary-queue-with-fragmented-target-occurrences','fragmented-targets');
const many=await scenario('many-queues-with-short-visits','many-short-visits');

const merged=mergeCursors(sequential.history.cursors,fragmented.history.cursors);
for(const entry of entries.values())assert.equal(covered(entry,namespace,merged),
  sequential.seen.has(entry.key)||fragmented.seen.has(entry.key));
const retirementInput=Object.fromEntries(Array.from({length:600},(_,i)=>[historyKey(namespace,String(i+1)),1]));
const retirementOutput=boundedCursors(retirementInput);let retiredProofs=0;
for(let i=0;i<600;i++){
  const entry={locations:[[String(i+1),1]]};assert.equal(covered(entry,namespace,retirementInput),true);
  if(!covered(entry,namespace,retirementOutput))retiredProofs++;
}
assert.ok(retiredProofs>0);
assert.equal(covered({locations:[['601',1]]},namespace,retirementOutput),false);
const mergeRetentionResult={merged_retained_cursors:Object.keys(merged).length,
  merged_handled_union:new Set([...sequential.seen,...fragmented.seen]).size,
  exact_union_checked:true,retention_model_initial_cursors:600,
  retention_model_retained_cursors:Object.keys(retirementOutput).length,
  retention_model_lost_proofs:retiredProofs,
  qualification:'Retirement uses a separate valid one-entry-per-queue model and the production pruning function; it demonstrates repeats, not new handling.'};

// Later High memberships: publication itself mutates no consumer state.
const newPost={...make(N,['common','primary']),score:5};
const later=await compileFeed(feed.ledger,[newPost,...posts.map(p=>({...p,score:p.tags.includes('primary')?5:0}))],publication+60,'comparative-v2',hash);
const beforePublication=JSON.stringify(fragmented.history),newQueueIds=new Set(later.ledger.queues.filter(q=>!feed.ledger.queues.some(old=>old.id===q.id)).map(q=>q.id));
assert.equal(JSON.stringify(fragmented.history),beforePublication);
let eagerBackfillMarks=0;for(const q of later.ledger.queues)if(newQueueIds.has(q.id))for(const key of q.ids)if(fragmented.seen.has(key))eagerBackfillMarks++;
const laterDescriptors=Object.values(later.manifest.partitions).flatMap(p=>JSON.parse(later.objects.get(p.index)).queues);
const gapQueue=later.ledger.queues.find(q=>q.layer==='high'&&q.tag==='all'&&q.ids[0]===N);assert.ok(gapQueue);
const qd=laterDescriptors.find(q=>q.id===gapQueue.id),newHistory=structuredClone(fragmented.history),newRepo=repository(later).repo;
const openNew=()=>new FeedReader(later.manifest,[qd],newHistory,newRepo,{source:'YouTube',tags:[],sort:'top'},()=>{},'later');
const newReader=openNew(),newPage=await newReader.page(12);
assert.deepEqual(newPage.items.map(i=>i.entry.key),[N]);
assert.equal(newHistory.cursors[historyKey(namespace,gapQueue.id)]||0,0,'old coverage cannot skip the new gap');
assert.equal(await newReader.acknowledge(newPage.items[0].origin),true);
assert.deepEqual((await openNew().page(12)).items,[]);
assert.equal(newHistory.cursors[historyKey(namespace,gapQueue.id)],gapQueue.ids.length);
const newQueueResult={new_queue_count:newQueueIds.size,consumer_records_changed_by_publication:0,
  optional_eager_occurrence_backfill_marks:eagerBackfillMarks,gap_queue_length:gapQueue.ids.length,
  absorbed_old_items_after_gap_handled:gapQueue.ids.length-1,
  qualification:'Eager backfill is one modeled policy; range, ID and bitmap designs need not perform it.'};

// The pasted U,V,X,W example: screening and refill must not commit a gap.
const tinyPosts=[make(0,['buffer']),make(1,['buffer']),make(2,['buffer','proof']),make(3,['buffer']),make(4,['buffer'])];
const tiny=await compileFeed(newLedger(namespace),tinyPosts,publication,'buffer',hash);
const tinyDescriptors=Object.values(tiny.manifest.partitions).flatMap(p=>JSON.parse(tiny.objects.get(p.index)).queues);
const b=tiny.ledger.queues.find(q=>q.layer==='normal'&&q.tag==='buffer'),a=tiny.ledger.queues.find(q=>q.layer==='normal'&&q.tag==='proof');
const bufferHistory={...emptyHistory(),epoch,cursors:{[historyKey(namespace,a.id)]:1}},bufferRepo=repository(tiny);
const bufferReader=new FeedReader(tiny.manifest,tinyDescriptors.filter(q=>q.layer==='normal'),bufferHistory,bufferRepo.repo,
  {source:'YouTube',tags:['buffer'],sort:'new'},()=>{},'buffer');
const first=await bufferReader.page(3);assert.deepEqual(first.items.map(i=>i.entry.key),[0,1,3]);
assert.equal(bufferHistory.cursors[historyKey(namespace,b.id)]||0,0);
const refill=await bufferReader.page(1);assert.deepEqual(refill.items.map(i=>i.entry.key),[4]);
assert.equal(bufferHistory.cursors[historyKey(namespace,b.id)]||0,0);
assert.equal(await bufferReader.acknowledge(first.items[2].origin),false);
for(const item of [...first.items,...refill.items])assert.equal(await bufferReader.acknowledge(item.origin),true);
assert.equal(bufferHistory.cursors[historyKey(namespace,b.id)],5);
const pendingHistory={...emptyHistory(),epoch};
const pending=new FeedReader(tiny.manifest,tinyDescriptors.filter(q=>q.layer==='normal'),pendingHistory,repository(tiny).repo,
  {source:'YouTube',tags:['buffer','proof'],sort:'new'},()=>{},'pending');
const pendingPage=await pending.page(20);assert.equal(pendingPage.items.length,5);
assert.equal(new Set(pendingPage.items.map(i=>i.entry.key)).size,5);assert.deepEqual(pendingHistory.cursors,{});
const bufferResult={screened_first_four_positions:[0,1,2,3],first_buffer:[0,1,3],refill_buffer:[4],
  durable_target_cursor_before_handling:0,durable_target_cursor_after_handling:5,
  pending_cross_queue_candidates:5,pending_duplicate_copies:0,fixture_cache:bufferRepo.counters};

const root=fileURLToPath(new URL('../qa/',import.meta.url));
const sourceFiles=['packages/shared/feed/compiler.ts','packages/shared/feed/reader.ts','packages/shared/feed/types.ts'];
const project=new URL('../../../../../',import.meta.url);
const record={schema:1,prepared:'2026-10-09',node:process.version,platform:process.platform,architecture:process.arch,
  source_sha256:Object.fromEntries(sourceFiles.map(path=>[path,hash(readFileSync(new URL(path,project)))])),
  fixture:{canonical_items:N,shared_queues:feed.ledger.queues.length,
    shared_memberships:[...entries.values()].reduce((n,e)=>n+e.locations.length,0),
    shared_artifact_bytes:[...feed.objects.values()].reduce((n,s)=>n+Buffer.byteLength(s),0),
    maximum_retained_cursors:1000,maximum_cursor_json_bytes:24000},
  qualifications:['Synthetic local workload; no production server, browser or HTTP timing.',
    'Binary codecs are benchmark-only prototypes with a common 40-byte header, not deployed encodings.',
    'Logical mutations are in-memory state changes, not disk transactions or network writes.',
    'Cache counters count parsed artifact misses and uncompressed source bytes, not actual HTTP traffic; manifest/index are excluded.',
    'All baselines replay identical accepted events and use the same canonical identity and handling policy.',
    'Range baseline propagates to every cataloged queue, including Recent; actual newsreaders may limit subscriptions or batch updates.',
    'Coverage timing is six passes over all canonical entries, first discarded, median of five; it is not full feed latency.',
    'Retirement is not reached; exactness assertions require retained proof and compatible catalogs.'],
  scenarios:[sequential.result,fragmented.result,many.result],new_queue:newQueueResult,
  prefetch_refill:bufferResult,merge_retention:mergeRetentionResult};
writeFileSync(root+'comparative-evidence.json',JSON.stringify(record,null,2)+'\n');
console.log(JSON.stringify(record,null,2));
console.log('PASS three comparative traces, all-item exactness, four representation codec round trips, later queue gap safety, refill without gap commitment, pending canonical deduplication, exact MAX union, and lossy retention.');
