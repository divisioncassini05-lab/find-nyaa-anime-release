"""Account for an accepted qB receipt, independently of search and downloading."""
from datetime import datetime, timezone
import re

from anime_release.storage import file_lock
from dsh_panel_policy import sync_mode
from watch_v3.bangumi_client import load_config, configured_client, BangumiError


def account(state, plan, entry=None, *, make_client=configured_client):
    from dsh_panel_run import read, update_result, result_path
    if sync_mode(state) != 'delivery':
        return
    file = result_path(state, plan['id'])
    with file_lock(file.with_suffix('.account.lock')):
        saved = read(file, {})
        previous = saved.get('deliveryCloud') or {}
        config = load_config(state)
        if not config:
            return
        if entry:
            if previous.get('hash') == entry['infoHash'] and not previous.get('pending'):
                return
            sid = plan.get('bangumiSubjectId') or saved.get('bangumiSubjectId')
            if not sid:
                return
            n = entry.get('episode')
            if n and previous.get('through', 0) > n and previous.get('account') == config['account_id']:
                return
            event = dict(hash=entry['infoHash'], subject=sid, account=config['account_id'], through=n or 0,
                         complete=entry['scope'] != 'regular' or bool(n and n == entry.get('finalEpisode')),
                         at=datetime.now(timezone.utc).isoformat())
        else:
            event = dict(previous)
            if not event.get('pending') or event['account'] != config['account_id'] or plan.get('collectionRequestedAt','') > event['at']:
                return
        sid, through = event['subject'], event['through']
        event['pending'] = False
        verified_complete = False
        try:
            client = make_client(config)
            subject = client.subject(sid)
            if subject.get('type') != 2 or subject.get('id') != sid:
                return
            def collection():
                return client.collection(config['username'], sid).get('type')
            try:
                current = collection()
            except BangumiError as exc:
                if str(exc) != 'bangumi_http_404':
                    raise
                current = None
            target = 2 if event['complete'] or current == 2 else 3
            if current != target:
                client.set_collection(sid, target)
                if collection() != target:
                    raise BangumiError('bangumi_write_not_confirmed')
            verified_complete = target == 2
            count = through or subject.get('eps')
            if isinstance(count, int) and 0 < count <= 1000:
                rows = [r for r in client.episodes(sid) if r.get('episode',{}).get('subject_id') == sid]
                regular = [r for r in rows if r['episode'].get('type') == 0
                           and isinstance(r['episode'].get('sort'), (int, float))
                           and float(r['episode']['sort']).is_integer()]
                regular.sort(key=lambda r: r['episode']['sort'])
                scope = regular[:count]
                if len(scope) == count:
                    ids = [r['episode']['id'] for r in scope]
                    numbers = [r['episode']['sort'] for r in regular]
                    full_list = len(regular) == subject.get('eps')
                    if (len(set(numbers)) == len(numbers) and len(set(ids)) == count
                            and (full_list or (through and numbers[:count] == list(range(int(numbers[0]),int(numbers[0])+count))))):
                        missing = [r['episode']['id'] for r in scope if r.get('type') != 2]
                        if missing:
                            client.set_watched(sid, missing)
                        if through:
                            event['epId'] = ids[-1]
        except (BangumiError, OSError) as exc:
            event['pending'] = not verified_complete and bool(re.fullmatch(
                r'bangumi_(network_unavailable|http_(401|403|429|5\d\d)|token_(required|file_unavailable))', str(exc)))
        update_result(state, plan, {'deliveryCloud':event, 'deliverySeen':max(saved.get('deliverySeen') or 0,through)})
