export const defaultView = () => ({ query: '', status: 'all', type: 'all', management: 'all', unwatched: 'all', rated: 'all', annotated: 'all', year: 'all', quarter: 'all', sort: 'collectionDate', direction: 'desc' });
export const fold = (value) => String(value || '').normalize('NFKC').toLocaleLowerCase('zh-CN').replace(/[\s\p{P}\p{S}]+/gu, '');
export const typeName = (value) => ({ movie: '剧场版', '剧场版': '剧场版', '剧场': '剧场版', tv: 'TV', ova: 'OVA', ona: 'ONA', web: 'ONA', music: '音乐', mv: '音乐', short: '短篇', special: '其他', '其他': '其他' }[String(value || '').trim().toLowerCase()] || (value ? '其他' : '类型未知'));
export function workSubtitle(record) {
  const match = /^(\d{4})-(0[1-9]|1[0-2])(?:-\d{2})?$/u.exec(record.date || '');
  const quarter = match ? `${match[1]}年${(Math.ceil(Number(match[2]) / 3) - 1) * 3 + 1}月番` : '首播日期未知';
  return [record.season, quarter, typeName(record.type)].filter(Boolean).join(' · ');
}
const statuses = { 1: '想看', 2: '看过', 3: '在看', 4: '搁置', 5: '抛弃' };
export function filterRecords(records, tab, view) {
  const result = records.filter((record) => {
    if (tab === 'plans' ? !record.managed : !(record.inLibrary ?? Boolean(record.bangumiSubjectId))) return false;
    const titles = [record.title, record.originalTitle, ...(record.aliases || []), ...(record.tags || [])];
    if (!titles.some((title) => fold(title).includes(fold(view.query)))) return false;
    if (tab === 'bangumi' && view.status !== 'all' && statuses[record.bangumiStatus] !== view.status) return false;
    if (view.type !== 'all' && typeName(record.type) !== view.type) return false;
    if (view.management !== 'all' && record.managed !== (view.management === 'managed')) return false;
    const remaining = record.total > 0 && record.watchedCount != null && record.watchedCount < record.total;
    if (view.unwatched !== 'all' && remaining !== (view.unwatched === 'yes')) return false;
    if (view.rated !== 'all' && Boolean(record.rating > 0) !== (view.rated === 'yes')) return false;
    if (view.annotated !== 'all' && Boolean(record.comment || record.tags?.length) !== (view.annotated === 'yes')) return false;
    const year = String(record.date || '').slice(0, 4);
    const month = Number(String(record.date || '').slice(5, 7));
    if (view.year !== 'all' && year !== view.year) return false;
    if (view.quarter !== 'all' && (!month || Math.ceil(month / 3) !== Number(view.quarter))) return false;
    return true;
  });
  const value = (record) => view.sort === 'collectionDate' ? record.collectionDate || record.updatedAt : view.sort === 'updatedAt' ? record.updatedAt || record.collectionDate : record[view.sort];
  return result.sort((left, right) => {
    if (tab === 'plans' && view.sort === 'inbox') {
      return (Date.parse(right.latestDelivery?.checkedAt || right.plan?.updatedAt || '') || 0) - (Date.parse(left.latestDelivery?.checkedAt || left.plan?.updatedAt || '') || 0);
    }
    const a = value(left); const b = value(right);
    // Missing metadata stays last in either direction, rather than appearing newest.
    if (a == null || a === '') return b == null || b === '' ? 0 : 1;
    if (b == null || b === '') return -1;
    const compare = view.sort === 'title' ? String(a).localeCompare(String(b), 'zh-CN') : (typeof a === 'number' ? a : Date.parse(a) || 0) - (typeof b === 'number' ? b : Date.parse(b) || 0);
    return view.direction === 'asc' ? compare : -compare;
  });
}
