"""Real shared flow through the DSH owner wrapper, with captured page transport."""
import io
import json
from pathlib import Path
import sys

import pytest

SKILL = Path(__file__).resolve().parents[1] / 'skills/find-nyaa-anime-release'
sys.path.insert(0, str(SKILL / 'scripts'))
sys.path.insert(0, str(SKILL / 'tests'))
import search_flow as flow
import dsh_panel_run as panel
from test_agent_reviewed_flow import Replay
from test_search_flow import decision
from test_panel_context import setup
from watch_v3.store import StateRepository


def test_panel_instructions_preserve_host_policy_and_scoped_episode_batch():
    doc = (SKILL / 'references/panel-search.md').read_text(encoding='utf-8')
    assert 'dsh_panel_run.py --plan-id ID search start --query' in doc
    assert '--episodes' in doc and 'missing_episodes' in doc and 'shared_text' in doc
    assert '--intent' not in doc and '--tier' not in doc and '--enqueue-qbittorrent' not in doc


def prepared(tmp_path, monkeypatch):
    state, plan = setup(tmp_path, title='飙马野郎', trackId='steel', requireZh=False)
    StateRepository(state).command('steel', 'create_track', identity={'title': '飙马野郎',
        'aliases': ['Steel Ball Run'], 'season': None, 'provider_bindings': {'bangumi': {'entry_id':12345}}})
    client = Replay()
    listing, details = flow.raw.listing, flow.raw.details
    monkeypatch.setattr(flow.raw, 'listing', lambda q, p=1, **kw: listing(q, p, client=client))
    monkeypatch.setattr(flow.raw, 'details', lambda cid, **kw: details(cid, client=client))
    monkeypatch.setattr(panel, 'ensure_watching', lambda *a, **kw: None)
    return state, plan, client


def call(state, capsys, *args):
    code = panel.main(['--state', str(state), '--plan-id', 'wanted', 'search', *args])
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize('automatic', [False, True])
def test_panel_rejects_standalone_schedule_context_and_receipts(tmp_path, monkeypatch, automatic):
    state, _, client = prepared(tmp_path, monkeypatch)
    prefix = ['--state', str(state), '--plan-id', 'wanted']
    if automatic:
        prefix.append('--scheduled')
    close = ['close', '--run', 'unused', '--status', 'latest_unresolved', '--reason', 'await episode evidence']
    for command in (['start', '--schedule-context', 'foreign.json'], [*close, '--schedule-applied'],
                    [*close, '--schedule-snapshot', 'foreign.json', '--saved-intent', 'intent.json']):
        with pytest.raises(ValueError, match='panel_schedule_managed_by_plan'):
            panel.main([*prefix, 'search', *command])
    assert client.calls == []


def test_no_query_start_never_writes_or_attempts_optional_sync(tmp_path, monkeypatch, capsys):
    state, plan, client = prepared(tmp_path, monkeypatch)
    def forbidden(*args, **kwargs):
        raise AssertionError('Read-only context attempted a write/sync')
    monkeypatch.setattr(panel, 'ensure_watching', forbidden)
    before = {str(path): path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}
    code, result = call(state, capsys, 'start')
    assert code == 0 and result['status'] == 'query_required' and result['read_only'] is True
    assert result['write_directory'] == str(state.resolve().parent)
    assert client.calls == []
    assert before == {str(path): path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}


def test_package_start_returns_only_bound_identity_evidence_without_mutation(tmp_path, monkeypatch, capsys):
    import search_identity
    state, plan = setup(tmp_path, mode='season_batch')
    calls = []
    def fetch(subject_id):
        calls.append(subject_id)
        return {'status': 'identity_evidence', 'subject': {'id': subject_id, 'eps': 11}}
    monkeypatch.setattr(search_identity, 'subject_evidence', fetch)
    monkeypatch.setattr(panel, 'ensure_watching', lambda *args: pytest.fail('unexpected cloud write'))
    before = {str(path): path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}
    code, result = call(state, capsys, 'start')
    assert code == 0 and result['status'] == 'package_scope_required'
    assert calls == [12345] and result['identity_evidence']['subject']['eps'] == 11
    assert before == {str(path): path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}


def test_panel_full_flow_records_validated_find_and_preserves_manual_progress(tmp_path, monkeypatch, capsys):
    state, plan, client = prepared(tmp_path, monkeypatch)
    before = state.read_bytes()
    _, listing = call(state, capsys, 'start', '--query', 'Steel Ball Run', '--pages', '1')
    run = listing['run']
    assert listing['intent'] == 'latest_regular'
    call(state, capsys, 'details', '--run', run, '--ids', '2165948')
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps(decision(client))))
    code, result = call(state, capsys, 'finish', '--run', run)
    assert code == 0 and result['eligibility'] == 'passed'
    assert not Path(run).exists() and state.read_bytes() == before
    saved = panel.read(panel.result_path(state, 'wanted'), {})
    assert saved['finds'][0]['episode'] == 2
    assert Path(saved['finds'][0]['reviewPath']).is_file()  # durable copy before scratch cleanup


@pytest.mark.parametrize('mode,enqueue', [('latest_regular', False), ('missing_episodes', True), ('season_batch', False)])
def test_panel_episode_batch_requires_missing_link_only_plan(tmp_path, monkeypatch, capsys, mode, enqueue):
    state, plan, client = prepared(tmp_path, monkeypatch)
    state, plan = setup(tmp_path, title='飙马野郎', trackId='steel', requireZh=False, mode=mode, enqueue=enqueue)
    monkeypatch.setattr(panel, 'ensure_watching', lambda *args: pytest.fail('unexpected write'))
    with pytest.raises(ValueError, match='episode_batch_is_check_only'):
        call(state, capsys, 'start', '--query', 'Steel Ball Run', '--episodes', '1', '2')
    assert not client.calls


def test_panel_gaps_share_evidence_but_never_reuse_a_recorded_episode(tmp_path, monkeypatch, capsys):
    state, plan, client = prepared(tmp_path, monkeypatch)
    _, plan = setup(tmp_path, title='飙马野郎', trackId='steel', requireZh=False, mode='missing_episodes')
    before = state.read_bytes()
    start = ('start', '--query', 'Steel Ball Run', '--pages', '1', '--episodes', '1', '2')
    _, listing = call(state, capsys, *start)
    assert listing['columns'][1] == 'title' and listing['check_only_episodes'] == [1, 2]
    run = listing['run']
    call(state, capsys, 'details', '--run', run, '--ids', '2165948')
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps([decision(client)])))
    code, result = call(state, capsys, 'finish', '--run', run)
    assert code == 0 and result['status'] == 'episodes_partial' and result['remaining_episodes'] == [1]
    saved = panel.read(panel.result_path(state, 'wanted'), {})
    assert [entry['episode'] for entry in saved['finds']] == [2]
    assert Path(saved['finds'][0]['reviewPath']).is_file()
    with pytest.raises(ValueError, match='episode_not_missing'):
        call(state, capsys, *start)
    assert state.read_bytes() == before and len([c for c in client.calls if c[0] == 'listing']) == 1
    code, result = call(state, capsys, 'close', '--run', run, '--status', 'latest_unresolved', '--reason', 'E01 unresolved')
    assert code == 0 and not Path(run).exists()


def test_changed_plan_cannot_finish_old_session(tmp_path, monkeypatch, capsys):
    state, plan, client = prepared(tmp_path, monkeypatch)
    _, listing = call(state, capsys, 'start', '--query', 'Steel Ball Run', '--pages', '1')
    plans = panel.read(state.with_suffix('.plans.json'), {})
    plans['plans'][0]['revision'] += 1
    state.with_suffix('.plans.json').write_text(json.dumps(plans))
    with pytest.raises(ValueError, match='search_binding_changed'):
        call(state, capsys, 'details', '--run', listing['run'], '--ids', '2165948')


def test_panel_policy_is_supplied_by_plan_and_cannot_be_weakened_in_session(tmp_path, monkeypatch, capsys):
    state, plan, client = prepared(tmp_path, monkeypatch)
    _, listing = call(state, capsys, 'start', '--query', 'Steel Ball Run', '--pages', '1', '--tier', 'premium')
    assert listing['quality_policy']['tier'] == 'browse'
    run = Path(listing['run'])
    session = flow.read(run / 'session.json'); session['policy']['allow_upward'] = True
    flow.save(run / 'session.json', session, state)
    with pytest.raises(ValueError, match='panel_search_scope_mismatch'):
        call(state, capsys, 'details', '--run', str(run), '--ids', '2165948')


def test_panel_does_not_accept_download_flag_when_plan_is_link_only(tmp_path, monkeypatch, capsys):
    state, plan, client = prepared(tmp_path, monkeypatch)
    _, listing = call(state, capsys, 'start', '--query', 'Steel Ball Run', '--pages', '1')
    with pytest.raises(ValueError, match='panel_download_not_authorized'):
        call(state, capsys, 'finish', '--run', listing['run'], '--enqueue-qbittorrent', '--legal-ok')


@pytest.mark.parametrize('mode', ['season_batch', 'movie'])
def test_package_starts_with_exact_plan_binding_and_no_synthetic_track(tmp_path, monkeypatch, capsys, mode):
    import search_identity
    monkeypatch.setattr(search_identity, 'subject_evidence', lambda subject_id: {'status': 'identity_evidence_unavailable'})
    state, plan = setup(tmp_path, mode=mode)
    code, result = call(state, capsys, 'start')
    assert code == 0 and result['status'] == 'package_scope_required'
    assert result['package_scope_binding']['bangumi_id'] == 12345
    assert StateRepository(state).find(track_id=plan['trackId']) is None


def test_inbox_records_recovered_hash_and_leaves_requested_download_pending(tmp_path, monkeypatch):
    import dsh_panel_download as inbox
    from test_watch_v3 import prepared as pending_operation, mock_client, manifest
    from watch_v3.clients import AcceptanceEvidence
    from watch_v3.evidence import QualityPolicy
    from dataclasses import asdict

    state, plan, _ = prepared(tmp_path, monkeypatch)
    repo = StateRepository(state)
    requested_hash, old_hash = 'b' * 40, 'a' * 40
    pending_operation(repo, tid='steel', episode=1, info_hash=old_hash)
    folder = panel.result_path(state, 'wanted').parent
    folder.mkdir(parents=True, exist_ok=True)
    panel.update_result(state, plan, {'finds': [{'scope': 'regular', 'infoHash': requested_hash,
        'reviewPath': str(manifest(folder, 'steel')), 'qualityPolicy': asdict(QualityPolicy())}]})
    client = mock_client()
    client.inspect.side_effect = lambda h: AcceptanceEvidence(h, h == old_hash)
    assert inbox.submit(state, 'wanted', requested_hash, client=client)['status'] == 'download_pending'
    downloads = panel.read(panel.result_path(state, 'wanted'), {})['downloads']
    assert downloads[old_hash]['status'] == 'download_submitted'
    assert downloads[requested_hash]['status'] == 'download_pending'
    assert repo.find(track_id='steel')['progress']['handled_episode'] == 1
    client.submit.assert_not_called()


def test_rechecked_release_passes_original_validator_and_qb_submission(tmp_path, monkeypatch, capsys):
    from test_quality_delivery_gate import fake_download
    import watch_v3.cli
    state, _, client = prepared(tmp_path, monkeypatch)
    plans = panel.read(state.with_suffix('.plans.json'), {})
    plans['plans'][0].update(tier='watch', subtitle='prefer', allowDowngrade=True, enqueue=True)
    state.with_suffix('.plans.json').write_text(json.dumps(plans))
    from watch_v3.clients import ClientContext
    qb = fake_download()
    qb.preflight.return_value = ClientContext("simulated", True)
    monkeypatch.setattr(watch_v3.cli, 'client', lambda args: qb)
    _, listing = call(state, capsys, 'start','--query','Steel Ball Run','--pages','1')
    run = listing['run']
    call(state,capsys,'details','--run',run,'--ids','2165948')
    monkeypatch.setattr(sys,'stdin',io.StringIO(json.dumps(decision(client))))
    _, rejected = call(state,capsys,'finish','--run',run)
    assert rejected['status']=='review_required' and not qb.submit.called
    _, retry = call(state,capsys,'close','--run',run,'--status','release_unqualified','--reason','All target versions reviewed')
    assert retry['quality_policy']['tier']=='browse' and not retry['quality_policy']['require_zh']
    monkeypatch.setattr(sys,'stdin',io.StringIO(json.dumps(decision(client))))
    _, found=call(state,capsys,'finish','--run',run)
    assert found.get('delivery')=={'status':'download_submitted'}, found
    qb.submit.assert_called_once()
    saved=panel.read(panel.result_path(state,'wanted'),{})['finds'][0]
    assert saved['downgraded'] and saved['subtitleFallback'] and saved['size']


@pytest.mark.parametrize('first_sort', [1, 25, 51])
def test_delivery_account_only_retries_cloud(tmp_path, first_sort):
    from unittest.mock import Mock
    import dsh_delivery_log as log
    from watch_v3.bangumi_client import BangumiError
    state,plan=setup(tmp_path)
    state.with_suffix('.bangumi.json').write_text(json.dumps(dict(account_id=10,version=1,username='fixture')))
    make=Mock()
    entry={'infoHash':'a'*40,'scope':'regular','episode':2}
    for mode in ('checkin','read'):
        state.with_suffix('.workbench.json').write_text(json.dumps({'syncMode':mode}))
        log.account(state,plan,entry,make_client=make)
    make.assert_not_called()
    state.with_suffix('.workbench.json').write_text(json.dumps({'syncMode':'delivery'}))
    api=make.return_value
    api.subject.side_effect=[BangumiError('bangumi_http_401'), {'type':2,'id':12345,'eps':2}]
    api.collection.return_value={'type':3,'rate':10,'comment':'untouched'}
    api.episodes.return_value=[dict(type=2 if n==1 else 0,episode=dict(type=0,id=100+n,sort=first_sort+n-1+(1 if first_sort==51 and n>1 else 0),subject_id=12345)) for n in [2,1]] + [dict(type=0,episode=dict(type=1,id=999,sort=1,subject_id=12345))]
    log.account(state,plan,entry,make_client=make)
    assert panel.read(panel.result_path(state,'wanted'),{})['deliveryCloud']['pending']
    log.account(state,plan,make_client=make)
    event=panel.read(panel.result_path(state,'wanted'),{})['deliveryCloud']
    assert not event['pending'] and event['epId']==102
    api.set_watched.assert_called_once_with(12345,[102])
    api.set_collection.assert_not_called()
