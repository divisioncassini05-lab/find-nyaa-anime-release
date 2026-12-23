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

<!-- SHARED_SEARCH_FLOW -->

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
