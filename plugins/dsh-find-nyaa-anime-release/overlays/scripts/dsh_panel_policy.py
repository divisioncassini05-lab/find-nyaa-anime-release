"""Native panel ownership and its manual cloud-write policy."""
import json
from pathlib import Path


def owns_track(state_path, track_id):
    path = Path(state_path).with_suffix('.plans.json')
    if not path.exists():
        return False
    raw = path.read_text(encoding='utf-8-sig')
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError('invalid_panel_plans')
    data = json.loads(raw)
    if data.get('version') != 1 or not isinstance(data.get('plans'), list):
        raise ValueError('invalid_panel_plans')
    return any(p.get('trackId') == track_id for p in data['plans'])


def retain_tracks(state_path, track_ids):
    return any(owns_track(state_path, track_id) for track_id in track_ids)

def review_policy(plan, fallback=False):
    from quality_review import policy_from_args
    from types import SimpleNamespace
    tier = plan.get('tier', 'browse')
    if fallback and plan.get('allowDowngrade'):
        tier = {'premium':'watch', 'watch':'browse'}.get(tier, tier)
    subtitle = plan.get('subtitle') or ('required' if plan.get('requireZh') else 'any')
    return policy_from_args(SimpleNamespace(tier=tier, require_zh=subtitle == 'required' or subtitle == 'prefer' and not fallback,
            want_zh=subtitle == 'prefer', allow_upward_compatibility=bool(plan.get('allowUpward'))))


def sync_mode(state):
    path = Path(state).with_suffix('.workbench.json')
    return json.loads(path.read_text(encoding='utf-8-sig')).get('syncMode','checkin') if path.exists() else 'checkin'


def release_facts(detail, review, report):
    import re
    from search_nyaa_releases import detect_chinese_in_detail
    release = detail.get('release') or report.get('selected') or {}
    title = release.get('title') or ''
    quotes = (review or {}).get('selection', {}).get('subtitle_quotes') or release.get('subtitle_evidence') or []
    def field(pattern):
        match = re.search(pattern, title, re.I)
        return match.group(1) if match else None
    chinese = bool(quotes and detect_chinese_in_detail('\n'.join(quotes))[0])
    return dict(title=title, size=release.get('size'), group=field(r'^\[([^\]]{1,80})\]'),
                quality=field(r'(2160p|1080[pi]|720p|480p|\d{3,4}[x×]\d{3,4})'),
                source=field(r'(WEB[- .]?DL|WEBRip|Blu[- ]?ray|BDRip|BDMV|HDTV|DVD|Remux)'),
                subtitle='中文字幕已核验' if chinese else '未核实中文字幕',
                subtitleFallback=bool(report.get('quality_policy',{}).get('want_zh') and not chinese))
