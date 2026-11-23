---
id: 03-core-workflows
status: done
depends_on: [02-tool-boundary]
touches:
  - server.py
  - mcp_tools/**
  - tests/**
  - requirements.txt
  - Dockerfile
  - scripts/test_docker.sh
  - plans/sharpen-mcp/steps/03-core-workflows.md
lane: none
requirements: [R3]
gate: bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
evidence: gate passed 2026-11-23 (driver-verified)
claimed_by: codex cli-default
claimed_at: "2026-11-23T03:40:04Z"
---

# Deliver the core workflows

Implement every Core row of the [catalog](../catalog.md) with the schema and defaults documented in step 01. Preserve output semantics from supported existing workflows or record a migration mapping where the new contract is deliberately different.

Use ffprobe JSON as the authority for stream selection, video orientation, duration, and artifacts. Report selected streams and discarded subtitles/chapters explicitly. A profile fixes a compatible container, codec, and pixel/audio format. Legacy AVI→MPEG uses MPEG program stream with MPEG-2 video and a supported MPEG audio codec, verified on the pinned backend. Separate lossless remux from re-encoding. Define accurate trim separately from keyframe-limited copy. Use finite typed offsets and dimensions. Keep filters/concat manifests server-authored. Test media properties and tolerances instead of comparing encoded bytes across builds.

Each workflow needs a successful real backend case and at least one applicable failure or unsupported case. Use MCP stdio to test representative calls and validate generated file contents or measured properties. Cover the explicitly named headline scenario end to end.

## Core behavior

- Use `convert_video(input="old.avi", output="legacy.mpg", profile="mpeg2_ps")`
  in place of the legacy MPEG format argument. See the
  [step 02 argument changes](02-tool-boundary.md#argument-changes) for the
  other existing tool names.
- Use `trim_media` with start and end offsets for a playback MP4 or an
  audio-only PCM WAV. Use `remux_video` to copy compatible streams to MP4.
  Remux has no time range.
- Resize fits the display aspect ratio and rounds to even pixel dimensions.
  Resize can enlarge a small source. The sharing profile fits within
  1280×720 and preserves smaller dimensions where possible.

## Verification

- The unchanged Docker gate ran 16 tests with networking disabled. The tests
  exercised all nine core tools through MCP stdio and checked a failure or
  unsupported case for each tool.
- The headline AVI conversion produced an MPEG program stream with 75
  decoded MPEG-2 frames at 25 fps and stereo MP2 at 48 kHz. Its measured
  container duration was within 0.10 seconds of 3 seconds.
- The tests compared decoded 16-bit and 24-bit lossless audio samples,
  measured time ranges, checked the selected thumbnail and trim frames,
  checked portrait padding and anamorphic resize, and compared decoded
  stream hashes before and after MP4 copy. They checked rotation and sample
  aspect ratio after copy, and checked size and dimensions for sharing.
- Context index, plan, link, secret, and whitespace checks passed.

## Resume notes

None.
