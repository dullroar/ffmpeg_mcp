---
id: 01-discovery
status: pending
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
claimed_by: ""
claimed_at: ""
evidence: ""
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

## Resume notes

(none)
