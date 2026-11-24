/** Verify patent disclosure examples against the real compiler/reader.
 * The conjunction case is a proposed data-model illustration, not a shipped filter.
 */
import assert from 'node:assert/strict';
import {createHash, randomUUID} from 'node:crypto';
import {compileFeed, newLedger} from '../../../../../packages/shared/feed/compiler.ts';
import {FeedReader} from '../../../../../packages/shared/feed/reader.ts';
import {catalogChunk, covered, emptyHistory, historyKey} from '../../../../../packages/shared/feed/types.ts';
import {normalizeVideo} from '../../../../../packages/shared/domain.ts';

const now=Math.floor(Date.now()/1000);
const hash=text=>createHash('sha256').update(text).digest('hex');
const make=(id,tags,provider='YouTube',created=now-1000,score=0)=>({
  id,author_id:'fixture',author_name:'Fixture',url:`https://example.test/${id}`,
  provider,video_id:provider==='Website'?null:id,title:id,explanation:'Disclosure fixture',
  tags,status:'active',created_at:created,updated_at:created,score,comment_count:0,
});
const entry=(feed,key)=>JSON.parse(feed.objects.get(feed.manifest.catalog[catalogChunk(feed.manifest,key)]))[key];
function open(feed,history,selection,layer) {
  const partitions=Object.values(feed.manifest.partitions).filter(p=>
    selection.source==='all'||selection.source==='playable'&&p.playable||selection.source===p.provider);
  let queues=partitions.flatMap(p=>JSON.parse(feed.objects.get(p.index)).queues);
  if(layer)queues=queues.filter(q=>q.layer===layer);
  const repo={disabled:new Set(),bundle:async file=>JSON.parse(feed.objects.get(file)),entry:async key=>entry(feed,key)};
  return new FeedReader(feed.manifest,queues,history,repo,selection,()=>{},randomUUID());
}
async function consume(reader) {
  const items=[];
  for(let calls=0;calls<100;calls++) {
    const page=await reader.page(50);
    for(const item of page.items){assert.equal(await reader.acknowledge(item.origin),true);items.push(item);}
    if(!page.more)return items;
  }
  throw new Error('Fixture failed to exhaust');
}
const initial=[make('u',['robot-dog','walking']),make('v',['robot-dog','drone'],'YouTube',now-900),
  make('other-provider',['drone','flying'],'Vimeo'),make('external',['drone','walking'],'Website')];
const first=await compileFeed(newLedger(randomUUID()),initial,now,'first',hash);
const history=emptyHistory();
const selected={source:'YouTube',tags:['robot-dog','drone'],sort:'new'};
const selectedItems=await consume(open(first,history,selected));
assert.equal(normalizeVideo('https://youtu.be/abcdefghijk').canonical_key,
  normalizeVideo('https://www.youtube.com/watch?v=abcdefghijk&feature=share').canonical_key);
assert.deepEqual(new Set(selectedItems.map(i=>i.entry.post.id)),new Set(['u','v']));
assert.equal(selectedItems.length,2);
const emptyTopics=await consume(open(first,emptyHistory(),{...selected,tags:[]}));
assert.deepEqual(new Set(emptyTopics.map(i=>i.entry.post.id)),new Set(['u','v']));
console.log('PASS implemented source AND topic OR, canonical deduplication, and empty-topic All selection');

const normal=first.ledger.queues.find(q=>q.partition==='youtube-embedded'&&q.tag==='all'&&q.layer==='normal');
// Keep an isolated, valid Normal prefix to demonstrate the later High witness.
const progress=emptyHistory();progress.cursors[historyKey(first.manifest.namespace,normal.id)]=2;
const z=make('z',['robot-dog','drone'],'YouTube',now-2000,5);
const nextPosts=[z,...initial.map(p=>p.id==='u'?{...p,score:5}:p)];
const next=await compileFeed(first.ledger,nextPosts,now+60,'next',hash);
const nextNormal=next.ledger.queues.find(q=>q.id===normal.id);
assert.deepEqual(nextNormal.ids.slice(0,2),normal.ids);
assert.equal(nextNormal.ids[2],next.ledger.posts.z.key);
assert.equal(progress.cursors[historyKey(next.manifest.namespace,normal.id)],2);
assert.equal(covered(entry(next,next.ledger.posts.z.key),next.manifest.namespace,progress.cursors),false);
const recent=next.ledger.queues.find(q=>q.layer==='recent'&&q.tag==='all'&&q.partition==='youtube-embedded'&&q.created===now+60);
assert.deepEqual(recent.ids,[next.ledger.posts.z.key]);
console.log('PASS late older-timestamp admission appends without moving old positions; Recent uses publication batch time');

const high=next.ledger.queues.find(q=>q.layer==='high'&&q.tag==='all'&&q.partition==='youtube-embedded');
assert.deepEqual(high.ids,[next.ledger.posts.z.key,next.ledger.posts.u.key]);
const top=open(next,progress,{source:'YouTube',tags:[],sort:'top'});
const page=await top.page(20);
assert.deepEqual(page.items.map(i=>i.entry.post.id),['z']);
assert.equal(progress.cursors[historyKey(next.manifest.namespace,high.id)]||0,0,
  'a covered later occurrence cannot leap over the unhandled new item');
assert.equal(await top.acknowledge(page.items[0].origin),true);
assert.deepEqual((await open(next,progress,{source:'YouTube',tags:[],sort:'top'}).page(20)).items,[]);
assert.equal(progress.cursors[historyKey(next.manifest.namespace,high.id)],2);
const lower=await compileFeed(next.ledger,nextPosts.map(p=>({...p,score:0})),now+120,'lower',hash);
assert.deepEqual(lower.ledger.queues,next.ledger.queues);
const highOnly={[historyKey(next.manifest.namespace,high.id)]:2};
assert.equal(covered(entry(first,first.ledger.posts.u.key),first.manifest.namespace,highOnly),false);
assert.equal(covered(entry(next,next.ledger.posts.u.key),next.manifest.namespace,highOnly),true);
console.log('PASS later priority membership, gap protection, score-drop stability, and newer-catalog coverage');

const many=Array.from({length:1001},(_,i)=>make(`item-${String(i).padStart(4,'0')}`,['robot-dog','walking'],'YouTube',now-5000+i));
const segmented=await compileFeed(newLedger(randomUUID()),many,now,'segmented',hash);
const normalPage=await open(segmented,emptyHistory(),{source:'YouTube',tags:[],sort:'new'},'normal').page(3);
assert.deepEqual(normalPage.items.map(i=>i.entry.key),[1000,0,1]);
const recentPage=await open(segmented,emptyHistory(),{source:'YouTube',tags:[],sort:'recent'}).page(3);
assert.deepEqual(recentPage.items.map(i=>i.entry.key),[1000,999,998]);
console.log('PASS separate segment selection and internal order; For You is not a global descending sort');

// Model the proposed conjunction queue with the production coverage predicate.
const namespace=randomUUID();
const u={locations:[['1',1]]},v={locations:[['1',2],['2',1]]};
const conjunction={[historyKey(namespace,'2')]:1};
assert.equal(covered(u,namespace,conjunction),false);
assert.equal(covered(v,namespace,conjunction),true);
const unsafe={[historyKey(namespace,'1')]:2};
assert.equal(covered(u,namespace,unsafe),true,'unsafe broader cursor falsely represents u');
const safe={...conjunction,[historyKey(namespace,'1')]:1};
assert.equal(covered(v,namespace,safe),true);
safe[historyKey(namespace,'1')]=2; // after handling u and then absorbing v
assert.equal(covered(u,namespace,safe),true);
console.log('PASS proposed conjunction model: independent prefix preserves the previously hidden gap');
console.log('Five disclosure scenarios passed; no production code or persistent feed data changed.');
