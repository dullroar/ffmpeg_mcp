# FFmpeg requirements for suite-contracts-v1

## Goal and exclusions

Support opt-in discovery and one safe handoff. Keep native validation,
limits and side effects. No policy or storage expansion is in scope.
The source for R1 to R3 is the documented suite contract S1 to S5 and
its fixed examples below. Record target approval and date before execution
where the target requires it.

## Requirements

### R1. Qualified discovery

Use [the request and response](fixtures/discovery.json) and
[the portable helper](fixtures/suite_advertise.py). Return the reviewed
operations for `ffmpeg`. Check live input and output schemas and the
negotiated protocol. Preserve all old calls. Test invalid versions,
stale cursors, name swaps and schema changes in `tests/test_suite_discovery.py`.
Never return real roots, file names, private inputs or credentials.

### R2. FFmpeg behavior

Use the native tests named in the second gate and `tests/test_suite_handoff.py`.
Check these cases against `server.py` and the fixed role map.

- Compare named profiles with `list_media_formats`. Simulate a missing encoder.
  The affected profile must be unavailable in the native probe. Preserve
  other profiles. An untested encoder stays unknown. Never infer support
  from the schema enum. Reject arbitrary flags.
- Check `video_index` against the selected stream. Reject a missing stream.
  Compare requested and actual sample times in seconds with frame timestamps.
  Test a seek beyond the last frame. Publish no file on failure.
- Check `ffmpeg.create_contact_sheet` with one video, rows and columns.
  Verify frame order and grid size. Reject a still list. The ordered
  `input_paths` list belongs to `vips.create_contact_sheet`.

### R3. Verified handoff

Use [the fixed consumer example](fixtures/handoff.json) in `tests/test_suite_handoff.py`.

Make a three-second 320 by 180 clip with video stream 0. Probe it.
Run `ffmpeg.generate_thumbnail` at two seconds. Check the final JPEG
dimensions and stream with ffprobe. Compare the request for
`vips.get_info` with `input_path=frame.jpg`. Expect a 320 by 180 image.
Reject a second publication and compare the original bytes.

## Constraints and delegated authority

Use only the step paths and gates. Keep the fixtures fixed. No original
may change. Require a new destination, separate state and both grants
for a workflow. Keep hidden paths, hydration and privilege flags out.
Escalate contradictions, a scope change or a protected check that cannot
run as written. Do not push or change another repository.

## Acceptance and evidence

Protect both step gates, all existing native assertions and the full
level in `test-levels.toml`. The first step lists the only permitted
changes to existing expectations. Record each gate and its result in
the step evidence. Follow [the test schedule](plan.md#test-schedule).

## Exceptions and retirements

None proposed. Record any incorrect test, documentation error or withdrawn
rule separately. A tolerated violation needs an owner decision, rationale,
affected parties, measurement and review date.
