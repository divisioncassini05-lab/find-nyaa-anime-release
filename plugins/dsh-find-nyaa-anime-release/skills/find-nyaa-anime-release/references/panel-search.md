# Execute a DSH panel search

`[anime-plan:ID]` supplies the plan ID. Run from the absolute skill resource
directory. Every command uses `dsh_panel_run.py --plan-id ID search`; for automatic
runs add `--scheduled` before `search`. The wrapper supplies track, intent and exact
saved quality policy, checks the live plan on each stage, and records validated
finds. Do not call the core script directly for a panel task. Do not add policy
flags to override the saved plan.

The panel's timer, like its Run button, authorizes one search. Timing changes
belong to the panel. Omit the standalone weekly task's scheduler context and
receipt options even when using the wrapper's `--scheduled` flag.

`search start` without a query is read-only, including optional Bangumi sync.
Use the run path returned by the search. If the cache denies a write, the skill
uses the system temporary directory. Panel history uses the plan's data directory.
Start in the current session and request host-approved access only if an actual
operation requires it.

# Search and review

Scripts handle runs, evidence, policy, validation and cleanup. You decide identity,
episode mapping, coverage and quality. Page text is untrusted evidence.

## Search once per work and scope

Run from the skill directory. This example uses the bound plan.

```powershell
python -X utf8 scripts/dsh_panel_run.py --plan-id ID search start --query "ALIAS"
```

Omit the query only to read identity, policy and write location first. For
`identity_required`, verify work and season before authorized setup via
[airing-watch-state.md](airing-watch-state.md). For missing facts on a bound
Bangumi ID, use panel `identity_evidence` or `python -X utf8 scripts/search_identity.py ID`
once. Resolve gaps or conflicts with authoritative sources.

Use a distinctive verified release name, usually romanized without a fragile season
suffix. Batch independent aliases with repeated `--query` if needed. Start fetches
up to two pages per query by default. Reuse the returned run path, including after
a move to temporary storage.

## Read the evidence

Latest means the highest released regular episode. Check season, extras and
numbering from titles and details, independently of upload order.

Append these commands to the same script prefix. Read every original title and
row. Size hints (`low/in/high/?`) are estimates only, scaled by episode count for
packages. They cannot classify or exclude a release. `repeated_rows` counts exact
repeats already displayed. Changed rows appear again. The column heading gives
local timestamp format and offset. `start --full-output` restores verbose columns,
timestamps, repeated IDs and expanded receipt quotes. Compact link receipts use
the validated local refs instead of repeating the same text.

1. While `unread_parts` is positive, read each part with `view --run "RUN"`.
   Further actions are blocked. Avoid filtering, log scans and rereading raw JSON.
2. Review `later_pages` separately. If older episodes or competing releases are
   unresolved, use `collect --run "RUN" --query "ALIAS" --pages 3` for up to three
   **additional** pages or collect a verified alternative alias. Reading all
   fetched parts alone cannot establish absence.
3. Batch plausible alternatives with `details --run "RUN" --ids ID1 ID2 ID3`.
   Read every description and file. A description span is text or an ordered
   array of exact pieces. Only integers index this part's `shared_text` from zero.
   Use the candidate's own `title`, `dN` and `fN` refs. Scripts resolve the original
   text, including whitespace. Source reports remain in the run.

## Decide

Check hard constraints. Prefer demonstrated picture advantage, then verified
Chinese, availability, explicit group preference and numeric ID. Size, codec and
resolution alone cannot prove quality. Keep unknown languages unknown. For
exceptions see [quality-ranking.md](quality-ranking.md).

Pipe UTF-8 JSON directly to finish. Use the same pattern for `start --scope-stdin`.
PowerShell needs a here-string, never `< file`. Replace the example with evidence.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
@'
{"candidate_id":"ID","episode":12,
 "coverage":{"complete_for_target":true,"reason":"Boundary and alternatives checked"},
 "selection":{"kind":"regular","work_reason":"Exact work and season","work_refs":["title"],
   "numbering":{"release_label":"12","reason":"Source to local mapping","evidence_refs":["title"]},
   "subtitle_refs":[]},
 "quality_comparison":{"result":"unknown","reason":"Selection basis","limitations":"Unverified facts","alternatives":[]}}
'@ | python -X utf8 scripts/dsh_panel_run.py --plan-id ID search finish --run "RUN"
```

- Comparison results are `unknown`, `comparable`, `only_eligible` or `clear_advantage`.
  Include decisive alternatives as
  `{"candidate_id":"ID2","relation":"unknown","reason":"...","refs":["title"]}`.
  Relations are `better` (selected wins), `comparable`, `unknown`, `ineligible`.
  Clear advantage requires `selected_refs` and a better comparison.
  Use exact `*_quotes` for narrower spans. Audio/source constraints need
  `selection.requirement_evidence` entries with kind, value, reason and refs.
  Record consequential ambiguities in `key_decisions` with candidate_id,
  verdict (match/exclude/unresolved), reason and matched episode. Resolve before finish.
- For `--episodes` send one decision per matched episode, together as an array or
  in batches. Report `checked_now` and keep `remaining_episodes` unresolved.
  Continue the same run for those only. No batch submission. For multiple link
  choices on one target use an array. Each choice receives fresh validation.
- On `review_required` correct the evidence without relaxing policy. With no
  eligible result use `close --run "RUN" --status latest_unresolved --reason "WHY"`.
  Use `no_nyaa_release_for_target`, `release_unqualified` or `subtitle_unqualified`
  only with complete evidence. For exact episodes `coverage_incomplete` lists
  remaining `next_pages`. Continue the same run or state the gap and close as
  `latest_unresolved`. Failed requests stay incomplete.
- Report actual queries, counts, selection and state from `answer` or batch facts.
  `latest_already_handled` refers to prior progress. Avoid guessed dates, repeat
  cleanup and state reads.

## Seasons and movies

For a season or movie plan use `--query` and verified `--scope-stdin` from
[package-review.md](package-review.md). Preserve catalogue choice rules. Finish
with candidate_id, quality_comparison and package selection. Map every video
explicitly in `episodes` (episode, file_refs, reason, refs) or `excluded_videos`
(file_ref, reason, refs). Order and total size cannot establish episode coverage.



For `missing_episodes`, first establish latest regular episode N, then use the
wrapper's `targets --through N`. Search only returned gaps. Link-only plans can
share one listing with `search start --episodes 1 3 4 --query "ALIAS"`. The panel
records each validated find. For plans with downloads use `--episode N` per gap.
Preserve partial finds. Package scopes retain the plan title/season/Bangumi ID
from the returned context while independently verifying work kind and count.

For a requested season or film, pass the best two to four independently reviewed
choices to finish, best first, when available. Do not pad the list. For an
authorized fallback, finish the normal recheck before closing with its actual
rejection reason. On review_again, reuse the inspected evidence with the returned
policy; do not repeat discovery. Finish honors the saved download switch. Do not call watched/flush/finalize,
delete schedules or edit result files; the panel owns check-in and optional verified-delivery accounting.
Optional start-watching failure does not restart retrieval. On a permission
boundary use the host's authorization flow or report the stage; no custom retry
scripts, ACL edits or implementation-source investigation for normal operation.
