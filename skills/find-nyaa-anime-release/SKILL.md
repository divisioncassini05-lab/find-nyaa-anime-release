---
name: find-nyaa-anime-release
description: Find and verify Nyaa anime releases, track with qBittorrent, and optionally sync watched episodes to Bangumi. Read personal Bangumi lists, ratings and comments for library questions or recommendations. Default minimums are 1 GiB per regular episode and 10 GiB per movie.
---

# Find Nyaa Anime Release

Run commands from this skill directory. Read the matching workflow and load its
supporting references only when needed.

## Interactive search access

Use the first real online lookup as the permission check. Reuse existing access.
Do not run a probe at install time, on local reads or before each search.
If the host requires approval for that lookup, request it directly on the
actual command. If the sandbox first reports an eligible access failure,
request approval once for that same step. Keep the query, scope and run.
In Codex, when supported, use `exec_command` with
`sandbox_permissions="require_escalated"` and a short `justification` naming
the site and action in the user's language. Prefer a site-specific network
grant when available. Never suggest a blanket Python, shell or script prefix.
Let the host remember a narrow grant only if the user chooses. Search access
does not authorize downloads. Disclose any client action separately.

Continue from the approved result without running it twice. On refusal,
`blocked by policy` or unavailable approval, stop and report the step and
sanitized host error. Do not change settings or try another command to evade
the decision. HTTP errors and empty results are not permission prompts.
Background runs keep their scheduled recovery rules without interactive setup.

## Workflow

Use compact evidence output as described in the retrieval workflow. Reuse complete
reports already read; do not dump the entire library, source code or all references
for routine searches. Delivery performs its own fresh audit. Optional integration
failure must not trigger a repeated search, weaker constraints or a retry loop.
Efficiency must not reduce search coverage or evidence quality: retain every
candidate, resolve uncertain names/formats, and use necessary web fallback.
Never skip identity, episode, size or required-subtitle checks to save tokens.

Provide usage guidance only when the user asks for an introduction or tutorial.
A scheduled/background run never opens setup windows.
When the user asks to connect Bangumi/enter a token, run
`python scripts/setup_gui.py --section bangumi`. For needed local download settings,
use `--section qbittorrent` after the existing client-readiness check.
Let the user fill the small window; read `--status` after they finish, never read
credentials. Use the host's approved visible desktop context, not an isolated
sandbox desktop. On `gui_unavailable`, explain the desktop/Tk requirement and offer
manual file/env setup. Existing config is not proof of live connection success.

| Request | Read next |
| --- | --- |
| Introduction, usage tutorial, examples, or "how do I use this?" | [getting-started.md](references/getting-started.md) |
| Bangumi list/progress, personal recommendations, or "I finished/watched" | [bangumi-sync.md](references/bangumi-sync.md) |
| Interactive search/download, next/latest/exact release, season/movie | [search-flow.md](references/search-flow.md) |
| Create/change an anime schedule | [scheduled-new-anime.md](references/scheduled-new-anime.md) |
| A scheduled run or retry | [scheduled-run.md](references/scheduled-run.md) |
| Recover an interrupted delivery | [failure-recovery.md](references/failure-recovery.md) |
| Completion or scoped cleanup | [completion.md](references/completion.md) |
| Client setup, Windows prompts, slow downloads or client exits | [client-readiness.md](references/client-readiness.md) |
| Nyaa connection/TLS failures | [failure-recovery.md](references/failure-recovery.md#transport-recovery-boundaries) |

## Selection

- Use Nyaa for series, seasons and films unless the user requests another site.
  Use search engines to locate Nyaa pages and official sources for identity/airing.
- For airing or upcoming works use saved defaults and proceed through review
  and delivery. Interactive defaults are browse (1–2 GiB per episode), upward
  compatibility and optional Chinese subtitles. Films default to a 10 GiB floor.
  Respect explicit bounds, subtitles and audio. Size alone cannot establish
  quality. See [quality-ranking.md](references/quality-ranking.md) when needed.
- Offer 2–4 eligible choices for old/completed works, fewer if necessary.
  Await selection unless a candidate or default is authorized. Scheduled runs
  follow saved policy and the same catalogue rule.
- Use [search-flow.md](references/search-flow.md). Read every title and needed
  detail, resolve numbering and compare alternatives. For multiple individual
  episodes, share one check with `--episodes`. Use per-episode decisions. Read
  more pages when coverage is uncertain.

## State and delivery

- Local v3 owns watching, progress, scheduling, receipts and the Bangumi outbox.
  Never let cloud data or outages change a target, policy or delivery.
  Link-only and check-only skip submission, client recovery and progress writes.
- Reconcile pending downloads by original hash. Every add requires fresh
  validation and its process-local capability. A saved pass or magnet cannot
  authorize submission. Delivery requires a matching accepted receipt and
  committed progress. Distinguish found, accepted, downloaded and watched.
- Scheduled runs deliver at most one release. Never recreate missing scheduled
  tracks. Confirm completion independently of download progress and expected
  dates. Completed records only finish scoped cleanup. Keep unfinished evidence
  in the owned run. Let the workflow clean successful runs.
- Read [bangumi-sync.md](references/bangumi-sync.md) for setup and writes.
  Use bounded reads only for relevant library, rating, history or recommendation
  requests. Never ask for tokens in chat. Use local setup or private file/env.
- Accepted regular-episode delivery counts as watched for mirror sync. Explicit
  watched, finished or collection instructions may also sync. Link-only, failed
  adds and casual complaints cannot trigger writes. “Drop it” and “put it on
  hold” are explicit. Verify account, work, season and episode scope. Preserve
  ratings, comments and tags. Verify by readback, report partial or pending
  writes and retry cloud work independently.

For maintenance follow [architecture-v3.md](references/architecture-v3.md).
Use isolated copies, captured pages, fake clients and deployment hash checks.
