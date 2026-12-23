#!/usr/bin/env python3
"""Mechanical search orchestration; the caller supplies every semantic decision.

Raw listings/details remain intact on disk. Presentation removes redundant fields,
never candidates, titles, description text or file entries.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path
import sys

from anime_release import raw_evidence as raw
from anime_release.models import WorkflowError
from anime_release.reviewed import VIDEO
from anime_release.storage import atomic_json
from evidence_artifacts import WorkspaceUnavailable, new_workspace, owned_run, current_run, write_evidence, cleanup
from http_transport import TransportError, error_code, scheduled_outcome
from quality_review import bounds, policy_from_args, validate_policy
from runtime_paths import DEFAULT_STATE
from search_presentation import (OUTPUT_BYTES, compact_duplicates, compact_parts, compact_receipt,
                                 description_blocks, encoded_size, response_parts)
from scheduled_watch import (SEARCH_OUTCOMES, plan_retry, timestamp, validate_intent,
                             verify_application, weekly_fields)
from watch_v3.evidence import DiscoveryService, QualityPolicy, ReviewManifest, ReviewValidator
from watch_v3.store import StateRepository


def need(ok, code):
    if not ok:
        raise ValueError(code)


def save(path, value, state):
    return write_evidence(path, value, state)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def date_text(row):
    stamp = row.get('published_at')
    return (datetime.fromtimestamp(stamp, timezone.utc).astimezone().isoformat(timespec='minutes')
            if stamp is not None else row.get('published'))


def table(report, policy=None, scope=None):
    """One intact title per source row; ID reconstructs URL, date includes offset."""
    lower, upper = bounds(policy) if policy else (1, 2)
    count = (scope or {}).get('episodes', 1)
    count = count if type(count) is int and count > 0 else 1
    if (scope or {}).get('kind') == 'movie':
        count, lower, upper = 1, (policy or {}).get('min_total_gib') or 10, (policy or {}).get('max_total_gib')
    def hint(row):
        size = row.get('size_bytes')
        if type(size) is not int:
            return 'unknown'
        gib = size / 1024 ** 3
        return 'below_estimate' if gib < count * lower else 'above_estimate' if upper is not None and gib > count * upper else 'within_estimate'
    return {'query': report['query'], 'page': report['page'], 'rows': report['row_count'],
            'later_pages': report['later_pages'],
            'size_hint_basis': {'episodes': count, 'per_episode_min_gib': lower, 'per_episode_max_gib': upper,
                                'use': 'coarse_inspection_only_never_qualification_or_title_classification'},
            'columns': ['id', 'title', 'size', 'published', 'seeders', 'leechers', 'downloads', 'total_size_hint'],
            'values': [[r['nyaa_id'], r['title'], r['size'], date_text(r),
                        r['seeders'], r['leechers'], r['downloads'], hint(r)] for r in report['rows']]}


def identity_context(show):
    return {key: show[key] for key in ('track_id', 'identity_revision', 'identity',
                                     'broadcast', 'progress', 'lifecycle')}


def checked_show(repo, track_id):
    show = repo.find(track_id=track_id)
    need(show is not None, 'identity_required')
    need(show['lifecycle']['phase'] != 'blocked', 'identity_blocked')
    return show


def load_session(state, run, binding=None, *, closing=False):
    need(not Path(run).is_symlink(), 'owned_run_required')
    run = current_run(run, state)
    need(owned_run(run, state), 'run_state_mismatch')
    session = read(run / 'session.json')
    need(session.get('kind') == 'semantic-search-session' and session.get('binding') == binding,
         'search_binding_changed')
    need(closing or not session.get('schedule_close'), 'schedule_close_pending')
    need(all(re.fullmatch(r'listing-[1-9][0-9]*\.json', name) for name in session['listings'])
         and all(re.fullmatch(r'[0-9]+', cid) and name == f'detail-{cid}.json'
                 for cid, name in session['details'].items()), 'invalid_session_evidence_paths')
    need(all(not (run / name).is_symlink() for name in session['listings'] + list(session['details'].values())),
         'invalid_session_evidence_paths')
    need(all(re.fullmatch(r'view-[1-9][0-9]*\.json', name) and not (run / name).is_symlink()
             for name in session.get('pending_views', [])), 'invalid_session_view_paths')
    validate_policy({'quality_policy': session['policy']}, session['policy'])
    if session.get('track_id'):
        show = checked_show(StateRepository(state), session['track_id'])
        need(show['identity_revision'] == session['identity_revision'], 'identity_revision_conflict')
    return run, session


def present(state, run, session, response, *, context=None):
    if session.get('compact'):
        # start appends identity/policy once. Reserve room before issuing the first view.
        reserve = encoded_size(context) if context else 0
        parts = list(compact_parts(response, OUTPUT_BYTES - reserve))
    else:
        parts = list(response_parts(response))
    session['pending_views'] = []
    for part in parts[1:]:
        session['view_count'] = session.get('view_count', 0) + 1
        name = f'view-{session["view_count"]}.json'
        save(run / name, part, state)
        session['pending_views'].append(name)
    run = save(run / 'session.json', session, state).parent
    parts[0]['run'] = str(run)
    return view_status(parts[0], session)


def view_status(response, session):
    response['unread_parts'] = len(session.get('pending_views', []))
    if response['unread_parts'] and session.get('compact'):
        response['next'] = 'Read all. Run view --run RUN until unread_parts=0 before continuing.'
    elif response['unread_parts']:
        response['next'] = 'Read all titles/details here, then run view --run RUN for the next intact part. Collect/details/finish are blocked until unread_parts is zero. Do not grep or count title patterns instead of reading.'
    return response


def view(state, run, *, binding=None):
    run, session = load_session(state, run, binding)
    need(bool(session.get('pending_views')), 'no_unread_search_output')
    response = read(run / session['pending_views'].pop(0))
    response['run'] = str(save(run / 'session.json', session, state).parent)
    return view_status(response, session)


def check_schedule_context(context, show, intent):
    fields = ('automation_id', 'regular_rrule', 'current_rrule',
              'timezone', 'window_start', 'attempt')
    need(isinstance(context, dict) and all(k in context for k in fields), 'schedule_context_required')
    need(intent == 'latest_regular' and show is not None, 'scheduled_latest_track_required')
    need(any(owner['automation_id'] == context['automation_id']
             and show['track_id'] in owner['target_track_ids']
             for owner in show.get('automation_owners', [])), 'automation_owner_changed')
    # Accept only scheduling inputs. The run supplies the actual clock and outcome.
    return {key: context[key] for key in fields}


def start(state, *, track_id=None, title=None, query=None, pages=2, intent='next_tracked',
          episode=None, policy=None, binding=None, scope=None, client=None, schedule_context=None, delivery_args=None,
          compact=False, episodes=None):
    policy = policy or policy_from_args(argparse.Namespace())
    validate_policy({'quality_policy': policy}, policy)
    repo = StateRepository(state)
    show = repo.find(track_id=track_id) if track_id else repo.find(title=title) if title else None
    package = intent in {'season', 'movie'}
    if not package and show is None:
        return {'status': 'identity_required', 'track_id': track_id, 'title': title,
                'next': 'Verify work/season/aliases, then create the authorized track using airing-watch-state.md.'}
    if show and not package:
        show = checked_show(repo, show['track_id'])
    if schedule_context is not None:
        schedule_context = check_schedule_context(schedule_context, show, intent)
    wants_download = binding.get('enqueue') if binding is not None else getattr(delivery_args, 'enqueue_qbittorrent', False)
    if episodes is not None:
        need(intent == 'specific_episode' and episode is None and scope is None
             and isinstance(episodes, list) and episodes
             and all(type(n) is int and n > 0 for n in episodes), 'specific_episodes_required')
        need(not wants_download and schedule_context is None and
             (binding is None or binding.get('mode') == 'missing_episodes'), 'episode_batch_is_check_only')
        episodes = list(dict.fromkeys(episodes))
    if wants_download and query and show and not package and any(not op.get('committed') for op in show['operations'].values()):
        from watch_v3.cli import client as delivery_client, parser as watch_parser
        from watch_v3.workflow import Workflow, render_report
        args = delivery_args or watch_parser().parse_args(['--state', str(state), 'recover', '--operation', 'pending'])
        resumed = Workflow(repo, delivery_client(args)).resume_pending(show['track_id'])
        if resumed:
            return render_report(repo, resumed)
    context = {'identity': identity_context(show) if show and not package else scope,
               'intent': intent, 'quality_policy': policy, 'size_bounds_gib': bounds(policy)}
    if episodes is not None:
        context['check_only_episodes'] = episodes
    if not query:
        return {'status': 'query_required', 'read_only': True, **context,
                'write_directory': str(Path(state).resolve().parent),
                'next': 'Choose distinctive verified work aliases (usually the romanized release name); batch them as repeated --query arguments. Interpret season markers from titles, not fragile query suffixes. The skill creates its temporary evidence directory.'}
    need(intent != 'specific_episode' or episodes or type(episode) is int and episode > 0, 'target_episode_required')
    need(not package or isinstance(scope, dict) and scope.get('kind') == intent, 'package_scope_required')
    session = {'kind': 'semantic-search-session', 'binding': binding, 'policy': policy,
               'track_id': show['track_id'] if show and not package else None,
               'identity_revision': show['identity_revision'] if show and not package else None,
               'intent': intent, 'episode': episode, 'episodes': episodes, 'scope': scope, 'compact': compact,
               'listings': [], 'details': {}, 'errors': [], 'schedule_context': schedule_context}
    try:
        run = new_workspace(state)
        run = save(run / 'session.json', session, state).parent
        return {**collect(state, run, query=query, pages=pages, binding=binding, client=client,
                          context=context), **context}
    except WorkspaceUnavailable:
        if schedule_context is None:
            raise
        plan = plan_retry({**schedule_context, 'now': datetime.now(timezone.utc).isoformat(),
                           'outcome': 'workspace_unavailable'})
        return {'status': 'schedule_pending', 'stage': 'workspace', 'run': None, 'plan': plan,
                'next': 'Save this plan in task memory and apply the schedule to the same task.'}


def request_error(key, error):
    cause = error
    while cause.__cause__ is not None and not isinstance(cause, TransportError):
        cause = cause.__cause__
    outcome = cause.scheduled_outcome if isinstance(cause, TransportError) else scheduled_outcome(error_code(cause), [])
    return {'request': key, 'error': type(error).__name__, 'scheduled_outcome': outcome}


def collect(state, run, *, query, pages=2, binding=None, client=None, context=None):
    run, session = load_session(state, run, binding)
    need(not session.get('pending_views'), 'unread_search_output')
    need(type(pages) is int and 1 <= pages <= 20, 'invalid_page_count')
    queries = [query] if isinstance(query, str) else query
    need(isinstance(queries, list) and queries and all(isinstance(q, str) and q.strip() for q in queries), 'queries_required')
    queries = list(dict.fromkeys(q.strip() for q in queries))
    existing = [raw.read(run / name, 'nyaa_listing') for name in session['listings']]
    reports = []
    for query in queries:
        first = max((p['page'] for p in existing if p['query'] == query), default=0) + 1
        for page in range(first, first + pages):
            key = {'query': query, 'page': page}
            try:
                report = raw.listing(query, page, client=client)
            except Exception as error:
                session['errors'] = [e for e in session['errors'] if e.get('request') != key]
                session['errors'].append(request_error(key, error))
                break
            name = f'listing-{len(session["listings"]) + 1}.json'
            save(run / name, report, state)
            session['listings'].append(name)
            session['errors'] = [e for e in session['errors'] if e.get('request') != key]
            reports.append(table(report, session['policy'], session.get('scope')))
            more = session.setdefault('next_pages', {})
            if report['later_pages']:
                more[query] = page + 1
            else:
                more.pop(query, None)
            if page + 1 not in report['later_pages']:
                break
    reports = compact_duplicates(reports, [table(page, session['policy'], session.get('scope')) for page in existing])
    return present(state, run, session,
        {'status': 'search_incomplete' if session['errors'] else 'listings_ready',
         'run': str(run), 'listings': reports, 'errors': session['errors'],
         'next': 'Read every original title. repeated_ids are identical rows already shown, with their additional query/page provenance retained here. Fetch plausible details together; collect more pages only if coverage is unresolved.'},
        context=context)


def evidence_refs(report):
    """Candidate-local exact text; references cannot borrow another release's evidence."""
    return {'title': report['release']['title'],
            **{f'd{i}': text for i, text in enumerate(description_blocks(report['description']), 1)},
            **{f'f{i}': entry['name'] for i, entry in enumerate(report['files'], 1)}}


def expand_refs(value, report):
    """The Agent chooses evidence; scripts copy it without paraphrasing or guessing."""
    sources = evidence_refs(report)
    keys = {'refs': 'quotes', 'work_refs': 'work_quotes', 'evidence_refs': 'evidence_quotes',
            'subtitle_refs': 'subtitle_quotes', 'selected_refs': 'selected_quotes'}
    if isinstance(value, list):
        return [expand_refs(item, report) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: expand_refs(item, report) for key, item in value.items() if key not in keys}
    for key, dest in keys.items():
        if key not in value:
            continue
        refs = value[key]
        need(isinstance(refs, list) and all(isinstance(ref, str) and ref in sources for ref in refs),
             'evidence_ref_not_in_candidate')
        quotes = result.get(dest, [])
        need(isinstance(quotes, list), 'evidence_quotes_required')
        result[dest] = list(dict.fromkeys([*quotes, *(sources[ref] for ref in refs)]))
    return result


def detail_view(report, policy):
    release = report['release']
    lower, upper = bounds(policy)
    files = []
    for i, entry in enumerate(report['files'], 1):
        size = entry.get('size_bytes')
        gib = size / 1024 ** 3 if type(size) is int else None
        hint = 'unknown' if gib is None else 'below' if gib < lower else 'above' if upper is not None and gib > upper else 'within'
        files.append([entry['name'], entry['size'], round(gib, 6) if gib is not None else None, hint, f'f{i}'])
    return {'id': release['nyaa_id'], 'title': release['title'], 'size': release['size'],
            'published': date_text(release), 'seeders': release['seeders'],
            'leechers': release['leechers'], 'downloads': release['downloads'],
            'title_ref': 'title', 'description_columns': ['ref', 'text'],
            'description': [[ref, text] for ref, text in evidence_refs(report).items() if ref.startswith('d')],
            'file_columns': ['name', 'size', 'gib', 'regular_size_hint', 'ref'],
            'files': files}


def details(state, run, ids, *, binding=None, client=None):
    run, session = load_session(state, run, binding)
    need(not session.get('pending_views'), 'unread_search_output')
    ids = list(dict.fromkeys(str(cid) for cid in ids))
    rows = {r['nyaa_id'] for name in session['listings'] for r in raw.read(run / name, 'nyaa_listing')['rows']}
    need(ids and all(cid in rows for cid in ids), 'candidate_not_in_listing')
    reports = []
    for cid in ids:
        key = {'candidate_id': cid}
        try:
            report = raw.details(cid, client=client)
        except Exception as error:
            session['errors'] = [e for e in session['errors'] if e.get('request') != key]
            session['errors'].append(request_error(key, error))
            continue
        name = f'detail-{cid}.json'
        save(run / name, report, state)
        session['details'][cid] = name
        session['errors'] = [e for e in session['errors'] if e.get('request') != key]
        reports.append(detail_view(report, session['policy']))
    return present(state, run, session,
        {'status': 'search_incomplete' if session['errors'] else 'details_ready',
         'run': str(run), 'candidates': reports, 'errors': session['errors'],
         'next': 'Submit semantic decision via stdin; use candidate-local title/dN/fN evidence refs to avoid copying quotes. Unknown subtitle languages stay unknown; size hints do not classify files or prove quality.'})


def make_review(state, run, session, decision):
    need(isinstance(decision, dict), 'semantic_decision_required')
    cid = str(decision.get('candidate_id', ''))
    need(cid in session['details'], 'candidate_details_required')
    detail_path = run / session['details'][cid]
    detail = raw.read(detail_path, 'nyaa_detail')
    listings = [run / name for name in session['listings']]
    selection = expand_refs(copy.deepcopy(decision.get('selection', {})), detail)
    need(isinstance(selection, dict), 'semantic_selection_required')
    # The Agent maps episodes/exclusions to displayed file IDs. Resolve exact paths
    # mechanically, without guessing from order, filename patterns or file count.
    file_names = {f'f{i}': entry['name'] for i, entry in enumerate(detail['files'], 1)}
    for entry in selection.get('episodes', []):
        if 'file_refs' in entry:
            refs = entry.pop('file_refs')
            need(isinstance(refs, list) and refs and all(ref in file_names for ref in refs), 'invalid_file_reference')
            files = [file_names[ref] for ref in refs]
            need('files' not in entry or entry['files'] == files, 'conflicting_file_reference')
            entry['files'] = files
    for entry in selection.get('excluded_videos', []):
        if 'file_ref' in entry:
            ref = entry.pop('file_ref')
            need(isinstance(ref, str) and ref in file_names, 'invalid_file_reference')
            need('file' not in entry or entry['file'] == file_names[ref], 'conflicting_file_reference')
            entry['file'] = file_names[ref]
    if session['track_id']:
        show = checked_show(StateRepository(state), session['track_id'])
        episode = decision.get('episode')
        need(type(episode) is int and episode > 0, 'target_episode_required')
        need(session['episode'] is None or episode == session['episode'], 'target_episode_conflict')
        need(session.get('episodes') is None or episode in session['episodes'], 'target_episode_conflict')
        review = DiscoveryService().draft(show, listings, detail_path, session['intent'], episode, session['policy'])
        need(selection.get('kind') == 'regular', 'regular_episode_decision_required')
        numbering = selection.get('numbering', {})
        need(isinstance(numbering, dict), 'numbering_review_required')
        numbering.update(target_episode=episode, target_season=show['identity'].get('season'))
        selection['numbering'] = numbering
        videos = [entry for entry in detail['files'] if Path(entry['name']).suffix.lower() in VIDEO]
        need(len(videos) == 1, 'single_regular_file_unconfirmed')
        # The Agent classifies this release as one regular episode. Its sole file
        # path is mechanical; the validator still checks its exact current size.
        selection['video_file'] = videos[0]['name']
        review['coverage'] = copy.deepcopy(decision.get('coverage', {}))
        review['key_decisions'] = copy.deepcopy(decision.get('key_decisions', []))
    else:
        review = {'schema_version': 1, 'kind': 'package_review', 'candidate_id': cid,
                  'scope': copy.deepcopy(session['scope']), 'quality_policy': session['policy'],
                  'listing_reports': [str(p) for p in listings], 'detail_report': str(detail_path)}
    comparison = copy.deepcopy(decision.get('quality_comparison', {}))
    need(isinstance(comparison, dict), 'quality_comparison_required')
    alternatives = comparison.pop('alternatives', [])
    comparison = expand_refs(comparison, detail)
    comparison['alternatives'] = []
    for alternative in alternatives:
        alt_id = str(alternative.pop('candidate_id', ''))
        need(alt_id in session['details'], 'comparison_details_required')
        alternative = expand_refs(alternative, raw.read(run / session['details'][alt_id], 'nyaa_detail'))
        alternative['detail_report'] = session['details'][alt_id]
        comparison['alternatives'].append(alternative)
    review.update(listing_reports=list(session['listings']), detail_report=session['details'][cid])
    review.update(selection=selection, quality_comparison=comparison, reviewed=True)
    return review


def final_receipt(result, scopes, session):
    """Objective answer facts come from recorded requests and the validation result."""
    report = result.get('report') or result
    counts = {}
    for page in scopes:
        count = counts.setdefault(page['query'], {'pages': 0, 'rows': 0})
        count['pages'] += 1
        count['rows'] += page['rows']
    facts = {'queries': [{'query': q, **n} for q, n in counts.items()],
             'listing_rows': sum(p['rows'] for p in scopes), 'candidate_details': len(session['details'])}
    lines = [f"本次获取 {facts['listing_rows']} 条完整列表记录，检查 {facts['candidate_details']} 份候选详情。",
             '实际查询：' + '；'.join(f"{json.dumps(q, ensure_ascii=False)}：{n['pages']} 页、{n['rows']} 条" for q, n in counts.items()) + '。']
    if report.get('eligibility') == 'passed':
        title = (report.get('work_identity') or session.get('scope') or {}).get('title')
        episode = report.get('target_episode')
        lines.append(f"审核通过：{title or '目标作品'}" + (f"，第 {episode} 集。" if type(episode) is int else '。'))
        selected = report.get('selected') or {}
        url = selected.get('url') or report.get('source_url')
        if url:
            lines.append(f"资源：{url}")
        if selected.get('title'):
            lines.append('标题：' + selected['title'])
        if selected.get('size'):
            lines.append('大小：' + str(selected['size']))
        if selected.get('seeders') is not None:
            lines.append('做种数：' + str(selected['seeders']))
        if selected and not selected.get('subtitle_evidence'):
            lines.append('本次审核未核实具体字幕语言。')
    qb = report.get('qbittorrent') or {}
    if report.get('status') == 'latest_already_handled':
        lines.append('该集此前已处理；本次仍重新获取列表和候选详情并审核，所列资源是本轮审核结果。')
    if (result.get('receipt') or {}).get('accepted'):
        lines.append('qBittorrent 已接受该资源。')
    elif qb.get('status') == 'not_attempted':
        lines.append('本次未提交下载。')
    if not (result.get('receipt') or {}).get('accepted') and (report.get('progress') or {}).get('advanced') is False:
        lines.append('观看进度未推进。')
    result['search_facts'] = facts
    result['answer'] = '\n\n'.join(lines)
    return result


def check_episodes(state, run, session, decisions, *, binding, client):
    """Reuse one discovery for separate link-only audits, with no inferred episode mapping."""
    items = decisions if isinstance(decisions, list) else [decisions]
    need(items and all(isinstance(d, dict) for d in items), 'semantic_decision_required')
    checked = session.setdefault('checked_episodes', {})
    targets = [d.get('episode') for d in items]
    ids = [str(d.get('candidate_id', '')) for d in items]
    need(all(type(n) is int and n in session['episodes'] for n in targets), 'target_episode_conflict')
    need(len(set(targets)) == len(items) and all(str(n) not in checked for n in targets),
         'duplicate_episode_check')
    need(len(set(ids)) == len(items) and not set(ids).intersection(checked.values()), 'reused_episode_release')
    need(all(cid in session['details'] for cid in ids), 'candidate_details_required')
    results, errors = [], []
    facts = None
    for episode, item in zip(targets, items):
        try:
            result = finish(state, run, item, binding=binding, client=client, keep_run=True)
        except WorkflowError as exc:
            errors.append({'episode': episode, **exc.as_dict()})
            continue
        except (TransportError, TimeoutError, ConnectionError) as exc:
            errors.append({'episode': episode, **request_error({'candidate_id': item['candidate_id']}, exc)})
            continue
        except ValueError as exc:
            # A local mapping error is repairable for one episode. Run, identity
            # and policy errors affect every episode and must stop the whole call.
            if str(exc) not in {'evidence_ref_not_in_candidate', 'evidence_quotes_required',
                                'regular_episode_decision_required', 'numbering_review_required',
                                'single_regular_file_unconfirmed', 'comparison_details_required',
                                'selection_required', 'quality_comparison_required'}:
                raise
            errors.append({'episode': episode, 'code': str(exc)})
            continue
        need(result.get('eligibility') == 'passed' and result.get('target_episode') == episode,
             'episode_check_failed')
        selected = result['selected']
        checked[str(episode)] = selected['nyaa_id']
        facts = result['search_facts']
        if session.get('compact'):
            # Evidence has already been read. Do not echo entire subtitle descriptions,
            # the identical policy or the query transcript once per episode.
            entry = {k: v for k, v in selected.items() if k != 'subtitle_evidence'}
            entry.setdefault('subtitle_evidence_count', len(selected.get('subtitle_evidence') or []))
            results.append({'episode': episode, **entry})
        else:
            results.append(result)
    remaining = [n for n in session['episodes'] if str(n) not in checked]
    response = {'status': 'review_required' if errors else 'episodes_partial' if remaining else 'episodes_checked',
                'checked_now': results, 'remaining_episodes': remaining, 'errors': errors,
                'search_facts': facts, 'state_update': 'none', 'qbittorrent': {'status': 'not_attempted'}}
    if remaining:
        response['run'] = str(save(run / 'session.json', session, state).parent)
        response['next_pages'] = session.get('next_pages', {})
        response['next'] = 'Reuse this run for remaining episodes. Finish only new decisions or close with the supported outcome.'
    else:
        response['cleanup'] = cleanup(StateRepository(state), run=run)
    return response


def finish(state, run, decision, *, binding=None, client=None, enqueue=False, delivery_args=None, keep_run=False):
    run, session = load_session(state, run, binding)
    need(not session.get('pending_views'), 'unread_search_output')
    need(not session['errors'], 'incomplete_search_evidence')
    if session.get('episodes') is not None:
        need(not enqueue and session['intent'] == 'specific_episode', 'episode_batch_is_check_only')
        if not keep_run:
            return check_episodes(state, run, session, decision, binding=binding, client=client)
    if isinstance(decision, list):
        need(decision and not enqueue, 'choices_require_link_only')
        results = [finish(state, run, item, binding=binding, client=client, keep_run=True) for item in decision]
        return {'status': 'choices_ready', 'choices': results, 'cleanup': cleanup(StateRepository(state), run=run)}
    review = make_review(state, run, session, decision)
    path = save(run / 'review.json', review, state)
    run = path.parent
    scopes = [{'query': page['query'], 'page': page['page'], 'rows': page['row_count']}
              for name in session['listings'] for page in [raw.read(run / name, 'nyaa_listing')]]
    if session['track_id']:
        show = checked_show(StateRepository(state), session['track_id'])
        policy = QualityPolicy(**session['policy'])
        if enqueue:
            from watch_v3.cli import client as delivery_client
            from watch_v3.workflow import Workflow, Request, render_report
            repo = StateRepository(state)
            result = render_report(repo, Workflow(repo, delivery_client(delivery_args), validator=ReviewValidator(client)).deliver(
                Request(show['identity']['title'], path, policy,
                        str(delivery_args.qbittorrent_save_path) if delivery_args.qbittorrent_save_path else None)))
        else:
            result = ReviewValidator(client).validate(ReviewManifest.load(path), show, policy).report
    else:
        import package_release
        if enqueue:
            from watch_v3.cli import client as delivery_client
            result = package_release.deliver(path, session['policy'], Path(state).parent / '.package-deliveries',
                delivery_client(delivery_args), evidence_client=client,
                save_path=str(delivery_args.qbittorrent_save_path) if delivery_args.qbittorrent_save_path else None)
        else:
            _, result, _ = package_release.audit(path, session['policy'], client=client)
    final_receipt(result, scopes, session)
    # The validator and host see full evidence. Only the link-only display may use refs.
    if not keep_run and (result.get('eligibility') == 'passed' or result.get('status') in {'delivery_recorded', 'already_accepted', 'recovered'}):
        try:
            result['cleanup'] = cleanup(StateRepository(state), run=run) if run.exists() else {'status': 'already_cleaned'}
        except (ValueError, OSError):
            result['cleanup'] = {'status': 'cleanup_pending'}
    if session.get('compact') and not enqueue:
        return compact_receipt(result, decision, review)
    return result


def negative_outcome(status, errors, conflict):
    if status == 'approval_refused':
        return 'permission_denied'
    if errors:
        # Preserve explicit access and trust failures when requests have mixed outcomes.
        outcomes = {e.get('scheduled_outcome', 'permanent_failure') for e in errors}
        return next(code for code in ('permission_denied', 'tls_failure', 'permanent_failure',
                                      'runtime_access_unavailable', 'network_transient') if code in outcomes)
    if status == 'identity_ambiguous':
        need(isinstance(conflict, list) and len(conflict) == 2 and all(
            isinstance(e, dict) and all(isinstance(e.get(k), str) and e[k].strip()
                                        for k in ('source', 'value')) for e in conflict)
            and all(conflict[0][k].strip() != conflict[1][k].strip() for k in ('source', 'value')),
            'contradictory_identity_evidence_required')
        return status
    need(status in SEARCH_OUTCOMES, 'unsupported_search_outcome')
    return SEARCH_OUTCOMES[status]


def close(state, run, status, reason, *, binding=None, schedule_context=None, interactive=False,
          schedule_snapshot=None, saved_intent=None, conflict_evidence=None, replan=False, schedule_applied=False):
    run, session = load_session(state, run, binding, closing=True)
    need(not session.get('pending_views'), 'unread_search_output')
    need(bool(reason.strip()), 'outcome_reason_required')
    repo = StateRepository(state)
    show = repo.find(track_id=session['track_id']) if session['track_id'] else None
    stored = session.get('schedule_context')
    if stored:
        stored = check_schedule_context(stored, show, session['intent'])
    if schedule_context is not None:
        schedule_context = check_schedule_context(schedule_context, show, session['intent'])
        need(stored is None or stored == schedule_context, 'schedule_context_changed')
    context = stored or schedule_context
    owned_latest = session['intent'] == 'latest_regular' and show and show.get('automation_owners')
    if context is None and not interactive and binding is None and owned_latest:
        return {'status': 'schedule_context_required', 'run': str(run),
                'next': 'Repeat close with --schedule-context FILE. Manual or check-only searches can use --interactive.'}
    result = {'status': status, 'reason': reason, 'decision_source': 'agent_semantic_review', 'state_update': 'none'}
    need(status != 'search_incomplete' or session['errors'], 'request_failure_evidence_required')
    if session['errors']:
        result.update(status='search_incomplete', errors=session['errors'], run=str(run))
        if context is None:
            return result
    if (session['intent'] == 'specific_episode' and session.get('next_pages')
            and status in {'no_nyaa_release_for_target', 'release_unqualified', 'subtitle_unqualified'}):
        return {'status': 'coverage_incomplete', 'run': str(run), 'next_pages': session['next_pages'],
                'state_update': 'none',
                'next': 'Collect remaining pages for this exact target, or close as latest_unresolved with the scope checked.'}
    if context is not None:
        need(not interactive, 'scheduled_session_cannot_be_interactive')
        check_schedule_context(context, show, session['intent'])
        pending = session.get('schedule_close')
        if pending and conflict_evidence is None:
            conflict_evidence = pending.get('conflict_evidence')
        outcome = negative_outcome(status, session['errors'], conflict_evidence)
        now = datetime.now(timezone.utc)
        if pending:
            need(pending['status'] == status and pending['plan']['outcome'] == outcome,
                 'schedule_close_outcome_changed')
            result['reason'] = pending['reason']
        if replan:
            need(pending and schedule_snapshot, 'expired_plan_readback_required')
            prior = pending['plan']
            validate_intent(prior, schedule_snapshot, saved_intent)
            need(prior['next_retry_at'] and timestamp(prior['next_retry_at']) <= now,
                 'retry_still_pending')
            actual = weekly_fields(schedule_snapshot['rrule'])
            need(actual != weekly_fields(prior['desired_rrule']) and
                 actual == weekly_fields(prior['observed_rrule']), 'automation_schedule_changed')
        if not pending or replan:
            plan = plan_retry({**context, 'now': now.isoformat(), 'outcome': outcome})
            pending = {'status': status, 'reason': reason, 'plan': plan}
            if conflict_evidence:
                pending['conflict_evidence'] = conflict_evidence
            session.update(schedule_context=context, schedule_close=pending)
            save(run / 'session.json', session, state)
        plan = pending['plan']
        plan_path = save(run / 'schedule-plan.json', plan, state)
        run = plan_path.parent
        if replan or schedule_snapshot is None and not schedule_applied:
            return {**result, 'status': 'schedule_pending', 'search_status': result['status'],
                    'run': str(run), 'plan': plan, 'plan_path': str(plan_path),
                    'next': 'Save the plan, update the same task, then close with --schedule-applied. Use --schedule-snapshot for an uncertain result.'}
        if schedule_snapshot is not None:
            result['schedule_receipt'] = verify_application(plan, schedule_snapshot, saved_intent)
        else:
            result['schedule_receipt'] = {'status':'schedule_verified', 'automation_id':plan['automation_id'],
                                          'plan_id':plan['plan_id'], 'next_retry_at':plan['next_retry_at']}
        session['schedule_receipt'] = result['schedule_receipt']
        save(run / 'session.json', session, state)
    else:
        need(schedule_snapshot is None and saved_intent is None and not replan, 'schedule_context_required')
        if status == 'identity_ambiguous':
            negative_outcome(status, [], conflict_evidence)
    result['cleanup'] = cleanup(repo, run=run)
    return result


def parser():
    from watch_v3.cli import quality_args, client_args
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state', type=Path, default=DEFAULT_STATE)
    sub = p.add_subparsers(dest='command', required=True)
    start_parser = sub.add_parser('start')
    start_parser.add_argument('--track-id'); start_parser.add_argument('--title')
    start_parser.add_argument('--query', action='append'); start_parser.add_argument('--pages', type=int, default=2)
    start_parser.add_argument('--intent', choices=['latest_regular', 'specific_episode', 'next_tracked', 'season', 'movie'], default='next_tracked')
    start_parser.add_argument('--episode', type=int)
    start_parser.add_argument('--episodes', nargs='+', type=int, help='Check multiple specific episodes in one read-only search')
    start_parser.add_argument('--full-output', action='store_true', help='Use the legacy verbose evidence format for the run')
    start_parser.add_argument('--schedule-context', type=Path)
    start_parser.add_argument('--enqueue-qbittorrent', action='store_true', help='Check existing pending downloads before searching')
    scope_group = start_parser.add_mutually_exclusive_group()
    scope_group.add_argument('--scope', type=Path)
    scope_group.add_argument('--scope-stdin', action='store_true')
    quality_args(start_parser); client_args(start_parser)
    c = sub.add_parser('collect'); c.add_argument('--run', type=Path, required=True)
    c.add_argument('--query', required=True, action='append'); c.add_argument('--pages', type=int, default=2)
    d = sub.add_parser('details'); d.add_argument('--run', type=Path, required=True)
    d.add_argument('--ids', nargs='+', required=True)
    v = sub.add_parser('view'); v.add_argument('--run', type=Path, required=True)
    f = sub.add_parser('finish'); f.add_argument('--run', type=Path, required=True)
    f.add_argument('--enqueue-qbittorrent', action='store_true')
    f.add_argument('--legal-ok', action='store_true')
    client_args(f)
    c = sub.add_parser('close'); c.add_argument('--run', type=Path, required=True)
    c.add_argument('--status', choices=[*SEARCH_OUTCOMES, 'identity_ambiguous', 'search_incomplete', 'approval_refused'], required=True)
    c.add_argument('--reason', required=True)
    c.add_argument('--schedule-context', type=Path)
    c.add_argument('--interactive', action='store_true')
    c.add_argument('--conflict-evidence', type=Path)
    c.add_argument('--schedule-applied', action='store_true', help='Host confirmed the edit to this task')
    c.add_argument('--schedule-snapshot', type=Path)
    c.add_argument('--saved-intent', type=Path)
    c.add_argument('--replan', action='store_true')
    return p


def execute(args, *, binding=None, client=None):
    if args.command == 'start':
        return start(args.state, track_id=args.track_id, title=args.title, query=args.query,
                     pages=args.pages, intent=args.intent, episode=args.episode, policy=policy_from_args(args),
                     compact=not args.full_output, episodes=args.episodes,
                     scope=json.load(sys.stdin) if args.scope_stdin else read(args.scope) if args.scope else None,
                     binding=binding, client=client, delivery_args=args,
                     schedule_context=(json.load(sys.stdin) if str(args.schedule_context) == '-' else
                                       read(args.schedule_context) if args.schedule_context else None))
    if args.command == 'collect':
        return collect(args.state, args.run, query=args.query, pages=args.pages, binding=binding, client=client)
    if args.command == 'details':
        return details(args.state, args.run, args.ids, binding=binding, client=client)
    if args.command == 'view':
        return view(args.state, args.run, binding=binding)
    if args.command == 'close':
        return close(args.state, args.run, args.status, args.reason, binding=binding,
                     schedule_context=read(args.schedule_context) if args.schedule_context else None,
                     interactive=args.interactive, replan=args.replan, schedule_applied=args.schedule_applied,
                     conflict_evidence=read(args.conflict_evidence) if args.conflict_evidence else None,
                     schedule_snapshot=read(args.schedule_snapshot) if args.schedule_snapshot else None,
                     saved_intent=read(args.saved_intent) if args.saved_intent else None)
    need(not args.enqueue_qbittorrent or args.legal_ok, 'delivery_authorization_required')
    return finish(args.state, args.run, json.load(sys.stdin), binding=binding, client=client,
                  enqueue=args.enqueue_qbittorrent, delivery_args=args)


def run(argv=None, *, binding=None):
    args = parser().parse_args(argv)
    try:
        result = execute(args, binding=binding)
    except WorkflowError as error:
        result = {'status': 'review_required', **error.as_dict()}
    except (OSError, ValueError) as error:
        code = str(error)
        result = {'status': 'search_failed', 'error': code if re.fullmatch(r'[a-z][a-z0-9_]{0,79}', code) else type(error).__name__}
        if isinstance(error, WorkspaceUnavailable):
            result.update(stage='workspace', scheduled_outcome='workspace_unavailable')
        elif isinstance(error, PermissionError):
            result.update(error='runtime_access_unavailable', path=error.filename)
            if args.command in {'start', 'collect', 'details', 'view', 'close'}:
                result.update(scheduled_outcome='runtime_access_unavailable',
                              next_action='resume_in_authorized_context_or_plan_bounded_retry')
            else:
                result['next_action'] = 'inspect_saved_operation_and_schedule_before_retry'
    print(json.dumps(result, ensure_ascii=False, separators=(',', ':')))
    if result.get('schedule_receipt'):
        return 0
    return 6 if result['status'] in {'search_failed', 'review_required', 'search_incomplete', 'coverage_incomplete',
                                    'schedule_context_required', 'schedule_pending'} else 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(run())
