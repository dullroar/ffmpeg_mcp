---
gist: "Read when: adding an FFmpeg workflow or changing which tools accept batches."
---

# Bounded tools for media workflows

**Decision.** Expose typed tools with named profiles for common media workflows.
Expand input globs only in tools that document batch support. Keep per-file
output naming deterministic. Do not accept arbitrary FFmpeg arguments through
MCP. The [tool reference](../tool-reference.md#migrate-old-requests) maps
previous passthrough requests to supported tools.

**Contradicted by.** Exposing arbitrary FFmpeg flags or adding a parameter for
every native option.
