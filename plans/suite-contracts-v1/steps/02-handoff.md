---
id: 02-handoff
status: done
depends_on: [01-discovery]
touches:
  - tests/test_suite_handoff.py
lane: none
requirements: [R2, R3]
gate: PYTHONPATH=tests python3 -m unittest -v test_suite_handoff test_tool_contract.ToolContractTest.test_discovery_checks_readers_and_does_not_advertise_failed_writers test_core_workflows.CoreWorkflowTest.test_verified_thumbnail test_expanded_workflows.ExpandedWorkflowTest.test_contact_sheet_sampling_and_rotation
test_level: full
claimed_by: codex cli-default
claimed_at: "2027-01-02T02:17:06Z"
evidence: gate passed 2027-01-02 at tree eb46b5ed23ae (driver-verified)
---

# Check video frames and profiles

## Change

Implement all [R2 and R3 cases](../spec.md#requirements) in
`tests/test_suite_handoff.py`.
Use the existing synthetic setup and native calls. Copy the fixed
`fixtures/handoff.json` values into the test. Compare the producer
arguments with the role mapping. Run the producer on a private source
and check its result and the actual derivative independently.

Use the fixed consumer as a test double. Bind the exact `$file` path
and producer ID to a receipt for the final size and digest. Compare
the qualified consumer and its native arguments with the fixture.
Require a single input root and both grants. Check rejection before
any consumer call for a stale digest, missing receipt, changed path,
wrong producer, failed item, partial result or denied grant. Never
derive a path from returned text. Keep the host logic out of production.

## Do not change

Keep the gate, fixtures, native assertions, filesystem policy, error
codes and redaction. Do not edit files outside the listed scope.

## Already done by earlier steps

01-discovery supplies the reviewed roster and the portable helper.

## Done when

The domain cases and exact handoff pass with no peer installed.
Check that failure leaves the source unchanged and sends no consumer
call. Keep raw results, paths and diagnostic text private. Retain only
counts and bounded codes in public evidence.

## Record

Record the revision, date, gate, result and skips in evidence. If work
remains, record the cause and next check below.

### 2027-01-02 UTC checks for `36df2fc`

- `git status --short --branch` and `git log -5 --oneline` showed a clean
  step branch at `7d9ad26`. No earlier handoff test was present.
- `python3 scripts/plan_preflight.py plans/suite-contracts-v1` returned 0
  with no errors or notes.
- `which python3 ffmpeg ffprobe docker` found all four programs.
  `python3 -c "import importlib.metadata as m; print([m.version(k) for k in ('mcp','pydantic','av')])"`
  reported MCP 2.4.1, Pydantic 2.14.4 and PyAV 19.2.0.
- `docker image inspect --format "{{.Id}}" 6240e89bf279` returned 1 in
  the sandbox. Docker access was denied. The same command outside the
  sandbox returned 0 and confirmed the target image from step 01.

The fixture check returned 0 twice. The test data matched all fields.

```bash
PYTHONPATH=tests python3 -c 'import json, test_suite_handoff as t; assert t.HANDOFF == json.load(open("plans/suite-contracts-v1/fixtures/handoff.json"))'
```

The two commands below ran outside the sandbox. Each returned 0.
The first ran three tests during development, then four tests twice.
The last run took 7.701 seconds. The second ran the three native tests
in 11.931 seconds. No test was skipped.

```bash
docker run --rm --network none --mount "type=bind,source=$PWD/tests,target=/app/tests,readonly" -e PYTHONPATH=tests 6240e89bf279 python3 -m unittest -v test_suite_handoff
docker run --rm --network none --mount "type=bind,source=$PWD/tests,target=/app/tests,readonly" -e PYTHONPATH=tests 6240e89bf279 python3 -m unittest -v test_tool_contract.ToolContractTest.test_discovery_checks_readers_and_does_not_advertise_failed_writers test_core_workflows.CoreWorkflowTest.test_verified_thumbnail test_expanded_workflows.ExpandedWorkflowTest.test_contact_sheet_sampling_and_rotation
```

The gate ran once outside the sandbox in the project environment.
It returned 0. All seven tests ran in 13.773 seconds. No test was skipped.

```bash
PYTHONPATH=tests python3 -m unittest -v test_suite_handoff test_tool_contract.ToolContractTest.test_discovery_checks_readers_and_does_not_advertise_failed_writers test_core_workflows.CoreWorkflowTest.test_verified_thumbnail test_expanded_workflows.ExpandedWorkflowTest.test_contact_sheet_sampling_and_rotation
```

The checks verified five profiles, two video stream selections and six
grid cells. The consumer double received one call for the verified JPEG.
It received no call for rejected cases. The second publication returned
`conflict`. The first JPEG and the source kept their original bytes.
A later one-byte change to the test JPEG returned `unverified`.

`git add -- tests/test_suite_handoff.py` returned 128 because the linked
index was read-only in the sandbox. It returned 0 outside the sandbox.
`git diff --cached --check` and `git diff --cached --stat` returned 0.
`git commit -m "Verify FFmpeg profile, frame and single-file handoff contracts"`
created `36df2fc`. The hook found no secrets.

`date -u +%F` gave the UTC date above. After the evidence edit,
`python3 scripts/check_context.py` returned 0 for all five checks.
`git diff --check` and `git diff --stat` returned 0. Only this step
record changed after the test commit.

The driver owns the full level and combined verification. The parent
owns the live peer check. These focused tests do not verify a live peer.

## Resume notes

(none)
