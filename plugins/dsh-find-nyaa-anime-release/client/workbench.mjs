export const sections = { tonight:'需要你决定 / 今晚可看', active:'正在进行 / 等更新', archive:'已归档' };
export const localSeen = p => Math.max(p?.seenEpisode || 0, p?.syncedEpisode || 0, 0);
export function card(r, hash) {
  const p=r.plan || {}, e=p.evidence || {}, latest=e.latestPackage || e.latestFound || r.latestDelivery;
  const choices=p.mode==='missing_episodes' && e.resources?.length ? [...e.resources].reverse() : e.candidates?.length ? e.candidates : latest ? [latest] : [];
  const item=choices.find(x=>x.infoHash===(hash || p.selectedHash)) || choices.find(x=>['completed','downloading','download_submitted','download_pending'].includes(x.download?.status)) || choices[0];
  const d=item?.download || (!item || item.infoHash===(p.selectedHash || latest?.infoHash) ? e.download : null) || {}, batch=p.taskKind==='instant' || ['season_batch','movie'].includes(p.mode), seen=localSeen(p);
  const archived=p.archived || ([2,4,5].includes(p.collectionType) && (p.collectionAction || p.paused || p.collectionSyncedAt));
  let group='active', label='等更新', command=null, button=null;
  if (item) {
    if (d.status==='completed') {
      group=batch && !(p.taskKind==='reservation' || (!p.taskKind && p.schedule?.kind && p.schedule.kind!=='manual')) ? 'active':'tonight';
      label='已下载'; command=batch?(r.bangumiStatus===2 || e.startedCollectionType===2?'archive':'watched'):'seen';
      button=command==='archive'?'收起归档':batch?'标为看过':'已看 E'+String(item.episode).padStart(2,'0');
    } else if (['downloading','download_submitted'].includes(d.status)) label=d.status==='downloading'?'正在下载':'已提交下载';
    else if (!item.canDownload || d.status==='resource_review_required') {group='tonight';label='需核验版本';command='check';button='重新核验';}
    else {group='tonight';label=d.status==='download_pending'?'提交未成功':choices.length>1?'待选版':'待下载';command='download';button=d.status==='download_pending'?'重试提交':'提交下载';}
    if (!batch && item.episode && seen>=item.episode && command==='seen') { group='active';command=null;label='等更新'; }
    if (p.laterHash && p.laterHash===item.infoHash) group='active';
  } else if (['queued','running'].includes(p.checkStatus)) label='正在查找';
  else if (['needs_confirmation','release_unqualified','review_required','search_incomplete'].includes(e.lastSearch?.status)) {group='tonight';label='查看查找条件';command='edit';button='调整要求';}
  else if (!p.nextCheck && !p.paused) {label='尚未找到资源';command='check';button='现在查找';}
  if (!p.id && command) { command='edit';button='加入计划'; }
  if (archived) {group='archive';label=({2:'已看过',4:'已搁置',5:'已抛弃'})[p.collectionType] || '已收起'; command=null;}
  return {group,label,command,button,item,choices,d,batch,seen};
}
export function cloudLink(r,item) {
  const synced=r.plan?.syncedEpisodeLink;
  const id=item?.epId ?? (item?.episode && synced?.episode===item.episode ? synced.epId : null);
  return Number.isSafeInteger(id) && id>0 ? 'https://bgm.tv/ep/'+id : r.bangumiSubjectId ? 'https://bgm.tv/subject/'+r.bangumiSubjectId : null;
}
