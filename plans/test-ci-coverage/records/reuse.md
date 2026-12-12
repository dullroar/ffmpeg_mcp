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
