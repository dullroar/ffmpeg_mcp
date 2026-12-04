---
id: 02-tool-boundary
status: done
depends_on: [01-backend-evidence]
touches:
  - server.py
  - mcp_tools/**
  - requirements.txt
  - Dockerfile
  - .dockerignore
  - scripts/test_docker.sh
  - scripts/AGENTS.md
  - .github/workflows/context.yml
  - tests/**
  - plans/sharpen-mcp/steps/02-tool-boundary.md
lane: none
requirements: [R2]
gate: test -s tests/test_tool_contract.py && bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
evidence: gate passed 2026-11-23 (driver-verified)
claimed_by: codex cli-default
claimed_at: "2026-11-23T03:32:59Z"
---

# Enforce the FastMCP tool boundary

Remove `ffmpeg_passthrough` outright. Keep the six useful existing names where their meaning fits. Replace open-ended formats, bitrate strings, timestamps and encoder knobs with enumerated profiles, typed time in seconds and bounded numbers. Document argument and profile changes with examples from the old surface. Keep host `server.py` and stdio launch working.

Keep the supported workflows reachable through the existing entry point. Declare precise tool schemas and deterministic error mapping. Test exact tool discovery, verify removal of passthrough names, and reject unknown fields and unsupported enum values before any native invocation. Update the existing smoke contract to reflect intentional changes.

Use the host and Docker entry points already documented for this repository. Keep all fixtures synthetic, small, and local. Run Docker tests without credentials or runtime network. No sibling repository may be a build or fixture dependency.

Validate all tool inputs before native dispatch. Accept only local paths beneath configured input/output roots. Resolve symlinks and reject escapes, URI schemes, native filename option syntax, and any argument syntax that can invoke unrelated native features. Use fixed argument arrays or direct library calls, never a shell. Reject unknown fields. Bound per-file and batch work, output volume, subprocess time, and concurrency. Keep deterministic input ordering and return per-file outcomes for partial batch failures. Reject collisions by default. Stage outputs and publish only on success. Tests must confirm invalid inputs never reach the backend. Use stable error codes for unsupported capabilities, invalid inputs, conflicts, and native failures.

Use version-controlled schemas and small Docker fixtures to verify tool discovery and protocol calls. Compare decoded media properties and measured results with stated tolerances. Document byte reproducibility only where the pinned backend demonstrably provides it. Decide and record defaults in the backend-supported catalog before implementation.

Put contract tests in `tests/test_tool_contract.py` and ensure the Docker test entry point actually runs them.

## Argument changes

Use the same six tool names with the parameters in the
[backend notes](../../../../docs/backend-notes.md#tool-schemas-and-output-checks).

| Old arguments | Current example |
| --- | --- |
| `convert_video` with `output_format="mp4"` and `quality_preset="medium"` | `convert_video(input="movie.avi", output="movie.mp4", profile="mp4_playback")` |
| `convert_audio` with `output_format="mp3"` and `bitrate="192k"` | `convert_audio(input="song.wav", output="song.mp3", profile="mp3_podcast")` uses 128 kb/s. |
| `extract_audio` with `timestamp="30"` and `duration="60"` | `extract_audio(input="movie.mp4", output="audio.flac", start_seconds=30, duration_seconds=60)` uses FLAC by default. |
| `generate_thumbnail` with `timestamp="00:02:30"` | `generate_thumbnail(input="movie.mp4", output="thumb.jpg", timestamp_seconds=150)` |
| `compress_video` with `quality_preset="fast"` and `max_bitrate="800k"` | `compress_video(input="movie.mp4", output="share.mp4", profile="mp4_share")` uses a fixed quality profile. |

Set `FFMPEG_MCP_INPUT_ROOT` and `FFMPEG_MCP_OUTPUT_ROOT` before starting the
server. Both default to the launch directory on the host and `/media` in Docker.
Use output names with the profile extension and create destination directories
before the call. The output filesystem must support hard links for atomic
publication. Linux holds open files and directories during native processing.
Host filesystems without `/proc/self/fd` use resolved paths. Keep those media
roots under the operator's control during a call.

`probe` and `convert_audio` accept `*` and `?` in the last input path component.
For example, `convert_audio(input="raw/*.wav", output="encoded/", profile="flac_lossless")`
returns sorted per-file results and accepts a single match. Use a file path for
each of the other workflows. The server rejects output collisions. The
`ffmpeg_passthrough` tool has been removed.

## Verification

- The protected gate exited 0. The Docker image ran 12 tests with networking
  disabled. They checked real stdio discovery, rejection of a retired argument,
  and FLAC conversion with decoded stream properties.
- Contract tests checked closed schemas, input rejection before native
  dispatch, path and batch limits, native process limits, and atomic output
  publication. Synthetic media exercised the six tools and checked output
  codecs, thumbnail width, and extracted audio duration.
- Context index, plan, link, secret, and whitespace checks passed.

## Resume notes

None.
