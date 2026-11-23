---
id: 04-expanded-workflows
status: done
depends_on: [03-core-workflows]
touches:
  - server.py
  - mcp_tools/**
  - tests/**
  - requirements.txt
  - Dockerfile
  - scripts/test_docker.sh
  - docs/backend-notes.md
  - plans/sharpen-mcp/steps/04-expanded-workflows.md
lane: none
requirements: [R4]
gate: bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
evidence: gate passed 2026-11-23 (driver-verified)
claimed_by: codex cli-default
claimed_at: "2026-11-23T03:50:07Z"
---

# Deliver the expanded workflows

Implement the Expanded rows of the [catalog](../catalog.md) as distinct bounded workflows over shared server helpers. Group tests by operation family. Verify output limits, deterministic ordering, and repeat calls. Retain checks and supported behavior from earlier steps.

If a pinned backend lacks a capability, record the actual failing probe and safe alternatives. Block or obtain a documented disposition before claiming the row complete. Never expose a raw backend argument as an escape hatch. Keep documented backend capabilities true of the shipped Docker image.

## Verification

- The unchanged Docker gate passed all 22 tests with networking disabled.
  Context and whitespace checks passed.
- MCP stdio tests exercised all nine expanded tools. They checked clip order,
  mixed-size normalization, display rotation, contact-sheet samples, text cue
  timing, and a visible change from burned captions.
- The tests measured loudness, compared decoded channel samples, and checked
  waveform ranges and silence trimming. They also checked repeated outputs,
  the shared output budget, and rollback on a split output collision.
- The initial concat probe failed on non-monotonic AAC DTS at a clip boundary.
  The generated manifest now gives the priming packet one frame of space.
  The copy fixture passes with its original codecs and clip order.

## Resume notes

None.
