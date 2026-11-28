import test from 'node:test';
import assert from 'node:assert/strict';
import {card,cloudLink} from '../client/workbench.mjs';

const source={infoHash:'a'.repeat(40),episode:5,canDownload:true,epId:55};
function row(status,extra={}) {
  return {bangumiSubjectId:77,plan:{id:'demo',mode:'latest_regular',evidence:{latestFound:source,download:{status}},...extra}};
}
test('the inbox offers only the action for the current stage',()=>{
  for (const [status,group,command] of [
    ['not_submitted','tonight','download'],['download_pending','tonight','download'],
    ['resource_review_required','tonight','check'],['downloading','active',null],
    ['download_submitted','active',null],['completed','tonight','seen']
  ]) assert.deepEqual([card(row(status)).group,card(row(status)).command],[group,command]);
  assert.equal(card(row('completed',{seenEpisode:5})).group,'active');
  assert.equal(card(row('completed',{seenEpisode:5})).command,null);
});
test('remote links use episode identity rather than an episode number',()=>{
  assert.equal(cloudLink(row('completed'),source),'https://bgm.tv/ep/55');
  assert.equal(cloudLink(row('completed'),{episode:5}),'https://bgm.tv/subject/77');
});
test('unaudited legacy finds are never direct downloads',()=>{
  assert.equal(card(row(null,{evidence:{latestFound:{episode:5}}})).command,'check');
});
