---
id: 01-baseline
status: done
depends_on: []
touches:
  - "plans/test-ci-coverage/records/baseline.md"
lane: none
gate: "test -s plans/test-ci-coverage/records/baseline.md && python3 scripts/plan_preflight.py --all"
requirements: [R1]
evidence: "Exact 1a56c49: three Docker and three outside-sandbox native runs passed the same 55 tests with no skips. Hosted required check and controls passed on exact main. A synthetic instrumented native run counted 100 FFmpeg and 132 ffprobe launches, including 12 fixture starts and six hash probes. Sandboxed stdio timeout was diagnosed with a passing outside-sandbox control."
---

# Measure the complete current gate

Record the tested commit, runner/OS, runtime versions, tool and lock pins, working directories, commands and exact check names. Include test node IDs or unittest IDs, parameter cases, subtests, skips and reasons. If a runner has no collection mode, record stable cases from its runner output. List the current hosted jobs and the exact branch rules using an authenticated read-only query. Distinguish hosted required jobs from local and manual jobs.

Run the applicable full suite and representative entry points three times on identical input. Record cold setup and warm measurements separately. For Actions, record queue, checkout, dependency setup, test and artifact/deploy stages separately. Read existing logs for deploy evidence. Leave live publish and deploy events to their regular authorized workflow.

Measure repeated asset metadata reads, native probing and fixture extraction in `tests/test_core_workflows.py`, `tests/test_expanded_workflows.py` and `tests/test_tool_contract.py`. Share read-only input descriptions when arguments and bytes match, and give each conversion a fresh output directory. Compare duplicate wrapper assertions against their corresponding tool contracts.

Trace callers and measure reads, parses, validation, hashing, setup and subprocess starts. List candidate duplicate assertions by covered invariant, input, observable effect, layer and execution environment. Record the unchanged baseline paths and any commands that could not run. Use this inventory to narrow step 02 and amend any missing paths before starting it.
