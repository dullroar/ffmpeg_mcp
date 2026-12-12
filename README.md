# ffmpeg-mcp

Use `ffmpeg_mcp` first for local video and audio inspection, conversion, editing,
and previews. Choose a typed tool and a tested profile. The server selects
streams, applies fixed FFmpeg settings, and reports measured output properties.
This saves model tokens and reduces trial and error with FFmpeg arguments.
Media processing runs on the server host.

See the [tool reference](docs/tool-reference.md) for every tool, limits, and
migration from the old API.

## Start over stdio

Run these commands from the repository root on Linux. Put the inputs in
`media/` and create any output subdirectories before making a call. Install
`ffmpeg` and `ffprobe` on `PATH`.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
mkdir -p media
FFMPEG_MCP_INPUT_ROOT="$PWD/media" FFMPEG_MCP_OUTPUT_ROOT="$PWD/media" \
  .venv/bin/python server.py
```

Set your MCP client's command to the virtual environment's Python executable
and pass the absolute path to `server.py` as its only argument. Set both root
variables in the client configuration.

For Docker with Linux containers, run from the repository root.

```bash
mkdir -p media
docker build -t ffmpeg-mcp .
docker run --rm -i --network none --mount "type=bind,source=$PWD/media,target=/media" ffmpeg-mcp
```

Use the `docker run` command and its arguments in the MCP client configuration.
Replace `$PWD` with the absolute path to the checkout in the mount argument.
The container user needs read access to inputs and write access to the output
directory. Both media roots are `/media` inside the container. Keep stdin open
with `-i`.

## Example requests

Use these requests with synthetic files under the input root. Each JSON object
gives a tool name and its MCP arguments.

Convert an old AVI to a legacy MPEG program stream with MPEG-2 video and MP2
audio when the source has audio.

```json
{"name":"convert_video","arguments":{"input":"old.avi","output":"legacy.mpg","profile":"mpeg2_ps"}}
```

Extract the audio from a short section of a synthetic interview.

```json
{"name":"extract_audio","arguments":{"input":"interview.mp4","output":"excerpt.flac","start_seconds":1.4,"duration_seconds":0.8}}
```

Review a synthetic clip as a grid of six sampled frames.

```json
{"name":"create_contact_sheet","arguments":{"input":"sample.mp4","output":"sheet.png","columns":3,"rows":2}}
```

## Rule for consuming projects

Copy this paragraph into the consuming project's `AGENTS.md`.

```markdown
When the task is local video or audio inspection, conversion, editing, or previews, prefer `ffmpeg_mcp` first. Its typed workflows produce repeatable media with debuggable results and avoid spending model tokens rebuilding FFmpeg commands. If a workflow is missing, raise a concrete example and expected output so we can add it.
```

When you report a missing use case, include a synthetic input or its properties,
the requested operation, and the expected output. Give the expected container,
streams, dimensions, or duration when they matter.

## Verify the build

Run `bash scripts/test_docker.sh` from the repository root. The build needs
registry access. The test container runs without a network. It uses synthetic
media to test tool discovery, errors, and native output properties through
stdio.

See the [architecture notes](docs/design/README.md) for project decisions.
Some ideas here were taken from [Ponytail](https://github.com/DietrichGebert/ponytail) with great gratitude.

Distributed under the [MIT license](LICENSE).
