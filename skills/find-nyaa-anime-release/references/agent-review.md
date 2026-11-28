# Review a release

For the usual search, follow [search-flow.md](search-flow.md). The commands below
also accept a run under the system temp directory. Use the paths returned by the
skill throughout a run.

## Discovery and comparison

Read the complete original titles on chronological listing pages and the full
description and file list of plausible releases. Compare picture quality and
verified subtitles using [quality-ranking.md](quality-ranking.md). Use the saved
listing and alternative details as the evidence for that comparison.

When using the individual `watch.py` commands, save `discover` and `detail` outputs
in the run and generate the draft with the requested quality flags. For example:

```powershell
python scripts/watch.py review --track-id TRACK_ID --listing "RUN_DIR/listing.json" --detail "RUN_DIR/detail.json" --intent latest_regular --episode N --tier browse --allow-upward-compatibility --want-zh --output "RUN_DIR/review.json"
```

- In `coverage`, explain why the listings establish the latest released regular
  episode. A recent upload may be an older episode. Record selection-changing
  ambiguities or alternatives in `key_decisions`.
- In `selection`, cite the work, source numbering, local episode mapping and
  regular video file. Keep the local season unknown when appropriate. Quote the
  track list, description or subtitle file for a claimed language.
- Record the reason, limitations and relevant alternatives in `quality_comparison`.
  For a claimed picture advantage, cite the evidence for both versions. Use the
  saved quality policy for review and delivery. Mark the review complete once
  the evidence supports the selection.

## Link or delivery

For a magnet, validate the manifest and return its selected link. This path works
with an offline download client and leaves any earlier pending delivery untouched.

```powershell
python scripts/watch.py review --manifest "RUN_DIR/review.json" --tier browse --allow-upward-compatibility --want-zh
```

For an authorized download, pass the manifest directly to delivery with the same
intent and quality flags. Use `--latest` for the latest regular episode, `--episode N`
for an exact episode, or omit both for the next tracked episode.

```powershell
python scripts/watch.py deliver "TITLE" --review "RUN_DIR/review.json" --latest --tier browse --allow-upward-compatibility --want-zh --include-magnet --legal-ok --enqueue-qbittorrent
```

At submission or link validation, fetch only the selected candidate's detail.
Match its ID, hash, work, file, episode and requested conditions to the review.
If the selected release changed materially, review that detail again. New listing
rows and changes to other candidates leave the selection valid.

A matching client acceptance receipt advances local delivery progress. Interrupted
delivery resumes automatically as described in [failure-recovery.md](failure-recovery.md).
For seasons or movies use [package-review.md](package-review.md). Final-episode
completion is handled separately by [completion.md](completion.md).
