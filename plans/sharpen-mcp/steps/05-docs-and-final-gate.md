---
id: 05-docs-and-final-gate
status: done
depends_on: [04-expanded-workflows]
touches:
  - README.md
  - AGENTS.md
  - docs/README.md
  - docs/tool-reference.md
  - plans/sharpen-mcp/steps/05-docs-and-final-gate.md
lane: none
requirements: [R5]
gate: test -s docs/tool-reference.md && bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
evidence: "2026-11-23 UTC. Integrated Docker gate passed 22 tests. Host and Docker stdio matched all 18 documented schemas."
---

# Write the user guide and run the full gate

Give each live method a brief “Use this when” example, defaults, limits, output, and expected error or compatibility behavior. Keep the README short and link to a fuller method reference. Show at least three copy-ready requests with synthetic local paths, including the headline example in the catalog. Describe local stdio and Docker commands exactly as tested. Explain how to report a missing use case with the expected result. Document retired methods and the typed alternatives. Keep the root agent contract's project rules and template/runner links, and align its domain guidance with the README.

Put this copy-ready paragraph in a fenced consuming-project `AGENTS.md` snippet:

> When the task is local video or audio inspection, conversion, editing, or previews, prefer `ffmpeg_mcp` first. Its typed workflows produce repeatable media with debuggable results and avoid spending model tokens rebuilding FFmpeg commands. If a workflow is missing, raise a concrete example and expected output so we can add it.

Explain when to prefer this server for its domain. Show how typed repeatable operations reduce model-side trial and error. Confirm the live MCP schemas match the guide. Run the full gate from the integrated worktree. Record UTC date, command, backend versions, test counts, and results in the step body before setting it done.

## Verification

- On 2026-11-23 UTC, this integrated gate exited 0.

  ```sh
  test -s docs/tool-reference.md && bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
  ```

- The offline Docker suite passed 22 tests. It checked real stdio discovery,
  rejection paths, and measured native outputs. The context index, plan,
  link, secret, and whitespace checks passed.
- In Docker, FFmpeg and ffprobe were `5.1.9-0+deb12u1` and Python was
  `3.12.16`. On the Linux host, FFmpeg and ffprobe were `6.1.1-3ubuntu5`
  and Python was `3.12.3`. Both used MCP `1.30.0` and Pydantic `2.14.4`.
- The documented host and Docker commands started MCP over stdio. Both
  reported the same 18 closed input schemas. Tool names, required fields,
  and defaults matched the guide. All 18 reference examples met the live
  schemas. On each backend, the three README requests produced MPEG-2 and
  MP2 in an MPEG program stream, a FLAC excerpt within 25 ms of 0.8 seconds,
  and a 480×180 PNG contact sheet.
- The older architecture premise about passthrough predates the retirement
  in step 02 and is outside this step's file list. The tool reference
  describes the current interface.

## Resume notes

None.
