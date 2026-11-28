"""Account for an accepted qB receipt, independently of search and downloading."""
from datetime import datetime, timezone
import re

from anime_release.storage import file_lock
from dsh_panel_policy import sync_mode
from watch_v3.bangumi_client import load_config, configured_client, BangumiError
from watch_v3.bangumi import episode_snapshot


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
                mapping, watched = episode_snapshot(rows)
                if all(str(n) in mapping for n in range(1,count+1)):
                    missing = [mapping[str(n)] for n in range(1,count+1) if n not in watched]
                    if missing:
                        client.set_watched(sid, missing)
                    if through:
                        event['epId'] = mapping[str(through)]
        except (BangumiError, OSError) as exc:
            event['pending'] = not verified_complete and bool(re.fullmatch(
                r'bangumi_(network_unavailable|http_(401|403|429|5\d\d)|token_(required|file_unavailable))', str(exc)))
        update_result(state, plan, {'deliveryCloud':event, 'deliverySeen':max(saved.get('deliverySeen') or 0,through)})
