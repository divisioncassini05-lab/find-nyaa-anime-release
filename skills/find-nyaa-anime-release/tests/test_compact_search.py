"""Compact search transport and shared, independently audited episode lookups."""
import copy
from dataclasses import replace
from pathlib import Path

import pytest

import search_flow as flow
from nyaa_client import NyaaFileEntry, NyaaRelease, NyaaReleaseDetail, parse_size
from search_presentation import compact_parts, encoded_size, response_parts
from watch_v3.store import StateRepository

COMMON = "Exact text, including quotes and spacing. \t\r\n" * 8


class Episodes:
    def __init__(self):
        self.requests = []
        self.releases = {}
        for n in (1, 2, 3):
            cid = str(1234000 + n)
            title = f"例子 [Group] E0{n} 1080p"
            size = "1.5 GiB"
            release = NyaaRelease(cid, title, "Anime", size, parse_size(size), None, 1700000000,
                                  4, 2, 7, f"https://nyaa.si/view/{cid}", str(n) * 40)
            video = NyaaFileEntry(f"E0{n}.mkv", size, parse_size(size))
            self.releases[cid] = NyaaReleaseDetail(release, f"{title}\n{COMMON}End of E0{n}.\n", (video,))

    def fetch_listing(self, query, category, nfilter, page, timeout, **kwargs):
        self.requests.append((query, page))
        assert kwargs == {'sort': 'id', 'order': 'desc'}
        if query == "nothing":
            return '<table></table>'
        cid = str(1234004 - page)
        r = self.releases[cid].release
        more = f'<a href="/?p={page+1}">next</a>' if page < 3 else ''
        return (f'<tr><td></td><td><a href="/view/{cid}" title="{r.title}">{r.title}</a></td>'
                f'<td></td><td>{r.size}</td><td data-timestamp="{r.published_at}"></td>'
                f'<td>{r.seeders}</td><td>2</td><td>7</td></tr>{more}')

    def get(self, cid, **kwargs):
        self.requests.append(('detail', cid))
        return self.releases[cid]


def selection(n):
    return {'candidate_id': str(1234000+n), 'episode': n,
            'coverage': {'complete_for_target': True, 'reason': 'Checked all three pages.'},
            'selection': {'kind': 'regular', 'work_reason': 'Exact tracked work.', 'work_refs': ['title'],
                          'numbering': {'release_label': f'E0{n}', 'reason': 'Local episode label.',
                                        'evidence_refs': ['title']}, 'subtitle_refs': []},
            'quality_comparison': {'result': 'unknown', 'reason': 'No comparative evidence.',
                                   'limitations': 'No frame comparison.', 'alternatives': []}}


@pytest.fixture
def search(tmp_path):
    state = tmp_path / "state.json"
    StateRepository(state).command('example', 'create_track', identity={
        'title': '例子', 'aliases': ['Example'], 'season': None, 'provider_bindings': {}})
    client = Episodes()

    def call(*argv):
        args = flow.parser().parse_args(['--state', str(state), *argv])
        return flow.execute(args, client=client)

    return state, client, call


START = ('start', '--track-id', 'example', '--query', 'Example', '--intent', 'specific_episode')


def original_text(span, part):
    if isinstance(span, str):
        return span
    return ''.join(s if isinstance(s, str) else part['shared_text'][s] for s in span)


def test_compact_default_full_opt_out_preserve_provenance_and_dates(search):
    state, client, call = search
    first = call(*START, '--episode', '1', '--query', 'Alias')
    legacy = call(*START, '--episode', '1', '--query', 'Alias', '--full-output')
    assert 'columns' not in legacy and first['columns'][3].startswith('YYYYMMDDhhmm')
    assert encoded_size(first) < encoded_size(legacy)
    for i, (page, old) in enumerate(zip(first['listings'], legacy['listings']), 1):
        assert page['repeated_rows'] == len(old['repeated_ids'])
        assert page['later_pages'] == old['later_pages']
        assert len(page['values']) == len(old['values'])
        assert flow.raw.read(Path(first['run']) / f'listing-{i}.json')['rows'] == flow.raw.read(
            Path(legacy['run']) / f'listing-{i}.json')['rows']
        for row, other in zip(page['values'], old['values']):
            assert row[:3] == other[:3] and row[4:7] == other[4:7]
            assert row[3] == ''.join(c for c in other[3][:16] if c.isdigit())
            assert first['columns'][3][-6:] == other[3][-6:]
            assert row[7] == 'in'
    assert first['listings'][1]['later_pages'] == [3]
    assert first['listings'][2]['repeated_rows'] == 1
    assert first['listings'][3]['values'] == []
    cid = '1234003'
    detail = client.releases[cid]
    client.releases[cid] = replace(detail, release=replace(detail.release, seeders=0))
    changed = call('collect', '--run', first['run'], '--query', 'different', '--pages', '1')
    assert changed['listings'][0]['values'][0][4] == 0
    client.releases[cid] = replace(detail, release=replace(detail.release, title='Changed title'))
    changed = call('collect', '--run', first['run'], '--query', 'changed', '--pages', '1')
    assert changed['listings'][0]['values'][0][1] == 'Changed title'
    empty = call('collect', '--run', first['run'], '--query', 'nothing')
    assert empty['listings'][0]['rows'] == 0 and empty['listings'][0]['values'] == []


def test_compact_listing_budget_mixed_timezones_and_unknown_timestamps():
    pages = []
    for j, stamp in enumerate(('2026-01-01T09:01+08:00', '2026-01-02T09:02-05:00', None)):
        rows = [[str(j*1000+i), f'完整标题 {i} "OVA"' * 5, '3 GiB', stamp, 2, 1, 4, 'unknown'] for i in range(70)]
        pages.append(dict(query='title', page=j+1, rows=len(rows), later_pages=[j+2],
                          values=rows, repeated_ids=[], size_hint_basis={'episodes': 1}))
    source = {'listings': pages}
    before = copy.deepcopy(source)
    parts = list(compact_parts(source, 2500))
    assert len(parts) > 1 and all(encoded_size(p) <= 2500 for p in parts)
    assert all(p['columns'][3] == 'published' for p in parts)
    restored = [r[:-1] for p in parts for item in p['listings'] for r in item['values']]
    assert restored == [r[:-1] for page in pages for r in page['values']]
    assert source == before
    pages[0]['values'][0][1] *= 200
    with pytest.raises(ValueError, match='evidence_item_exceeds_transport_budget'):
        list(compact_parts(source, 2500))


def test_shared_text_roundtrip_each_part_and_all_candidate_local_refs(search):
    state, client, call = search
    start = call(*START, '--episodes', '1', '2', '3', '--pages', '3')
    result = call('details', '--run', start['run'], '--ids', *client.releases)
    assert result['shared_text'] == [COMMON]
    for item in result['candidates']:
        key = item['id']
        report = flow.raw.read(Path(start['run']) / f'detail-{key}.json')
        assert item['title'] == client.releases[key].release.title
        assert ''.join(original_text(t, result) for _, t in item['description']) == report['description']
        assert flow.expand_refs({'refs': ['d1']}, report) == {'quotes': [client.releases[key].description]}
        assert [f[0] for f in item['files']] == [f.name for f in client.releases[key].files]
    with pytest.raises(ValueError, match='evidence_ref_not_in_candidate'):
        flow.expand_refs({'refs': ['shared_text']}, report)
    views = [flow.detail_view(flow.raw.details(cid, client=client), start['quality_policy']) for cid in client.releases]
    source = {'candidates': views * 12}
    before = copy.deepcopy(source)
    parts = list(compact_parts(source, 4400))
    assert len(parts) > 1 and all(encoded_size(p) <= 4400 for p in parts)
    assert sum(map(encoded_size, parts)) < sum(map(encoded_size, response_parts(source, 4400)))
    assert [original_text(s, p) for p in parts for item in p['candidates'] for ref, s in item['description']] == [
        text for item in source['candidates'] for _, text in item['description']]
    assert [file for p in parts for item in p['candidates'] for file in item['files']] == [
        file for item in source['candidates'] for file in item['files']]
    assert source == before


def test_batch_reuses_pages_rechecks_each_exact_choice_and_never_advances(search):
    state, client, call = search
    before = state.read_bytes()
    first = call(*START, '--episodes', '1', '2', '3', '3')
    assert first['check_only_episodes'] == [1, 2, 3]
    assert first['size_hint_basis']['episodes'] == 1
    assert first['listings'][-1]['later_pages'] == [3]
    run = first['run']
    rest = call('collect', '--run', run, '--query', 'Example', '--pages', '1')
    assert rest['listings'][0]['values'][0][1].endswith('E01 1080p')
    call('details', '--run', run, '--ids', *client.releases)
    initial = flow.finish(state, run, [selection(3), selection(1)], client=client)
    assert initial['status'] == 'episodes_partial' and initial['remaining_episodes'] == [2]
    assert [v['episode'] for v in initial['checked_now']] == [3, 1]
    assert initial['search_facts']['listing_rows'] == 3 and Path(run).exists()
    with pytest.raises(ValueError, match='duplicate_episode_check'):
        flow.finish(state, run, selection(1), client=client)
    last = flow.finish(state, run, selection(2), client=client)
    assert last['status'] == 'episodes_checked' and last['remaining_episodes'] == []
    assert last['checked_now'][0]['nyaa_id'] == '1234002'
    assert last['qbittorrent']['status'] == 'not_attempted'
    assert state.read_bytes() == before and not Path(run).exists()
    assert [c for c in client.requests if c[0] == 'Example'] == [('Example', p) for p in [1, 2, 3]]
    assert all(client.requests.count(('detail', cid)) == 2 for cid in client.releases)


def test_bad_episode_retains_only_unresolved_target_and_original_guardrails(search):
    state, client, call = search
    before = state.read_bytes()
    start = call(*START, '--episodes', '1', '2', '--pages', '3')
    run = start['run']
    call('details', '--run', run, '--ids', *client.releases)
    original = client.releases['1234002']
    client.releases['1234002'] = replace(original, description='Changed after detail review')
    answer = flow.finish(state, run, [selection(1), selection(2)], client=client)
    assert answer['status'] == 'review_required' and answer['remaining_episodes'] == [2]
    assert answer['errors'][0]['code'] == 'candidate_details_changed'
    assert answer['checked_now'][0]['episode'] == 1
    assert Path(run).is_dir() and state.read_bytes() == before
    call('details', '--run', run, '--ids', '1234002')
    corrected = flow.finish(state, run, selection(2), client=client)
    assert corrected['status'] == 'episodes_checked' and not Path(run).exists()
    assert client.requests.count(('detail', '1234001')) == 2


def test_shared_episode_queries_are_locked_and_read_only(search):
    state, client, call = search
    with pytest.raises(ValueError, match='specific_episodes_required'):
        call(*START, '--episode', '1', '--episodes', '2')
    with pytest.raises(ValueError, match='specific_episodes_required'):
        call(*START, '--episodes', '0')
    with pytest.raises(ValueError, match='episode_batch_is_check_only'):
        call(*START, '--episodes', '2', '--enqueue-qbittorrent')
    assert not client.requests
    run = call(*START, '--episodes', '1', '2', '--pages', '3')['run']
    call('details', '--run', run, '--ids', *client.releases)
    for value, code in [
        (selection(3), 'target_episode_conflict'),
        ([selection(2), selection(2)], 'duplicate_episode_check'),
        ([selection(1), dict(selection(2), candidate_id='1234001')], 'reused_episode_release'),
        (dict(selection(2), candidate_id='5555555'), 'candidate_details_required'),
    ]:
        with pytest.raises(ValueError, match=code):
            flow.finish(state, run, value, client=client)
    with pytest.raises(ValueError, match='episode_batch_is_check_only'):
        flow.finish(state, run, selection(1), client=client, enqueue=True)
    assert not flow.load_session(state, run)[1].get('checked_episodes')


def test_cli_check_only_respects_unknown_subtitles_and_explicit_bounds(search):
    state, client, call = search
    run = call(*START, '--episodes', '2', '3', '--require-zh')['run']
    call('details', '--run', run, '--ids', '1234002', '1234003')
    answer = flow.finish(state, run, [selection(2), selection(3)], client=client)
    assert answer['status'] == 'review_required' and not answer['checked_now']
    assert answer['remaining_episodes'] == [2, 3]
    assert all(e['code'] == 'subtitle_evidence_required' for e in answer['errors'])
    run = call(*START, '--episodes', '2', '--min-gib-per-episode', '2')['run']
    call('details', '--run', run, '--ids', '1234002')
    answer = flow.finish(state, run, selection(2), client=client)
    assert answer['status'] == 'review_required' and answer['remaining_episodes'] == [2]


@pytest.mark.parametrize('status', ['release_unqualified', 'subtitle_unqualified', 'no_nyaa_release_for_target'])
def test_exact_negative_preserves_the_run_and_points_at_unread_source_pages(search, status):
    state, client, call = search
    first = call(*START, '--episode', '1', '--query', 'Extra')
    assert first['unread_parts'] == 0
    run = first['run']
    args = ('close', '--run', run, '--status', status, '--reason', 'Pages read so far', '--interactive')
    blocked = call(*args)
    assert blocked['status'] == 'coverage_incomplete' and blocked['next_pages'] == {'Example': 3, 'Extra': 3}
    page = call('collect', '--run', run, '--query', 'Example')
    assert page['listings'][0]['values'][0][0] == '1234001'
    assert call(*args)['next_pages'] == {'Extra': 3}
    call('collect', '--run', run, '--query', 'Extra')
    assert not flow.load_session(state, run)[1]['next_pages']
    call('details', '--run', run, '--ids', '1234001')
    assert flow.finish(state, run, selection(1), client=client)['eligibility'] == 'passed'


def test_batch_preserves_work_if_one_reference_is_invalid(search):
    state, client, call = search
    run = call(*START, '--episodes', '2', '3')['run']
    call('details', '--run', run, '--ids', '1234002', '1234003')
    wrong = selection(2)
    wrong['selection']['work_refs'] = ['d999']
    failed = flow.finish(state, run, [wrong, selection(3)], client=client)
    assert failed['errors'] == [{'episode': 2, 'code': 'evidence_ref_not_in_candidate'}]
    assert failed['remaining_episodes'] == [2] and failed['next_pages'] == {'Example': 3}
    closed = call('close', '--run', run, '--status', 'latest_unresolved',
                  '--reason', 'Older episode remains unchecked', '--interactive')
    assert closed['status'] == 'latest_unresolved' and not Path(run).exists()


def test_compact_receipt_uses_validated_local_refs_and_full_output_keeps_quotes(search):
    state, client, call = search
    source = client.releases['1234002']
    client.releases['1234002'] = replace(source, description='Subtitles: Chinese (Simplified)\n' + COMMON)
    item = selection(2)
    item['selection']['subtitle_refs'] = ['d1']
    item['quality_comparison']['alternatives'] = [
        {'candidate_id': '1234003', 'relation': 'ineligible', 'reason': 'Other episode.', 'refs': ['d1']}]
    def audit(*flags):
        run = call(*START, '--episode', '2', '--require-zh', *flags)['run']
        call('details', '--run', run, '--ids', '1234002', '1234003')
        return flow.finish(state, run, item, client=client)
    short, full = audit(), audit('--full-output')
    assert short['answer'] == full['answer']
    assert short['eligibility'] == full['eligibility'] == 'passed'
    assert short['selected']['magnet'] == full['selected']['magnet']
    assert short['selected']['subtitle_refs'] == ['d1']
    assert short['selected']['subtitle_evidence_count'] == 1
    assert 'subtitle_evidence' not in short['selected']
    assert full['selected']['subtitle_evidence'] == [client.releases['1234002'].description]
    assert full['quality_comparison']['alternatives'][0]['quotes'] == [client.releases['1234003'].description]
    assert short['quality_comparison'] == item['quality_comparison']
    assert encoded_size(short) < encoded_size(full)


def test_batch_timeout_does_not_discard_the_other_checks(search, monkeypatch):
    state, client, call = search
    run = call(*START, '--episodes', '2', '3')['run']
    call('details', '--run', run, '--ids', '1234002', '1234003')
    normal = client.get
    def fetch(cid, **kw):
        if cid == '1234002':
            raise TimeoutError('simulated outage')
        return normal(cid, **kw)
    monkeypatch.setattr(client, 'get', fetch)
    result = flow.finish(state, run, [selection(2), selection(3)], client=client)
    assert result['status'] == 'review_required' and result['remaining_episodes'] == [2]
    assert result['checked_now'][0]['episode'] == 3
    assert result['errors'][0]['error'] == 'TimeoutError'
    monkeypatch.setattr(client, 'get', normal)
    assert flow.finish(state, run, selection(2), client=client)['status'] == 'episodes_checked'


def test_compact_cli_requires_all_unread_parts_before_more_requests(search, monkeypatch):
    state, client, call = search
    real = flow.raw.listing
    def large(*args, **kwargs):
        page = real(*args, **kwargs)
        page['rows'] = [dict(page['rows'][0], nyaa_id=str(3000000+i),
                             title=f'作品 S02E{i:03} 完整日文标题 ' + ('長い' * 28)) for i in range(240)]
        page['row_count'] = len(page['rows'])
        return page
    monkeypatch.setattr(flow.raw, 'listing', large)
    start = call(*START, '--episodes', '1', '2', '--pages', '1')
    assert start['unread_parts'] >= 2
    run = start['run']
    for command in (('collect', '--run', run, '--query', 'another'),
                    ('details', '--run', run, '--ids', '3000000'),
                    ('close', '--run', run, '--status', 'latest_unresolved', '--reason', 'unknown')):
        with pytest.raises(ValueError, match='unread_search_output'):
            call(*command)
    rows = []
    while True:
        assert encoded_size(start) <= 24000
        rows.extend(r[0] for p in start['listings'] for r in p['values'])
        if not start['unread_parts']:
            break
        start = call('view', '--run', run)
    assert rows == [str(n) for n in range(3000000, 3000240)]
