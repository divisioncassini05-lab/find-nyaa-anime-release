# Failure recovery

For searches and magnet-only requests, continue [search-flow.md](search-flow.md) with the user's original work, episode and quality conditions. Read-only requests skip the download client and pending operations.

## Temporary failures

The skill tries the tracking cache and falls back to system temporary storage on a directory or file write failure. Continue with the returned run path. If both locations fail, weekly searches use the same four-hour retry budget as temporary network errors.

If evidence is incomplete, resume the missing request. If the selected candidate changes, review its current details. See [scheduled-retry.md](scheduled-retry.md) for scheduling and [completion.md](completion.md) for finalization.

## Download delivery

The next authorized delivery checks unfinished work automatically. A stored accepted receipt can commit offline. Otherwise the client is queried for the original hash. A match commits the original operation and completes this run. Confirmed absence releases the pending entry so the search can continue. An unavailable client leaves that entry for the next download run. The manual command `watch.py recover --operation ID` remains available for deliberately retrying that exact resource. Package downloads use their existing journal.

Use [client-readiness.md](client-readiness.md) for Web API or desktop problems. A matching client receipt establishes acceptance.

## Transport recovery boundaries

After an exhausted request, use `python scripts/network_doctor.py` once when a
diagnosis is needed. It checks the effective proxy TCP endpoint and a real Nyaa
listing without changing settings or touching delivery/progress. An open local
proxy port does not establish Nyaa reachability. A native curl fallback shares the
same route; changing HTTP clients does not prove an independent network path.

Use `transport.scheduled_outcome` and the complete attempt chain:

| Result | Handling |
| --- | --- |
| `network_transient`, including exhausted EOF/handshake/reset/timeout and eligible 502/503/504 | Preserve incomplete coverage; scheduled runs use the existing bounded retry planner. |
| `tls_certificate_verify_failed`, `tls_user_context_unavailable`, permission/authentication failure | Diagnose the specific trust/context/permission issue; no ordinary resource retry. A specific failure takes precedence over a later generic handshake error. |
| Inspected HTTP challenge/403 | Report the actual response; a TLS EOF alone is not Cloudflare evidence. |
| Unknown error | Diagnose before assigning a retry class. |

`http_transport` already bounds eligible GET retries. Keep certificate/hostname
verification enabled. For execution-context failures use the tool's permitted
approval route for the same diagnostic or original-operation recovery. Await a
still-running command by its returned session ID instead of stacking probes.
Record sanitized diagnostics in the existing run memory. Diagnostics never submit
torrents or advance progress.
