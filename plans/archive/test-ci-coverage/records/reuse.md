# Fixture reuse decision

## Comparison

On the baseline commit in [baseline.md](baseline.md), the expanded suite generates an identical blue video in the join and subtitle tests and identical stereo audio in the normalization and rollback tests. A scratch-only candidate lazily generated one seed of each type per class and copied it into each test's existing temporary input root. Outputs and all assertions stayed separate. No production probe, JSON parse or hash was cached.

Three alternating, non-overlapping focused runs used the same compatible Python and FFmpeg environment outside the sandbox. Each ran the four affected tests and passed. Wall seconds were:

| Pair | Baseline | Scratch candidate |
| --- | ---: | ---: |
| 1 | 7.02 | 6.82 |
| 2 | 6.88 | 7.13 |
| 3 | 7.14 | 6.83 |
| Median | 7.02 | 6.83 |

A separate direct fixture probe counted four baseline generator launches versus two candidate launches. Repeated baseline and candidate blue video bytes matched each other, as did stereo WAV bytes. Mutating the first local copy left the second unchanged. This demonstrates byte equivalence and copy isolation for this measured environment; it does not establish savings on every host. The candidate class seed retained a deleted directory after class cleanup if the class ran a second time in one process. A production-quality version would need a fresh class-lifecycle directory and tests for that lifecycle, selection and cleanup. The scratch candidate was not adopted.

The 0.19-second median improvement is 2.7% of this focused run and less than 1% of the approximately 24.8-second baseline full native suite. The second pair was slower with reuse. The small and noisy gain does not justify added lifecycle and copy machinery. No current fixture or assertion changes. In particular, individual selected tests still generate only their own needed media and keep isolated mutable paths. The full gate measurements in the baseline apply to the unchanged code; no before/after full-suite speedup is claimed. Reconsider only with a materially larger measured repeat or a simpler lifecycle-safe approach.

## Trace and validation

The baseline records 100 FFmpeg and 132 ffprobe launches for the full suite, including subprocesses across stdio. The candidate would remove only the two setup launches proven above. Test result artifacts remain per-test; shared input copies do not prove production probe reuse. No shared metadata parser or validated snapshot exists in these fixture paths. The exact timing and fixture-probe logs are outside Git.

## Probe ownership and scope of the decision

The 132 native probe launches are a suite-wide count. It includes prerequisite source probes, inspection of independently generated outputs, and native assertions. The following representative repeats were traced before deciding which setup to reuse.

| Calls | Arguments and lifetime | Decision |
| --- | --- | --- |
| The two `portrait.mp4` entries in the rotation test's copy join | Both request JSON and stream hashes. `expanded.run` pins each logical input separately, then uses each result for the ordered join and duration and stream checks. The two entries account for two of the six observed hash probes. The other four are the two different inputs in the successful copy and the two different inputs in the incompatible-copy case. | Equal names in this synthetic invocation demonstrate repetition in the fixture. The production interface permits input files to change and gives each logical source its own held file. Reuse across these inputs would require an explicit stability contract. Keep the per-input validation and repeated position. |
| Source probes for `old.avi` in the core conversion and compression calls | They happen in separate requests. `workflows.run` checks the source, opens it for each request and validates the resulting duration and stream data. These test fixtures are stable, while callers may reuse a path for revised material. | Preserve validation for each request. Sharing a test fixture does not remove the need to verify this production boundary. |
| Output probes for the same profile or suffix | `workflows.publish` and `expanded.Job` inspect a new staging artifact before accepting or publishing it. The artifact is distinct even if source, profile, or suffix match. The independent test-level probes then check the actual returned files. | Retain both the production acceptance check and independent output assertions. |

## Ranking the eligible setup repeats

The full-suite trace and fixture call sites identified three equivalent setup groups. Each occurs twice in the active suite, so reuse would remove one launch in each group. A native scratch benchmark ran the exact baseline helpers in six varied-order rounds with the same binary and separate synthetic directories. These are the measured wall times for one call, in milliseconds. No Docker or other test timing ran concurrently.

| Repeated setup | Median | Range | Calls per full suite |
| --- | ---: | ---: | ---: |
| Blue video generation | 82.117 | 80.191–119.271 | 2 |
| Stereo WAV generation | 40.686 | 39.188–42.039 | 2 |
| FFmpeg full-help query for rotation support | 37.487 | 36.253–41.294 | 2 |

The blue video and stereo generators were the two highest-cost eligible setup repeats by median measured call time. They are the two groups exercised in the focused reuse experiment. The help query occurs once in the core fixture and once in the expanded rotation test, with the same `-h full` arguments in a fixed binary environment. It would remove one baseline launch of about 38 ms before any cache overhead. The measured setup reductions do not justify the additional reuse machinery here. Preserve the separate native validation and established fixture lifetimes. The ranking covers the repeat candidates identified in the suite setup. The per-probe time and any different production snapshot contract remain outside this measurement. Raw synthetic timings are stored outside Git.
