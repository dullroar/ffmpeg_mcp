---
id: 01-discovery
status: done
depends_on: []
touches:
  - plans/AGENTS.md
  - server.py
  - mcp_tools/suite_advertise.py
  - mcp_tools/suite_descriptors.py
  - tests/test_suite_discovery.py
  - tests/test_stdio.py
  - tests/test_tool_contract.py
lane: none
requirements: [R1]
gate: python3 scripts/build_indexes.py && python3 scripts/check_context.py && PYTHONPATH=tests python3 -m unittest -v test_suite_discovery test_stdio test_tool_contract.ToolContractTest.test_discovery_has_flat_closed_schemas
test_level: full
claimed_by: codex cli-default
claimed_at: "2027-01-02T02:06:53Z"
evidence: gate passed 2027-01-02 at tree a657581ea35f (driver-verified)
---

# Serve FFmpeg discovery without changing old calls

## Change

Run `python3 scripts/build_indexes.py` to include this plan in
`plans/AGENTS.md`. Read [R1](../spec.md#r1-qualified-discovery).
Copy `fixtures/suite_advertise.py` unchanged to `mcp_tools/suite_advertise.py`.
Put the data from `fixtures/descriptors.json` in
`mcp_tools/suite_descriptors.py` as a Python constant. Use no plan or host
imports. Copy the expected discovery data into `tests/test_suite_discovery.py`
as fixed test values.

Add only `capabilities` to the two exact name sets in
`tests/test_stdio.py` and `tests/test_tool_contract.py`. In the latter,
classify it with the two probes that take no file options. Assert its
exact closed schema separately. Keep all 20 native schemas.
Use `MediaServer.list_tools` and `call_tool`. Return structured and JSON
text results. Keep discovery outside file scope and media dispatch.
Preserve `list_media_formats` and the stdio audio conversion.

Match the exact input and output schemas in `fixtures/discovery.json`.
Check raw keys and types before SDK coercion. Reject unknown keys,
booleans as numbers, a missing version on v1 and unsupported versions.
Return bounded errors without echoing arguments. Call `page` with
`ffmpeg`, the descriptors, live schema pairs from `tools/list`, the
session protocol and the validated request. Do not pass omitted fields
as null. Discovery must not read files or start native probes.

## Do not change

Keep the gate, fixtures, native assertions, filesystem policy, error
codes and redaction. Do not edit files outside the listed scope.

## Already done by earlier steps

None. The seed supplies the fixed examples.

## Done when

Test real stdio discovery. Replay the filtered fixture and compare every
operation across one-item pages through null. Recompute digests from
both schemas and the negotiated protocol. Test a same-count name swap
and changed schema at the same version. Reuse a returned cursor after a
filter or limit change, after 300 seconds and after restart. Require
`stale_cursor`. Check that malformed input and private paths never leak.
Run the old calls and compare their results. No new tool grants a route.

## Record

Record the revision, date, gate, result and skips in evidence. If work
remains, record the cause and next check below.

### 2027-01-01 release checks for 0960d67

- `git status --short --branch` and `git log -5 --oneline` showed a clean
  step branch at `b7e02fd`. The initial schema comparison found 20 matching
  native tools. Only `capabilities` was absent.
- `python3 scripts/plan_preflight.py plans/suite-contracts-v1` returned 0
  with no errors or notes. `python3 scripts/build_indexes.py` added this plan.
  `python3 scripts/check_context.py` returned 0.
- `cmp plans/suite-contracts-v1/fixtures/suite_advertise.py mcp_tools/suite_advertise.py`
  returned 0. The Python equality checks matched both fixed JSON files.
  All 21 runtime and test descriptors matched.
- `PYTHONPATH=tests python3 -m unittest -v test_suite_discovery` returned 1
  in the sandbox. Two direct tests succeeded. Both stdio tests reported
  `Request 'initialize' timed out`. The same command outside the sandbox
  returned 0 for all four tests.
- `docker build .` built image `6240e89bf279`. The old local image lacked
  PyAV. The project environment and built image used MCP 2.4.1,
  Pydantic 2.14.4 and PyAV 19.2.0. The image used FFmpeg and ffprobe
  5.1.9-0+deb12u1. The focused command below returned 0 in both runs.
  The final run took 13.417 seconds. All six tests ran.

```bash
docker run --rm --network none --mount "type=bind,source=$PWD/tests,target=/app/tests,readonly" --mount "type=bind,source=$PWD/server.py,target=/app/server.py,readonly" --mount "type=bind,source=$PWD/mcp_tools,target=/app/mcp_tools,readonly" -e PYTHONPATH=tests 6240e89bf279 python3 -m unittest -v test_suite_discovery test_stdio test_tool_contract.ToolContractTest.test_discovery_has_flat_closed_schemas
```

The gate ran in order. Each command returned 0. All five context checks
succeeded. The host test command ran outside the sandbox with FFmpeg
6.1.1. All six tests ran in 10.360 seconds. No check in this gate was
skipped.

```bash
python3 scripts/build_indexes.py && python3 scripts/check_context.py && PYTHONPATH=tests python3 -m unittest -v test_suite_discovery test_stdio test_tool_contract.ToolContractTest.test_discovery_has_flat_closed_schemas
```

The stdio checks compared all 21 operations through the final null cursor.
They checked the negotiated protocols `2025-11-25` and `2025-06-18`,
rejected stale cursors after restart and kept private inputs out of errors.
The direct checks changed each schema, swapped a name and advanced the
clock by 300 seconds. The native catalog and FLAC checks remained in place.
`git diff --check` and `git diff --cached --check` returned 0.
The commit hook found no secrets. The driver owns the full level and
combined verification. This focused run does not cover other workflows.

## Resume notes

(none)
