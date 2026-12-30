---
gist: "Read when: tempted to reimplement codec, container or filter-graph behavior in Python, or to change how command output and errors are returned."
---

# Delegate media processing to FFmpeg

**Decision.** The server validates requests and builds commands. FFmpeg handles codecs, containers and filter graphs. The server reads media properties with ffprobe. It uses FFmpeg to decode and verify staged JPEG thumbnails. Callers receive [measured properties or structured errors](../tool-reference.md#results-and-errors). The server keeps raw command output internal.

**Boundary.** The server assumes FFmpeg is installed on the host. It is not a media library, job queue, or sandbox for arbitrary untrusted command execution.
