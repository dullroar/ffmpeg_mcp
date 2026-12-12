# Verification record

## Candidate and coverage

The comparison baseline is `1a56c495f16ae438cf2fbc153d8b40cb58418015`. The paired Docker candidate is `ad3db25473cb3f8589d28b963c8b799de6ff932b`. The later review evidence snapshots `f35bdfbfe93af2d741cb688bae4d0cc9edb58426` and `dcd15394a89b388a49bf3c89d958a0f9b7c9ae07` change records only. The third review round accepted the measured ranking; see [review.md](review.md). The current verification record and final candidate still need their own exact-head checks.

No test, assertion, workflow, or production code was removed or changed. The [assertion review](assertions.md) maps the retained owners and boundaries. There is no removed assertion for which to run a mutation test; no mutation evidence is claimed. The six paired Docker logs and candidate native log each show the same 55 distinct unittest IDs in the [baseline inventory](baseline.md), all passing with zero test skips. Existing test source and its subtests remain unchanged; successful subtests are not separately enumerated by unittest output. Coverage instrumentation was not collected. Synthetic inputs, separate output and staging paths, real native media operations, independent decoded artifact checks, and actual MCP stdio remain in the suite. The direct tool, stdio, native output, bounds and rollback contracts remain separate.

## Same-host measurements

The three alternating paired Docker comparisons used the same host and command `bash scripts/test_docker.sh`. The test container had no network. The image build and context check are included in wall time. The suite timings are reported separately.

| Pair | Baseline wall / suite (s) | Candidate wall / suite (s) |
| --- | ---: | ---: |
| 1 | 43.586 / 41.361 | 43.763 / 41.949 |
| 2 | 43.779 / 41.799 | 44.129 / 42.330 |
| 3 | 43.554 / 41.565 | 41.793 / 40.043 |
| Median | 43.586 / 41.565 | 43.763 / 41.949 |
| Range | 43.554–43.779 / 41.361–41.799 | 41.793–44.129 / 40.043–42.330 |

These are three observations per side, with warm build layers. Their spread limits the comparison; they do not establish a causal or absolute gate speedup. They do not predict hosted timing. The focused scratch comparison and no-change decision are in [reuse.md](reuse.md).

The compatible native interpreter ran outside the sandbox with real stdio and synthetic fixtures. Three earlier baseline full runs took 24.873, 24.164 and 24.832 seconds wall; all 55 tests passed without skips. One candidate run took 25.179 seconds wall, including 24.787 seconds in unittest, and also passed 55 tests with no skips. One candidate observation is not a three-run paired native comparison. The sandbox stdio limitation and environment are recorded in [baseline.md](baseline.md).

## Pipeline and remaining evidence

The tracked workflow is unchanged: `context` runs on pull requests and pushes to main, with `contents: read`; the required jobs are `check` and `controls`. Docker is a step within `check`, not a separate job. The pinned checkout action, job conditions, PR-only range scans and network-disabled Docker test path are unchanged. There is no matrix, artifact upload, tag, dispatch, scheduled, release or deployment workflow in this tracked tree. No release or deployment was triggered.

[PR #12](https://github.com/dullroar/ffmpeg_mcp/pull/12) was checked at base `1a56c495f16ae438cf2fbc153d8b40cb58418015`, preliminary head `f35bdfbfe93af2d741cb688bae4d0cc9edb58426`, and synthetic checkout `14c141a77f35535527590d0cda502898ff3555bb`. Both checkout logs confirmed that SHA. [Actions attempt 1](https://github.com/dullroar/ffmpeg_mcp/actions/runs/49022542305) passed `check` and `controls`, both PR-only secret scans, and the Docker step in `check`. The later commits through step 03 change plan evidence only.

The step 04 evidence marker records the local closing Docker gate with this record. The archive head requires a fresh exact-candidate hosted result before merge, including the same required jobs and Docker step. Missing, stale, skipped, neutral and failed required evidence cannot satisfy that gate.
