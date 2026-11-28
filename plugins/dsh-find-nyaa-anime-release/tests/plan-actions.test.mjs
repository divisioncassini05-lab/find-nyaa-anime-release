import test from 'node:test';
import assert from 'node:assert/strict';
import {card} from '../client/workbench.mjs';
import {marketPlans} from '../client/market-fixture.mjs';

test('a complete season release is not a completed download or a completed plan',()=>{
  const plan=marketPlans.find(p=>p.id==='offline-batch'), r={plan};
  assert.equal(card(r).label,'待选版');
  const alternate=plan.evidence.candidates[1];
  assert.equal(card(r,alternate.infoHash).item.size,'16 GiB');
  const started={...plan,selectedHash:alternate.infoHash,evidence:{...plan.evidence,download:{status:'downloading'}}};
  assert.equal(card({plan:started}).group,'active');
  assert.equal(card({plan:started},plan.evidence.candidates[0].infoHash).command,'download');
  assert.equal(card({plan:{...plan,laterHash:alternate.infoHash,selectedHash:alternate.infoHash}}).group,'active');
});
test('automatic delivery chooses the received variant, not the last audited find',()=>{
  const p=marketPlans.find(p=>p.id==='offline-batch');
  const candidates=p.evidence.candidates.map((x,i)=>({...x,download:{status:i?'downloading':'not_submitted'}}));
  const c=card({plan:{...p,evidence:{...p.evidence,candidates}}});
  assert.equal(c.item.infoHash,candidates[1].infoHash);
  assert.equal(c.group,'active');
});

test('finished reservations are ready tonight; collected copies can be filed without a cloud write',()=>{
  const plan=marketPlans.find(p=>p.id==='offline-movie');
  assert.equal(card({plan}).group,'tonight');
  assert.equal(card({plan:{...plan,taskKind:'instant'},bangumiStatus:2}).command,'archive');
});
test('watched, held or dropped local actions stay in archive regardless of cloud progress',()=>{
  for(const collectionType of [2,4,5])for(const collectionSync of ['partial','pending','synced']){
    const c=card({plan:{id:'plan',collectionAction:'collection',collectionType,collectionSync}});
    assert.deepEqual([c.group,c.command],['archive',null]);
  }
});
