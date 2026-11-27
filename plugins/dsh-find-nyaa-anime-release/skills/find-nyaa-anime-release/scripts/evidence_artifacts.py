"""Owned temporary evidence: bounded output paths and reference-aware cleanup.

Only indexed files below the evidence root can ever be removed. State, receipts,
external input files and artifacts referenced by uncommitted operations are excluded.
"""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import json
import uuid
import time
from contextlib import ExitStack
from runtime_paths import DEFAULT_STATE
from anime_release.storage import atomic_json, file_lock


def roots(state=DEFAULT_STATE):
    """Return the preferred and fallback managed evidence roots.

    Some Windows-managed workspaces keep an existing ``evidence`` directory
    readable but deny creation of new children below it.  Keep that directory
    for legacy runs and use a sibling for new runs when necessary.
    """
    cache = Path(state).resolve().parent / '.cache'
    paths = (cache / 'evidence', cache / 'evidence-fallback')
    if any(path.resolve() != path for path in paths):
        raise ValueError('managed_evidence_root_redirected')
    return paths


class WorkspaceUnavailable(PermissionError):
    """Both managed locations rejected a new run before discovery."""


def root(state=DEFAULT_STATE):
    return roots(state)[0]


def _inside(path, base):
    return path != base and path.is_relative_to(base)


def new_workspace(state=DEFAULT_STATE):
    for base in roots(state):
        path = base / (datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:12])
        created = False
        try:
            path.mkdir(parents=True, exist_ok=False)
            created = True
            # Later registration uses this same lock. Check it before doing any retrieval.
            with file_lock(base / '.artifacts.lock'):
                atomic_json(path / '.run.json', {'kind':'watch-evidence-run', 'state':str(Path(state).resolve())})
            return path
        except PermissionError as exc:
            last_error = exc
            if created:
                try:
                    path.rmdir()  # Only an empty directory created by this attempt.
                except OSError:
                    pass
    raise WorkspaceUnavailable('managed evidence workspace unavailable') from last_error


def output_path(path, state=DEFAULT_STATE):
    path = Path(path).expanduser()
    if not path.is_absolute() or path.resolve().parent == Path(DEFAULT_STATE).resolve().parent.parent:
        # A bare output name is a scratch artifact, never a file in Download.
        if '..' in path.parts:
            raise ValueError('evidence_output_parent_traversal')
        for base in roots(state):
            folder = base / 'scratch' / datetime.now().strftime('%Y%m%d')
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except PermissionError:
                if base == roots(state)[-1]:
                    raise
                continue
            return folder / path.name
    return path.resolve()


def input_path(path, state=DEFAULT_STATE):
    path = Path(path).expanduser()
    if path.is_file():
        return path.resolve()
    # Compatibility for callers using the same bare name after output redirection.
    if not path.is_absolute() or path.parent.resolve() == Path(DEFAULT_STATE).resolve().parent.parent:
        candidates = []
        for base in roots(state):
            candidates.extend((base / 'scratch').glob('*/' + path.name))
        if len(candidates) == 1:
            return candidates[0].resolve()
        if len(candidates) > 1:
            raise ValueError('ambiguous_artifact_path_use_returned_output_path')
    return path.resolve()


def _owner(path, state):
    path = path.resolve()
    for base in roots(state):
        base = base.resolve()
        if not _inside(path, base):
            continue
        for parent in path.parents:
            if parent == base:
                break
            if (parent / '.run.json').is_file():
                return parent
        return path.parent
    return None


def register(path, state=DEFAULT_STATE):
    path = Path(path).resolve()
    owner = _owner(path, state)
    if owner is None:
        return
    owner_base = next(base for base in roots(state) if _inside(path, base))
    with file_lock(owner_base / '.artifacts.lock'):
        index = owner / '.artifacts.json'
        data = json.loads(index.read_text(encoding='utf-8')) if index.exists() else {'files':[]}
        relative = str(path.relative_to(owner))
        if relative not in data['files']:
            data['files'].append(relative)
        atomic_json(index, data)


def _paths(value, base):
    found = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {'review_path','detail_report','torrent_path','completion_report','cleanup_receipt_path'} and isinstance(item,str):
                p = Path(item)
                found.add((p if p.is_absolute() else base / p).resolve())
            elif key == 'listing_reports' and isinstance(item,list):
                for text in item:
                    if isinstance(text,str):
                        p = Path(text); found.add((p if p.is_absolute() else base / p).resolve())
            else:
                found.update(_paths(item,base))
    elif isinstance(value,list):
        for item in value:
            found.update(_paths(item,base))
    return found


def cleanup(repo, *, review=None, run=None, expired=False, purge_tracks=None):
    bases = [base.resolve() for base in roots(repo.path) if base.is_dir()]
    if run or review:
        target = Path(run).resolve() if run else input_path(review, repo.path)
        scoped = [base for base in bases if _inside(target, base)]
        if scoped:
            bases = scoped
    if not bases:
        return {'deleted':0, 'retained':0}
    deleted = retained = retained_owned = 0
    # State lock prevents preparing a delivery while its inputs are being removed.
    with file_lock(repo.path.with_suffix(repo.path.suffix + '.lock')), ExitStack() as locks:
        for base in bases:
            locks.enter_context(file_lock(base / '.artifacts.lock'))
        state = repo.read()
        protected = set()
        purge_tracks = set(purge_tracks or ())
        owned_refs, other_refs = set(), set()
        for show in state['shows']:
            refs = set()
            for base in bases:
                refs.update(_paths(show, base))
            (owned_refs if show['track_id'] in purge_tracks else other_refs).update(refs)
        if purge_tracks:
            # Completed operations belonging to other tracks may share a run.
            protected.update(other_refs)
        pending_without_paths = False
        for show in state['shows']:
            for operation in show.get('operations',{}).values():
                if not operation.get('committed'):
                    refs = set()
                    for base in bases:
                        refs.update(_paths(operation, base))
                    protected.update(refs)
                    pending_without_paths |= not bool(refs)
        if pending_without_paths:
            return {'deleted':0, 'retained':'pending_operation_without_paths',
                    'retained_owned': bool(owned_refs)}
        targets = set()
        targets.update(owned_refs)
        exclusive_runs = set()
        for path in owned_refs:
            run_owner = _owner(path, repo.path)
            if (run_owner and (run_owner / '.run.json').is_file()
                    and not any(_inside(p, run_owner) for p in other_refs)):
                exclusive_runs.add(run_owner)
        owner = None
        if review:
            review = input_path(review,repo.path)
            if review.is_file():
                targets.add(review)
                targets.update(_paths(json.loads(review.read_text(encoding='utf-8-sig')), review.parent))
                owner = _owner(review,repo.path)
                if owner and not (owner / '.run.json').is_file():
                    owner = None  # shared scratch directory: delete only review dependencies
        if run:
            owner = Path(run).resolve()
            if not any(_inside(owner, base) for base in bases) or not (owner / '.run.json').is_file():
                raise ValueError('cleanup_requires_owned_run')
        for base in bases:
            for index in list(base.rglob('.artifacts.json')):
                if index.is_symlink() or not _inside(index.resolve(),base):
                    continue
                data = json.loads(index.read_text(encoding='utf-8'))
                session_path = index.parent / 'session.json'
                if 'session.json' in data['files'] and session_path.is_file() and not session_path.is_symlink():
                    try:
                        session = json.loads(session_path.read_text(encoding='utf-8-sig'))
                        pending = session.get('schedule_close') if isinstance(session, dict) else None
                        awaiting_schedule = pending and not session.get('schedule_receipt') and (
                            datetime.now(timezone.utc) < datetime.fromisoformat(pending['plan']['window_end']))
                    except (OSError, ValueError, KeyError, TypeError):
                        awaiting_schedule = True  # Keep this run available for repair.
                    if awaiting_schedule:
                        retained += len(data['files'])
                        retained_owned += int(bool(purge_tracks and index.parent in exclusive_runs))
                        continue
                remaining = []
                for name in data['files']:
                    lexical = index.parent / name
                    path = lexical.resolve()
                    if lexical.is_symlink() or not _inside(path,index.parent.resolve()) or not _inside(path,base):
                        remaining.append(name); retained += 1; continue
                    if not path.exists():
                        continue
                    requested = (path in targets or owner is not None and _inside(path,owner)
                                 or any(_inside(path, folder) for folder in exclusive_runs))
                    stale = expired and time.time() - path.stat().st_mtime > 48 * 3600
                    if path in protected or not (requested or stale):
                        retained_owned += bool(purge_tracks and requested)
                        remaining.append(name); retained += 1; continue
                    # Leave everything in a run alone when another operation needs it.
                    run_owner = _owner(path,repo.path)
                    if run_owner and (run_owner / '.run.json').is_file() and any(_inside(p,run_owner) for p in protected):
                        retained_owned += bool(purge_tracks and requested)
                        remaining.append(name); retained += 1; continue
                    path.unlink()
                    deleted += 1
                if remaining:
                    if remaining != data['files']:
                        atomic_json(index, {'files':remaining})
                else:
                    index.unlink()
                    marker = index.parent / '.run.json'
                    if marker.is_file() and set(index.parent.iterdir()) == {marker}:
                        marker.unlink()
                    if not any(index.parent.iterdir()):
                        index.parent.rmdir()
            # A no-results run may have created a directory but no evidence files.
            for marker in list(base.glob('*/.run.json')):
                folder = marker.parent.resolve()
                if marker.is_symlink() or not _inside(folder,base):
                    continue
                ended = owner == folder or folder in exclusive_runs
                stale = expired and time.time() - marker.stat().st_mtime > 48 * 3600
                if (ended or stale) and set(folder.iterdir()) == {marker}:
                    marker.unlink()
                    folder.rmdir()
    return {'deleted':deleted, 'retained':retained, 'retained_owned':retained_owned}


def collect_expired(state=DEFAULT_STATE):
    from watch_v3.store import StateRepository
    try:
        return cleanup(StateRepository(state), expired=True)
    except (OSError,ValueError,KeyError,RuntimeError):
        # Artifact housekeeping must never turn accepted delivery into a failure.
        return {'status':'cleanup_pending'}
