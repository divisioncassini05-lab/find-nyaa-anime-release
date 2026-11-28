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
Actual searches write evidence and panel history under the returned `write_directory`
(normally outside the DSH profile workspace). Use DSH's **full-access session mode**
for this workflow by default. In an already full-access session omit
`sandbox_permissions`; it is an escalation request, not a session-mode setting.
Follow the live terminal schema; any permitted escalation also needs its required
`justification`. Reuse the active full-access authorization instead of asking for
each directory. If the session is still restricted, ask the user once to switch
the session to full access; a per-call request alone may still require manual
approval. Skill text cannot enable a host mode or override a denial. Do not probe
known-denied writes, change ACLs or silently change global permission defaults.

<!-- SHARED_SEARCH_FLOW -->

For `missing_episodes`, first establish latest regular episode N, then use the
wrapper's `targets --through N`. Search only returned gaps with `--episode N`;
preserve partial finds. Package scopes retain the plan title/season/Bangumi ID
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
