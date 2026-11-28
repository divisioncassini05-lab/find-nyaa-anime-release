"""Replay full pages through the mechanical flow, retaining semantic boundaries."""
import copy
import hashlib
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import search_flow as flow
from anime_release.models import WorkflowError
from watch_v3.store import StateRepository
from test_agent_reviewed_flow import Replay


def setup(tmp_path, **kwargs):
    state = tmp_path / 'state.json'
    repo = StateRepository(state)
    repo.command('steel', 'create_track', identity={'title': '飙马野郎',
        'aliases': ['Steel Ball Run'], 'season': None, 'provider_bindings': {}})
    client = Replay()
    result = flow.start(state, track_id='steel', query='Steel Ball Run',
                        intent='latest_regular', client=client, **kwargs)
    return state, client, result


def decision(client):
    return {'candidate_id': '2165948', 'episode': 2,
        'coverage': {'complete_for_target': True, 'reason': 'Full chronological page crosses current E02 into older E01.'},
        'selection': {'kind': 'regular', 'work_reason': 'Exact Steel Ball Run subtitle identifies the tracked standalone work.',
            'work_refs': ['title'], 'numbering': {'release_label': 'S06E02',
                'reason': 'Source season six E02 maps to local standalone work E02.', 'evidence_refs': ['title']},
            'subtitle_refs': []},
        'quality_comparison': {'result': 'unknown', 'reason': 'Only metadata, no evidence of comparative picture advantage.',
                               'limitations': 'Subtitle tracks and picture superiority unverified.', 'alternatives': []}}


def test_query_prompt_reuses_identity_without_writes_or_network(tmp_path):
    state, client, result = setup(tmp_path)
    before = {str(p): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    calls = len(client.calls)
    context = flow.start(state, track_id='steel', client=client)
    assert context['status'] == 'query_required'
    assert context['identity']['identity']['aliases'] == ['Steel Ball Run']
    assert len(client.calls) == calls
    assert before == {str(p): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}


def test_all_titles_rows_dates_survive_and_no_title_parser_selects(tmp_path):
    state, client, result = setup(tmp_path, pages=1)
    raw = flow.raw.read(Path(result['run']) / 'listing-1.json')
    table = result['listings'][0]
    assert table['rows'] == len(table['values']) == len(raw['rows']) == 27
    assert [v[1] for v in table['values']] == [r['title'] for r in raw['rows']]
    assert [v[0] for v in table['values']] == [r['nyaa_id'] for r in raw['rows']]
    assert all('T' in v[3] and ('+' in v[3] or '-' in v[3][-6:]) for v in table['values'])
    assert 'selected' not in result and 'decision' not in result


def test_package_aggregate_is_only_hint_all_ova_and_mixed_season_rows_remain(tmp_path):
    state, client, result = setup(tmp_path, pages=1)
    raw = flow.raw.read(Path(result['run']) / 'listing-1.json')
    raw['rows'][0].update(title='Example S01-S02 + OVA Complete', size_bytes=60 * 1024**3)
    raw['rows'][1].update(title='Example S01 OVA', size_bytes=200 * 1024**2)
    view = flow.table(raw, flow.policy_from_args(flow.argparse.Namespace()), {'kind': 'season', 'episodes': 12})
    assert len(view['values']) == len(raw['rows'])
    assert view['values'][0][1] == 'Example S01-S02 + OVA Complete'
    assert view['values'][0][-1] == 'above_estimate'
    assert view['values'][1][-1] == 'below_estimate'
    assert view['size_hint_basis']['episodes'] == 12


def test_full_detail_then_semantic_decision_audits_once_and_cleans_without_progress(tmp_path):
    state, client, result = setup(tmp_path, pages=1)
    before = state.read_bytes()
    run = Path(result['run'])
    detailed = flow.details(state, run, ['2165948', '2165948'], client=client)
    assert len(detailed['candidates']) == 1
    assert ''.join(text for ref, text in detailed['candidates'][0]['description']) == client.detail.description
    assert [f[0] for f in detailed['candidates'][0]['files']] == [f.name for f in client.detail.files]
    final = flow.finish(state, run, decision(client), client=client)
    assert final['eligibility'] == 'passed'
    assert final['selected']['nyaa_id'] == '2165948'
    assert final['selected']['subtitle_evidence'] == []
    assert final['qbittorrent']['status'] == 'not_attempted'
    assert final['search_facts'] == {'queries': [{'query': 'Steel Ball Run', 'pages': 1, 'rows': 27}],
                                   'listing_rows': 27, 'candidate_details': 1}
    assert '星期' not in final['answer'] and '每周' not in final['answer']
    assert '"Steel Ball Run"：1 页、27 条' in final['answer']
    assert final['selected']['url'] in final['answer']
    assert state.read_bytes() == before and not run.exists()
    assert sum(c[0] == 'detail' for c in client.calls) == 2  # collect + one fresh audit


@pytest.mark.parametrize('enqueue', [False, True], ids=['magnet_with_old_operation', 'delivery'])
def test_denied_cache_full_search_from_system_temp(tmp_path, monkeypatch, denied_evidence_cache, enqueue):
    from types import SimpleNamespace
    from test_watch_v3 import mock_client, prepared
    from watch_v3 import cli

    state = tmp_path / 'state.json'
    repo = StateRepository(state)
    repo.command('steel', 'create_track', identity={'title': '飙马野郎', 'aliases': ['Steel Ball Run']})
    download = mock_client()
    if enqueue:
        monkeypatch.setattr(cli, 'client', lambda _: download)
    else:
        prepared(repo, tid='steel', episode=1)
        monkeypatch.setattr(cli, 'client', lambda _: pytest.fail('Magnet lookup opened the download client'))
    before = state.read_bytes()
    source = Replay()
    result = flow.start(state, track_id='steel', intent='latest_regular', query='Steel Ball Run',
                        pages=1, client=source)
    run = Path(result['run'])
    assert result['status'] == 'listings_ready' and run.is_relative_to(denied_evidence_cache)
    assert flow.details(state, run, ['2165948'], client=source)['status'] == 'details_ready'
    final = flow.finish(state, run, decision(source), client=source, enqueue=enqueue,
                        delivery_args=SimpleNamespace(qbittorrent_save_path=None))
    if enqueue:
        assert final['receipt']['accepted'] and final['receipt']['info_hash'] == source.detail.release.info_hash
        assert final['progress']['handled_episode'] == 2
        download.submit.assert_called_once()
    else:
        assert source.detail.release.info_hash in final['selected']['magnet']
        assert state.read_bytes() == before
    assert not run.exists()


@pytest.mark.parametrize('enqueue', [False, True], ids=['scheduled_magnet', 'scheduled_download'])
def test_only_download_start_resumes_existing_hash(scheduled_track, monkeypatch, enqueue):
    from test_watch_v3 import prepared, mock_client
    from watch_v3.clients import AcceptanceEvidence
    from watch_v3 import cli

    state, context, _ = scheduled_track
    repo = StateRepository(state)
    pending = prepared(repo, tid='fixture-tv', episode=1)
    source, download = Replay(), mock_client()
    download.inspect.side_effect = lambda h: AcceptanceEvidence(h, h == pending.info_hash)
    monkeypatch.setattr(cli, 'client', lambda _: download if enqueue else pytest.fail('Read-only opened client'))
    args = flow.parser().parse_args(['start', *(['--enqueue-qbittorrent'] if enqueue else [])])
    before = state.read_bytes()
    result = flow.start(state, track_id='fixture-tv', intent='latest_regular', schedule_context=context,
                        delivery_args=args, query='Fixture TV', pages=1, client=source)
    if enqueue:
        assert result['status'] == 'recovered' and result['receipt']['info_hash'] == pending.info_hash
        assert not source.calls
    else:
        assert result['status'] == 'listings_ready' and state.read_bytes() == before
    download.submit.assert_not_called()


def test_cache_rejecting_first_listing_write_still_returns_search_results(tmp_path, monkeypatch):
    import os
    import tempfile

    temp = tmp_path / 'system-temp'
    temp.mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(temp))
    replace_file = os.replace

    def deny_listing(src, dst):
        if Path(dst).is_relative_to(tmp_path / '.cache') and Path(dst).name == 'listing-1.json':
            raise PermissionError('first listing write denied after creating the directory')
        return replace_file(src, dst)

    monkeypatch.setattr(os, 'replace', deny_listing)
    state, client, response = setup(tmp_path, pages=1)
    run = Path(response['run'])
    assert response['status'] == 'listings_ready' and run.is_relative_to(temp)
    assert flow.details(state, run, ['2165948'], client=client)['status'] == 'details_ready'
    assert flow.finish(state, run, decision(client), client=client)['eligibility'] == 'passed'
    assert not run.exists()


def test_batch_queries_preserves_each_page_and_reports_actual_empty_query(tmp_path, monkeypatch):
    state, client, initial = setup(tmp_path, pages=1)
    original = flow.raw.listing
    queries = []
    def listing(query, page=1, **kwargs):
        queries.append((query, page))
        result = original(query, page, client=client)
        if query == '鋼の未収録名':
            result.update(rows=[], row_count=0, later_pages=[])
        return result
    monkeypatch.setattr(flow.raw, 'listing', listing)
    added = flow.collect(state, initial['run'], query=['鋼の未収録名', 'Steel Ball Run alternate', '鋼の未収録名'], pages=1)
    assert queries == [('鋼の未収録名', 1), ('Steel Ball Run alternate', 1)]
    assert [page['rows'] for page in added['listings']] == [0, 27]
    assert added['listings'][1]['values'] == []
    assert added['listings'][1]['repeated_ids'] == [row[0] for row in initial['listings'][0]['values']]
    flow.details(state, initial['run'], ['2165948'], client=client)
    final = flow.finish(state, initial['run'], decision(client), client=client)
    assert final['search_facts']['listing_rows'] == 54
    assert final['search_facts']['queries'][1] == {'query': '鋼の未収録名', 'pages': 1, 'rows': 0}
    assert '"鋼の未収録名"：1 页、0 条' in final['answer']


def test_previously_handled_episode_still_reports_fresh_search_without_progress(tmp_path):
    state, client, initial = setup(tmp_path, pages=1)
    saved = json.loads(state.read_text(encoding='utf-8'))
    saved['shows'][0]['progress'].update(handled_episode=2, latest_release_episode=2, target_episode=3)
    state.write_text(json.dumps(saved), encoding='utf-8')
    before = state.read_bytes()
    flow.details(state, initial['run'], ['2165948'], client=client)
    final = flow.finish(state, initial['run'], decision(client), client=client)
    assert final['status'] == 'latest_already_handled' and final['eligibility'] == 'passed'
    assert final['selected']['nyaa_id'] == '2165948'
    assert sum(call[0] == 'detail' for call in client.calls) == 2
    assert '本次仍重新获取列表和候选详情并审核' in final['answer']
    assert final['qbittorrent']['status'] == 'not_attempted' and final['progress']['advanced'] is False
    assert state.read_bytes() == before


@pytest.mark.parametrize('ref', ['d9999', '2165999:title', '../detail.json'])
def test_reference_must_belong_to_selected_evidence(tmp_path, ref):
    state, client, initial = setup(tmp_path, pages=1)
    flow.details(state, initial['run'], ['2165948'], client=client)
    value = decision(client)
    value['selection']['work_refs'] = [ref]
    with pytest.raises(ValueError, match='evidence_ref_not_in_candidate'):
        flow.finish(state, initial['run'], value, client=client)


def test_paragraph_and_file_refs_expand_exactly_without_guessing(tmp_path):
    state, client, initial = setup(tmp_path, pages=1)
    flow.details(state, initial['run'], ['2165948'], client=client)
    report = flow.raw.read(Path(initial['run']) / 'detail-2165948.json', 'nyaa_detail')
    value = flow.expand_refs({'work_refs': ['title'], 'subtitle_refs': [],
        'episodes': [{'refs': ['f1', 'd1'], 'reason': 'Agent mapping'}]}, report)
    assert value['work_quotes'] == [report['release']['title']]
    assert value['episodes'][0]['quotes'] == [report['files'][0]['name'], report['description'][:3000]]
    assert value['episodes'][0]['reason'] == 'Agent mapping'
    assert value['subtitle_quotes'] == []


def test_batch_partial_failure_cannot_masquerade_as_complete(tmp_path, monkeypatch):
    state, client, initial = setup(tmp_path, pages=1)
    original = flow.raw.listing
    def listing(query, page=1, **kwargs):
        if query == 'failed alias':
            raise OSError('transport failed')
        return original(query, page, client=client)
    monkeypatch.setattr(flow.raw, 'listing', listing)
    response = flow.collect(state, initial['run'], query=['failed alias', 'other alias'], pages=1)
    assert response['status'] == 'search_incomplete'
    assert response['listings'][0]['query'] == 'other alias'
    flow.details(state, initial['run'], ['2165948'], client=client)
    with pytest.raises(ValueError, match='incomplete_search_evidence'):
        flow.finish(state, initial['run'], decision(client), client=client)


def test_long_listing_is_bounded_and_unread_titles_block_all_next_stages(tmp_path, monkeypatch):
    from search_presentation import OUTPUT_BYTES, encoded_size
    state, client, initial = setup(tmp_path, pages=1)
    original = flow.raw.listing
    def listing(query, page=1, **kwargs):
        result = original(query, page, client=client)
        sample = result['rows'][0]
        result['rows'] = [{**sample, 'nyaa_id': str(3000000+i),
            'title': f'作品 S01-S02 OVA 第{i}话 ' + ('完整标题' * 25)} for i in range(350)]
        result.update(row_count=350, later_pages=[])
        return result
    monkeypatch.setattr(flow.raw, 'listing', listing)
    result = flow.collect(state, initial['run'], query='long evidence', pages=1)
    assert result['unread_parts'] > 0
    for operation in (
        lambda: flow.collect(state, initial['run'], query='another'),
        lambda: flow.details(state, initial['run'], ['2165948'], client=client),
        lambda: flow.finish(state, initial['run'], decision(client), client=client),
        lambda: flow.close(state, initial['run'], 'latest_unresolved', 'Unknown'),
    ):
        with pytest.raises(ValueError, match='unread_search_output'):
            operation()
    titles = []
    while True:
        assert encoded_size(result) <= OUTPUT_BYTES + 512
        titles.extend(row[1] for page in result['listings'] for row in page['values'])
        if not result['unread_parts']:
            break
        result = flow.view(state, initial['run'])
    assert titles == [f'作品 S01-S02 OVA 第{i}话 ' + ('完整标题' * 25) for i in range(350)]
    assert flow.load_session(state, initial['run'])[1]['pending_views'] == []


def test_full_long_description_and_file_list_survive_bounded_views(tmp_path):
    from search_presentation import OUTPUT_BYTES, encoded_size
    state, client, initial = setup(tmp_path, pages=1)
    text = ('第一季、第二季和 OVA 需要逐项判断。\n\n' * 2500)
    files = tuple(replace(client.detail.files[0], name=f'完整文件名-{i}-OVA.mkv') for i in range(250))
    client.detail = replace(client.detail, description=text, files=files)
    result = flow.details(state, initial['run'], ['2165948'], client=client)
    assert result['unread_parts'] > 0
    descriptions, names = [], []
    while True:
        assert encoded_size(result) <= OUTPUT_BYTES + 512
        for candidate in result['candidates']:
            descriptions.extend(value for ref, value in candidate['description'])
            names.extend(row[0] for row in candidate['files'])
        if not result['unread_parts']:
            break
        result = flow.view(state, initial['run'])
    assert ''.join(descriptions) == text
    assert names == [file.name for file in files]


def test_only_identical_rows_collapse_never_changed_titles_or_metadata():
    from search_presentation import compact_duplicates
    row = ['123', '原始 S01 标题 + OVA', '12 GiB', '2026-11-14', 10, 0, 100, 'within_estimate']
    variants = [row.copy(), row.copy(), row.copy()]
    variants[1][1] = '原始 S01-S02 标题 + OVA'
    variants[2][4] = 11
    page = {'query': 'alternate', 'values': variants, 'rows': 3}
    compact_duplicates([page], [{'values': [row]}])
    assert page['repeated_ids'] == ['123']
    assert page['values'] == variants[1:]
    assert page['rows'] == 3 and page['query'] == 'alternate'


@pytest.mark.parametrize('mutate,code', [
    (lambda d: d['selection'].update(work_quotes=['invented title']), 'work_evidence_required'),
    (lambda d: d['coverage'].update(complete_for_target=False), 'coverage_review_required'),
    (lambda d: d['selection']['numbering'].update(release_label='S99E99'), 'release_numbering_evidence_required'),
    (lambda d: d['selection'].update(kind='special'), 'regular_episode_decision_required'),
    (lambda d: d.update(key_decisions=[{'candidate_id':'2165960', 'verdict':'match', 'episode':3, 'reason':'Newer episode observed'}]), 'newer_episode_observed'),
])
def test_semantic_decision_cannot_bypass_existing_validator(tmp_path, mutate, code):
    state, client, result = setup(tmp_path, pages=1)
    run = Path(result['run'])
    flow.details(state, run, ['2165948'], client=client)
    value = decision(client); mutate(value)
    with pytest.raises((WorkflowError, ValueError), match=code):
        flow.finish(state, run, value, client=client)
    assert run.is_dir()


@pytest.mark.parametrize('case', ['small', 'multivideo', 'changed', 'required_subtitles'])
def test_objective_checks_still_reject_invalid_or_changed_release(tmp_path, case):
    policy = flow.policy_from_args(flow.argparse.Namespace(require_zh=case == 'required_subtitles'))
    state, client, result = setup(tmp_path, pages=1, policy=policy)
    if case == 'small':
        client.detail = replace(client.detail, files=(replace(client.detail.files[0], size_bytes=400*1024**2),))
    if case == 'multivideo':
        client.detail = replace(client.detail, files=client.detail.files * 2)
    flow.details(state, result['run'], ['2165948'], client=client)
    if case == 'changed':
        client.detail = replace(client.detail, description=client.detail.description + ' changed')
    with pytest.raises((WorkflowError, ValueError)):
        flow.finish(state, result['run'], decision(client), client=client)


def test_changed_host_binding_and_cross_state_run_are_rejected(tmp_path):
    state, client, result = setup(tmp_path, binding={'plan': 'one', 'revision': 1})
    with pytest.raises(ValueError, match='search_binding_changed'):
        flow.details(state, result['run'], ['2165948'], binding={'plan': 'one', 'revision': 2}, client=client)
    other = state.with_name('other.json')
    with pytest.raises(ValueError, match='run_state_mismatch'):
        flow.load_session(other, result['run'], {'plan': 'one', 'revision': 1})


def test_failed_detail_is_retained_and_blocks_finish_until_retry(tmp_path):
    state, client, result = setup(tmp_path, pages=1)
    class Failed(Replay):
        def get(self, *a, **k):
            raise OSError('network unavailable')
    response = flow.details(state, result['run'], ['2165948'], client=Failed())
    assert response['status'] == 'search_incomplete'
    with pytest.raises(ValueError, match='incomplete_search_evidence'):
        flow.finish(state, result['run'], decision(client), client=client)
    assert flow.details(state, result['run'], ['2165948'], client=client)['status'] == 'details_ready'
    assert flow.finish(state, result['run'], decision(client), client=client)['eligibility'] == 'passed'


def test_exact_episode_is_locked(tmp_path):
    state, client, result = setup(tmp_path, pages=1)
    run, session = flow.load_session(state, result['run'])
    session.update(intent='specific_episode', episode=3)
    flow.save(run / 'session.json', session, state)
    flow.details(state, run, ['2165948'], client=client)
    with pytest.raises(ValueError, match='target_episode_conflict'):
        flow.finish(state, run, decision(client), client=client)


@pytest.fixture
def scheduled_track(tmp_path):
    state = tmp_path / 'state.json'
    repo = StateRepository(state)
    repo.command('fixture-tv', 'create_track', identity={
        'title': 'Fixture TV', 'aliases': [], 'season': 2, 'provider_bindings': {}})
    prompt = 'Check the latest regular episode of Fixture TV season two.'
    window = datetime.now(timezone(timedelta(hours=8))).replace(hour=0, minute=0, second=0, microsecond=0)
    day = ('MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU')[window.weekday()]
    rule = f'RRULE:FREQ=WEEKLY;BYDAY={day};BYHOUR=0;BYMINUTE=0'
    context = dict(automation_id='fixture-task', scope_hash=hashlib.sha256(prompt.encode()).hexdigest(),
                   timezone='Asia/Shanghai', regular_rrule=rule, current_rrule=rule,
                   window_start=window.isoformat(), attempt=0)
    repo.command('fixture-tv', 'append_outbox_action', owner={
        'automation_id': context['automation_id'], 'scope_hash': context['scope_hash'],
        'target_track_ids': ['fixture-tv'], 'cleanup_policy': 'delete_when_all_targets_completed'})
    return state, context, dict(id='fixture-task', prompt=prompt, rrule=rule, status='ACTIVE')


def test_scheduled_cache_denial_still_starts_search(scheduled_track, denied_evidence_cache):
    state, context, _ = scheduled_track
    result = flow.start(state, track_id='fixture-tv', intent='latest_regular', schedule_context=context,
                        query='Fixture TV', pages=1, client=Replay())
    run = Path(result['run'])
    assert result['status'] == 'listings_ready' and run.is_relative_to(denied_evidence_cache)
    assert flow.load_session(state, run)[1]['schedule_context']['automation_id'] == context['automation_id']
    flow.cleanup(StateRepository(state), run=run)
    assert not run.exists()


def test_no_writable_directory_uses_normal_retry_budget(scheduled_track, monkeypatch):
    from evidence_artifacts import WorkspaceUnavailable

    def unavailable(_state):
        raise WorkspaceUnavailable('cache and system temp are both read-only')

    monkeypatch.setattr(flow, 'new_workspace', unavailable)
    state, context, _ = scheduled_track
    result = flow.start(state, track_id='fixture-tv', intent='latest_regular', schedule_context=context,
                        query='Fixture TV', pages=1, client=Replay())
    assert result['status'] == 'schedule_pending' and result['run'] is None
    plan = result['plan']
    assert (plan['outcome'], plan['action'], plan['next_attempt']) == ('workspace_unavailable', 'retry', 1)


@pytest.mark.parametrize('confirmation', ['confirmed_tool_result', 'uncertain_readback'])
def test_provisional_higher_episode_closes_after_scheduling(scheduled_track, monkeypatch, confirmation):
    state, context, snapshot = scheduled_track
    before = state.read_bytes()
    original_listing = flow.raw.listing

    def listing(*args, **kwargs):
        result = original_listing(*args, **kwargs)
        result['rows'] = [dict(row, title=f'Fixture TV S02E{episode:02d}')
                          for row, episode in zip(result['rows'], (9, 8))]
        result.update(row_count=2, later_pages=[])
        return result

    monkeypatch.setattr(flow.raw, 'listing', listing)
    context.pop('scope_hash')
    context_file = state.with_name('context.json')
    context_file.write_text(json.dumps(context), encoding='utf-8')
    flags = ['--state', str(state), 'start', '--track-id', 'fixture-tv', '--intent', 'latest_regular',
             '--schedule-context', str(context_file), '--query', 'Fixture TV', '--pages', '1']
    result = flow.execute(flow.parser().parse_args(flags), client=Replay())
    run = Path(result['run'])
    assert [row[1] for row in result['listings'][0]['values']] == ['Fixture TV S02E09', 'Fixture TV S02E08']
    reason = 'Episode 8 matches the official listing. The higher upload has no independently verified numbering yet.'
    close_args = (state, run, 'latest_unresolved', reason)
    pending = flow.close(*close_args)
    assert pending['status'] == 'schedule_pending'
    plan = pending['plan']
    assert (plan['action'], plan['reason'], plan['next_attempt']) == ('retry', 'detail_incomplete', 1)
    assert flow.close(*close_args)['plan'] == plan
    # Re-enter using the run saved in this task's memory.
    assert (run / 'listing-1.json').is_file() and state.read_bytes() == before
    if confirmation == 'uncertain_readback':
        with pytest.raises(ValueError, match='schedule_not_applied'):
            flow.close(*close_args, schedule_snapshot=snapshot)
        assert (run / 'session.json').is_file()
        snapshot.update(rrule=plan['desired_rrule'], prompt='Reworded for the same bound show.')
        final = flow.close(*close_args, schedule_snapshot=snapshot)
    else:
        final = flow.execute(flow.parser().parse_args(['--state', str(state), 'close',
            '--run', str(run), '--status', 'latest_unresolved', '--reason', reason, '--schedule-applied']))
    assert final['status'] == 'latest_unresolved'
    assert final['schedule_receipt']['status'] == 'schedule_verified'
    assert final['schedule_receipt']['plan_id'] == plan['plan_id']
    assert not run.exists()
    assert state.read_bytes() == before


def test_interactive_close_on_unowned_track_preserves_original_behavior(tmp_path):
    state, _, initial = setup(tmp_path, pages=1)
    run = Path(initial['run'])
    result = flow.close(state, run, 'latest_unresolved', 'Episode numbering awaits more detail.')
    assert result['status'] == 'latest_unresolved'
    assert not run.exists()


def test_owned_track_legacy_close_cannot_silently_finish_weekly_search(scheduled_track):
    state, context, _ = scheduled_track
    result = flow.start(state, track_id='fixture-tv', intent='latest_regular',
                        query='Fixture TV', pages=1, client=Replay())
    run = Path(result['run'])
    reason = 'There is no listing for a new episode in this window.'
    try:
        response = flow.close(state, run, 'no_nyaa_release_for_target', reason)
    except ValueError as error:
        assert 'schedule' in str(error)
    else:
        assert response['status'] == 'schedule_context_required'
    assert (run / 'listing-1.json').is_file()
    pending = flow.close(state, run, 'no_nyaa_release_for_target', reason, schedule_context=context)
    assert pending['status'] == 'schedule_pending'
    assert pending['plan']['next_attempt'] == 1


def test_concrete_identity_conflict_can_stop_only_with_distinct_evidence(scheduled_track):
    state, context, _ = scheduled_track
    result = flow.start(state, track_id='fixture-tv', intent='latest_regular', schedule_context=context,
                        query='Fixture TV', pages=1, client=Replay())
    run = Path(result['run'])
    args = state, run, 'identity_ambiguous', 'Official and distributor catalogues assign the same identifier to different works.'
    official = {'source': 'https://official.example/catalogue/101', 'value': 'Fixture TV season two'}
    other = {'source': 'https://provider.example/catalogue/101', 'value': 'Fixture TV recap special'}
    for insufficient in ([], [official], [official, official], [official, {**other, 'value': official['value']}]):
        with pytest.raises(ValueError):
            flow.close(*args, conflict_evidence=insufficient)
        assert (run / 'listing-1.json').is_file()
    pending = flow.close(*args, conflict_evidence=[official, other])
    assert pending['status'] == 'schedule_pending'
    assert pending['plan']['reason'] == 'identity_ambiguous'
    assert pending['plan']['action'] == 'restore_regular'
    assert pending['plan']['next_retry_at'] is None
    assert flow.close(*args)['plan'] == pending['plan']


@pytest.mark.parametrize('error,reason,action', [
    (TimeoutError('timed out'), 'network_transient', 'retry'),
    (PermissionError('socket temporarily unavailable'), 'runtime_access_unavailable', 'retry'),
])
def test_scheduled_close_uses_request_failure_before_semantic_label(scheduled_track, monkeypatch, error, reason, action):
    state, context, _ = scheduled_track

    def failed_listing(*args, **kwargs):
        raise error

    monkeypatch.setattr(flow.raw, 'listing', failed_listing)
    result = flow.start(state, track_id='fixture-tv', intent='latest_regular', schedule_context=context,
                        query='Fixture TV', pages=1, client=Replay())
    assert result['status'] == 'search_incomplete'
    assert result['errors'][0]['scheduled_outcome'] == reason
    pending = flow.close(state, result['run'], 'latest_unresolved', 'No complete listing.')
    assert pending['status'] == 'schedule_pending'
    assert (pending['plan']['reason'], pending['plan']['action']) == (reason, action)


@pytest.mark.parametrize('unclassified', [False, True])
@pytest.mark.parametrize('references', [False, True])
def test_season_requires_ai_file_mapping_despite_aggregate_hint(tmp_path, unclassified, references):
    state = tmp_path / 'state.json'
    client = Replay()
    file = client.detail.files[0]
    client.detail = replace(client.detail, files=tuple(replace(file, name=name, size_bytes=int(1.3*1024**3), size='1.3 GiB')
        for name in ['Steel Ball Run E01.mkv', 'Steel Ball Run E02.mkv', 'Steel Ball Run OVA.mkv']))
    scope = {'kind': 'season', 'title': 'Steel Ball Run', 'season': None, 'episodes': 2,
             'reviewed': True, 'source_url': 'https://official.example/episodes', 'evidence_text': 'Two regular episodes'}
    listing = flow.start(state, intent='season', scope=scope, query='Steel Ball Run', pages=1, client=client)
    flow.details(state, listing['run'], ['2165948'], client=client)
    value = decision(client)
    value['selection'] = {'work_reason': 'Verified standalone work.', 'work_quotes': ['Steel Ball Run'],
        'subtitle_quotes': [], 'episodes': [{'episode': n, 'files': [f'Steel Ball Run E{n:02}.mkv'],
            'reason': f'Explicit regular E{n:02}', 'quotes': [f'Steel Ball Run E{n:02}.mkv']} for n in (1,2)],
        'excluded_videos': [] if unclassified else [{'file': 'Steel Ball Run OVA.mkv',
                                                    'reason': 'Explicit OVA outside regular scope', 'quotes': ['Steel Ball Run OVA.mkv']}]}
    if references:
        for i, entry in enumerate(value['selection']['episodes'], 1):
            entry.pop('files'); entry['file_refs'] = [f'f{i}']
        for entry in value['selection']['excluded_videos']:
            entry.pop('file'); entry['file_ref'] = 'f3'
    if unclassified:
        with pytest.raises(WorkflowError, match='unclassified_video_files'):
            flow.finish(state, listing['run'], value, client=client)
    else:
        result = flow.finish(state, listing['run'], value, client=client)
        assert result['eligibility'] == 'passed' and result['coverage']['episodes'] == 2
        assert StateRepository(state).read()['shows'] == []
