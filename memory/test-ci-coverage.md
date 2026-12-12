---
gist: "Read me when: you change test fixtures, assertion ownership or the full test gate."
---

# Test and CI maintenance

Use synthetic media only. Before sharing setup, measure its cost and trace its
callers. Reuse read-only fixture metadata once per relevant snapshot or
isolated worker. Detect changes and validate a new snapshot before reuse.
Keep mutable inputs, outputs, stages and environments local to each test.
A seed copy must preserve bytes, selection, cleanup and filtered test runs.
See the [fixture decision](../plans/archive/test-ci-coverage/records/reuse.md) for the
measured no-change decision and its limits.

Before adding an assertion, check its existing owner and boundary. When
retiring one, map the old assertion to an equivalent retained assertion and
update every affected requirement and gate link. Compare positive and negative
cases. Preserve independent direct tool, stdio, native output, decoded content,
time and duration, bounds, artifact, rollback and overwrite evidence. A codec
match alone does not prove a decoded-content or transport contract. See the
[assertion review](../plans/archive/test-ci-coverage/records/assertions.md).

Run `bash scripts/test_docker.sh` from the checkout root for the full suite.
It builds the image and runs tests and context checks with the network disabled.
Record the exact commit, tree state, environment, command and result. For a
hosted candidate, match the exact head and latest attempts to successful
required jobs `check` and `controls`. A missing, stale, skipped, neutral or
failed required check is not success. A skipped conditional step needs its
reason and does not prove that path. Review workflow and branch rules when
they change.

Native comparisons need the same Python, MCP, FFmpeg and ffprobe versions and
host conditions. Use the project dependency requirements and synthetic
fixtures. In the recorded WSL sandbox, MCP stdio initialization timed out;
the same test passed outside that sandbox. Distinguish transport limits from
application failures and record both contexts. Do not skip a protected check.
See the [baseline](../plans/archive/test-ci-coverage/records/baseline.md).
