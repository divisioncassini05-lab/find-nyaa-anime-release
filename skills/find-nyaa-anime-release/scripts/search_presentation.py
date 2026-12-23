"""Bound transport output without interpreting or dropping evidence."""
from __future__ import annotations

import copy
import json
import re
from collections import Counter
from itertools import groupby

# Below the host's stdout and formatted-result limits, with room for context.
OUTPUT_BYTES = 24000


def encoded_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))


def description_blocks(text):
    """Contiguous exact spans, including whitespace; concatenation is lossless."""
    return [text[i:i + 3000] for i in range(0, len(text), 3000)] or ['']


def compact_duplicates(pages, previous=()):
    """Only byte-equivalent displayed rows collapse; changed title/metadata stays."""
    seen = {json.dumps(row, ensure_ascii=False, separators=(',', ':'))
            for page in previous for row in page['values']}
    for page in pages:
        rows = page['values']
        page['values'], page['repeated_ids'] = [], []
        for row in rows:
            signature = json.dumps(row, ensure_ascii=False, separators=(',', ':'))
            if signature in seen:
                page['repeated_ids'].append(row[0])
            else:
                page['values'].append(row)
                seen.add(signature)
    return pages


def split_item(item, fields, budget):
    header = {key: value for key, value in item.items() if key not in fields}
    current = {**header, **{key: [] for key in fields}}
    for field in fields:
        for value in item.get(field, []):
            current[field].append(value)
            if encoded_size(current) <= budget:
                continue
            current[field].pop()
            if any(current[key] for key in fields):
                yield current
                current = {**header, 'continued': True, **{key: [] for key in fields}}
            current[field].append(value)
            if encoded_size(current) > budget:
                raise ValueError('evidence_item_exceeds_transport_budget')
    yield current


def response_parts(response, budget=OUTPUT_BYTES):
    key = 'listings' if 'listings' in response else 'candidates'
    fields = ('values', 'repeated_ids') if key == 'listings' else ('description', 'files')
    base = {name: value for name, value in response.items() if name != key}
    current = {**copy.deepcopy(base), key: []}
    room = budget - encoded_size(current) - 512
    if room <= 0:
        raise ValueError('search_metadata_exceeds_transport_budget')
    for item in response[key]:
        for part in split_item(item, fields, room):
            current[key].append(part)
            if encoded_size(current) <= budget:
                continue
            current[key].pop()
            yield current
            current = {**copy.deepcopy(base), key: [part]}
    yield current


_LOCAL_MINUTE = re.compile(r'(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)([+-]\d\d:\d\d)')
_HINTS = {'below_estimate': 'low', 'within_estimate': 'in', 'above_estimate': 'high', 'unknown': '?'}


def _listing_view(pages):
    """Factor out common schema and timezone only after comparing full source rows."""
    columns = ['id', 'title', 'size', 'published', 'seeders', 'leechers', 'downloads', 'hint']
    matches = [_LOCAL_MINUTE.fullmatch(str(row[3])) for page in pages for row in page['values']]
    offsets = {match[6] for match in matches if match}
    compact_time = len(offsets) == 1 and all(matches)
    dates = iter(matches)
    if compact_time:
        columns[3] = 'YYYYMMDDhhmm' + offsets.pop()
    output = []
    for page in pages:
        header = {k: page[k] for k in ('query', 'page', 'rows', 'later_pages')}
        # IDs, order and query provenance are always in the original listing-N.json.
        header['repeated_rows'] = len(page['repeated_ids'])
        values = []
        for row in page['values']:
            value = row.copy()
            if compact_time:
                value[3] = ''.join(next(dates).groups()[:5])
            value[-1] = _HINTS[row[-1]]
            values.append(value)
        output.append({**header, 'values': values})
    if not any(page['values'] for page in pages):
        return {'listings': output}
    return {'columns': columns, 'size_hint_basis': pages[0]['size_hint_basis'], 'listings': output}


def _pack_listings(response, budget):
    """Fill remaining space with whole rows, never splitting a title between calls."""
    base = {k: v for k, v in response.items() if k != 'listings'}
    limit = budget - 512  # status, next instruction and run relocation
    current = {**base, 'listings': []}
    used = encoded_size(current)
    if used > limit:
        raise ValueError('search_metadata_exceeds_transport_budget')
    for page in response['listings']:
        header = {**page, 'values': []}
        first = encoded_size(page['values'][0]) if page['values'] else 0
        if current['listings'] and used + 1 + encoded_size(header) + first > limit:
            yield current
            current = {**base, 'listings': []}
            used = encoded_size(current)
        used += encoded_size(header) + bool(current['listings'])
        if used > limit:
            raise ValueError('search_metadata_exceeds_transport_budget')
        current['listings'].append(header)
        for row in page['values']:
            cost = encoded_size(row)
            if used + cost + bool(header['values']) > limit:
                if not header['values']:
                    raise ValueError('evidence_item_exceeds_transport_budget')
                yield current
                header = {**header, 'continued': True, 'values': []}
                current = {**base, 'listings': [header]}
                used = encoded_size(current)
                if used + cost > limit:
                    raise ValueError('evidence_item_exceeds_transport_budget')
            used += cost + bool(header['values'])
            header['values'].append(row)
    yield current


def _share_text(part):
    """Intern only identical, contiguous lines. All references are local to this view."""
    spans = [text for item in part['candidates'] for _, text in item['description']]
    if len(spans) < 2:
        return part
    lines = [text.splitlines(keepends=True) for text in spans]
    frequency = Counter(line for block in lines for line in block)
    chunks = [[''.join(group) for _, group in groupby(block, lambda s: frequency[s] > 1)]
              for block in lines]
    repeated = Counter(s for block in chunks for s in block if len(s) >= 48)
    shared = {s: i for i, s in enumerate(s for s, count in repeated.items() if count > 1)}
    if not shared:
        return part

    def encode(text, block):
        if not any(s in shared for s in block):
            return text
        return [shared.get(s, s) for s in block]
    blocks = iter(chunks)
    result = {**part, 'shared_text': list(shared),
              'candidates': [{**item, 'description': [[ref, encode(text, next(blocks))]
                              for ref, text in item['description']]} for item in part['candidates']]}
    result['description_columns'] = ['ref', 'text or parts (integers index this shared_text from 0)']
    return result if encoded_size(result) < encoded_size(part) else part


def compact_parts(response, budget=OUTPUT_BYTES):
    """Lossless title/file/description view. Full reports and validation stay independent."""
    if 'listings' in response:
        base = {k: v for k, v in response.items() if k != 'listings'}
        base.update(_listing_view(response['listings']))
        base['next'] = 'Read all titles. Exact repeats counted. Check later_pages before concluding. Batch details.'
        yield from _pack_listings(base, budget)
        return
    base = {k: v for k, v in response.items() if k != 'candidates'}
    headers = ('title_ref', 'description_columns', 'file_columns')
    if response['candidates']:
        base.update({key: response['candidates'][0][key] for key in headers})
    base['next'] = 'Read details. Use local title/dN/fN refs. Keep unknown subtitles unknown.'
    base['candidates'] = [{k: v for k, v in item.items() if k not in headers}
                          for item in response['candidates']]
    for part in response_parts(base, budget):
        yield _share_text(part)


def compact_receipt(result, decision, review):
    """Only after validation, echo the already read references instead of their full text."""
    if result.get('eligibility') != 'passed':
        return result
    answer = dict(result)
    selected = result.get('selected') or {}
    selection = decision.get('selection') or {}
    quotes = selected.get('subtitle_evidence')
    if (quotes and selection.get('subtitle_refs') and not selection.get('subtitle_quotes')
            and quotes == review['selection'].get('subtitle_quotes')):
        item = {k: v for k, v in selected.items() if k != 'subtitle_evidence'}
        item.update(subtitle_refs=selection['subtitle_refs'], subtitle_evidence_count=len(quotes))
        answer['selected'] = item
    comparison = decision.get('quality_comparison')
    if (comparison and (comparison.get('selected_refs') or any(
            entry.get('refs') for entry in comparison.get('alternatives', [])))
            and result.get('quality_comparison') == review['quality_comparison']
            and encoded_size(comparison) < encoded_size(result['quality_comparison'])):
        # This is the same comparison before expand_refs added the source quotations.
        answer['quality_comparison'] = comparison
    return answer
