"""A temporary evidence directory belongs to one run."""
import hashlib
import tempfile
import shutil
import json
from pathlib import Path
from runtime_paths import DEFAULT_STATE
from anime_release.storage import atomic_json


def roots(state=DEFAULT_STATE):
    state = Path(state).resolve()
    key = hashlib.sha256(str(state).casefold().encode()).hexdigest()[:16]
    return state.parent / '.cache' / 'evidence', Path(tempfile.gettempdir()).resolve() / ('nyaa-evidence-' + key)


def managed_roots(state):
    primary, temporary = roots(state)
    return primary, temporary, primary.with_name('evidence-fallback')


def owned_run(path, state):
    path = Path(path).absolute()
    if path != path.resolve() or path.parent not in managed_roots(state):
        return False
    marker = path / '.run.json'
    try:
        return not marker.is_symlink() and json.loads(marker.read_text(encoding='utf-8-sig')) == {
            'kind': 'watch-evidence-run', 'state': str(Path(state).resolve())}
    except (OSError, ValueError):
        return False


class WorkspaceUnavailable(PermissionError):
    """Neither cache nor system temporary storage was writable."""


def root(state=DEFAULT_STATE):
    return roots(state)[0]


def new_workspace(state=DEFAULT_STATE, *, temporary=False):
    locations = roots(state)
    for base in locations[1:] if temporary else locations:
        folder = None
        try:
            if base.resolve() != base:
                continue
            base.mkdir(parents=True, exist_ok=True)
            folder = Path(tempfile.mkdtemp(prefix='run-', dir=base))
            atomic_json(folder / '.run.json', {'kind':'watch-evidence-run', 'state':str(Path(state).resolve())})
            return folder
        except OSError:
            if folder:
                shutil.rmtree(folder, ignore_errors=True)
    raise WorkspaceUnavailable('evidence workspace unavailable')


def output_path(path, state=DEFAULT_STATE):
    path = Path(path).expanduser()
    if not path.is_absolute() or path.resolve().parent == Path(DEFAULT_STATE).resolve().parent.parent:
        # A bare output name is a scratch artifact, never a file in Download.
        if '..' in path.parts:
            raise ValueError('evidence_output_parent_traversal')
        for base in roots(state):
            folder = base / 'scratch' / 'outputs'
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError:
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
        for base in managed_roots(state):
            candidates.extend((base / 'scratch').glob('*/' + path.name))
        if len(candidates) == 1:
            return candidates[0].resolve()
        if len(candidates) > 1:
            raise ValueError('ambiguous_artifact_path_use_returned_output_path')
    return path.resolve()


def current_run(folder, state):
    folder = Path(folder).absolute()
    cache, temporary, legacy = managed_roots(state)
    relocated = temporary / folder.name
    if folder.parent in (cache, legacy) and owned_run(relocated, state):
        return relocated
    return folder


def write_evidence(path, value, state=DEFAULT_STATE):
    path = Path(path).absolute()
    cache, temporary, legacy = managed_roots(state)
    path = current_run(path.parent, state) / path.name
    try:
        atomic_json(path, value)
        return path
    except OSError:
        if path.parent.parent == temporary and owned_run(path.parent, state):
            raise WorkspaceUnavailable('system temporary directory unavailable')
        if path.parent == cache / 'scratch' / 'outputs':
            target = temporary / 'scratch' / 'outputs' / path.name
            atomic_json(target, value)
            return target
        if path.parent.parent not in (cache, legacy) or not owned_run(path.parent, state):
            raise
    # Stage a copy before switching reported paths. Old paths remain usable on re-entry.
    staging = new_workspace(state, temporary=True)
    destination = temporary / path.parent.name
    try:
        for source in path.parent.glob('*.json'):
            if source.name != '.run.json' and source.is_file() and not source.is_symlink():
                shutil.copyfile(source, staging / source.name)
        atomic_json(staging / path.name, value)
        staging.rename(destination)
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise WorkspaceUnavailable('system temporary directory unavailable') from exc
    return destination / path.name


def register(path, state=DEFAULT_STATE):
    """Compatibility for old callers. Evidence is owned as a directory."""


def cleanup(repo, *, review=None, run=None, expired=False, purge_tracks=None):
    folders = set()
    if run or review:
        folder = Path(run).absolute() if run else Path(review).resolve().parent
        active = current_run(folder, repo.path)
        if owned_run(active, repo.path):
            folders.add(active)
        elif run and folder.exists():
            raise ValueError('cleanup_requires_owned_run')
    for track_id in purge_tracks or ():
        show = repo.find(track_id=track_id) or {}
        paths = [op.get('review_path') for op in show.get('operations', {}).values()]
        paths.append((show.get('broadcast', {}).get('completion') or {}).get('completion_report'))
        paths.extend((action.get('receipt') or {}).get('cleanup_receipt_path') for action in show.get('outbox', []))
        for path in filter(None, paths):
            folder = current_run(Path(path).resolve().parent, repo.path)
            if owned_run(folder, repo.path):
                folders.add(folder)
    deleted = retained = 0
    for folder in folders:
        try:
            session = folder / 'session.json'
            data = json.loads(session.read_text(encoding='utf-8-sig')) if session.is_file() else {}
            if data.get('schedule_close') and not data.get('schedule_receipt'):
                retained += 1
                continue
            manifest = Path(review) if review else folder / 'review.json'
            if manifest.is_file() and not data.get('track_id'):
                data = json.loads(manifest.read_text(encoding='utf-8-sig'))
            if data.get('track_id'):
                show = repo.find(track_id=data['track_id']) or {}
                if any(not op.get('committed') and op.get('review_path') and
                       Path(op['review_path']).resolve().parent == folder for op in show.get('operations', {}).values()):
                    retained += 1
                    continue
            count = sum(1 for p in folder.iterdir() if not p.name.startswith('.'))
            shutil.rmtree(folder)
            primary, temporary, legacy = managed_roots(repo.path)
            if folder.parent == temporary:
                for base in (primary, legacy):
                    previous = base / folder.name
                    if owned_run(previous, repo.path):
                        shutil.rmtree(previous, ignore_errors=True)
            deleted += count
        except (OSError, ValueError):
            retained += 1
    return {'deleted': deleted, 'retained': retained, 'retained_owned': retained if purge_tracks else 0}
