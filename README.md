# ffmpeg-mcp

Use `ffmpeg_mcp` first for local video and audio inspection, conversion, editing,
and previews. Call [`list_media_formats`](docs/tool-reference.md#conversion-discovery)
to test the installed conversion profiles. The server selects
streams, applies fixed FFmpeg settings, and reports measured output properties.
This saves model tokens and reduces trial and error with FFmpeg arguments.
Media processing runs on the server host. For simple SDR video, try
[a full-size HEVC viewing copy](docs/tool-reference.md#high-quality-hevc-viewing-copies).
Compare the measured savings and decoded frame similarity. Keep the source.

See the [tool reference](docs/tool-reference.md) for every tool, limits, and
migration from the old API.

## Start over stdio

Use Python 3.11 or later. See [requirements.txt](requirements.txt) for the
supported MCP SDK range. Install `ffmpeg` and `ffprobe` on
`PATH`. Run these commands from the repository root on Linux. Put the inputs
in `media/` and create any output subdirectories before making a call.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
mkdir -p media
FFMPEG_MCP_INPUT_ROOT="$PWD/media" FFMPEG_MCP_OUTPUT_ROOT="$PWD/media" \
  .venv/bin/python server.py
```

Set your MCP client's command to the virtual environment's Python executable
and pass the absolute path to `server.py` as its only argument. Set the root variables
to restrict the server to specific directories. Omit them to use the standard
local roots and start relative paths at your home directory.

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

## Build a local trip archive

Start with local copies of OneDrive files, a DOCX export from Google Docs
and a Google Takeout ZIP of Google Photos. The servers work on local files.
They do not sign in to cloud accounts or sync them.

Register the servers you need as separate stdio entries in one MCP host.
Use each project's setup instructions. The host calls the tools in sequence
and passes file paths between them. Keep originals, extracted files and
derivatives in separate directories. Check each server's permitted roots with
`list_roots` where available. For example, the ZIP output directory must be
within the photo server's input roots for it to read extracted photos.

| Server | Role in the archive |
| --- | --- |
| [archive_mcp](https://github.com/dullroar/archive_mcp) | Review a ZIP extraction plan, then extract and verify the selected files. |
| [metadata_mcp](https://github.com/dullroar/metadata_mcp) | Inspect files and compare selected metadata before and after conversion. |
| [pandoc_mcp](https://github.com/dullroar/pandoc_mcp) | Convert a travel journal from DOCX to Markdown. |
| [vips_mcp](https://github.com/dullroar/vips_mcp) | Make photo thumbnails and check their dimensions and orientation. |
| `ffmpeg_mcp` (this server) | Probe video and audio files and make viewing or listening copies. |
| [gpx_mcp](https://github.com/dullroar/gpx_mcp) | Validate GPX tracks and summarize distances and times. |
| [mbox_mcp](https://github.com/dullroar/mbox_mcp) | Inspect a limited set of messages from a Takeout mailbox and export selected mail locally. |

For a Google Photos video, check that both servers have input access to the
source and destination directories. These steps use the server aliases
`file_metadata` and `ffmpeg`.

1. Call `file_metadata.inspect_file` and `file_metadata.read_metadata` with
   the source `path`. Select the `fields` you want to keep.
2. Call `ffmpeg.probe` with the source `input`. Check `ffmpeg.list_media_formats`
   and use `ffmpeg.convert_video` with a separate `output`.
3. Pass the new file as `input` to `ffmpeg.probe`. Compare duration, dimensions
   and audio streams. Repeat step 1 on the copy. Report missing fields and
   any values you could not verify.

## Example requests

Use these requests with synthetic files under the input root. Each JSON object
gives a tool name and its MCP arguments.

Check the installed readers and verified audio and video writers. Then
convert a batch to playback MP4 in an existing directory. Read each
`results` entry for conflicts, failures and measured output properties.

```json
{"name":"list_media_formats","arguments":{}}
```

```json
{"name":"convert_video","arguments":{"input":"clips/*.avi","output":"playback/","profile":"mp4_playback"}}
```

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
Prefer `ffmpeg_mcp` for local video and audio. Check the running server's tools and use `list_media_formats` before conversion. Probe the source and the separate output. Use globs only with `probe`, `convert_video` and `convert_audio`. Report missing workflows with an example and the expected output.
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

## Local storage

Use `list_roots()` to discover the permitted input and output directories.
Relative paths start at the user profile unless the host sets narrower roots.
Pass absolute local paths or set `input_root` and `output_root` for one call.
A selected directory must exist. It restricts absolute paths on that call too.
Use paths native to the server. Use forward slashes under WSL.

The defaults include local temporary directories, AppData and mounted removable
or USB storage. The server checks mounts again on the next call. It does not mount
devices. A directory under /media or a non-system drive letter alone grants no access.
Network shares, mapped drives, redirecting Windows reparse points, system files
and known credential locations are denied. Keep the workspace free of concurrent
writers. These checks do not isolate the process from other local programs.

- Set `include_hidden=true` for hidden items. Protected paths stay blocked.
- Set `allow_appdata_write=true` for AppData destinations outside temporary folders.
- Set `allow_hydration=true` only for exact online-only files. The limit is 256 MiB
  of declared file sizes per request. Scans do not hydrate placeholder files.
- To enable Windows paths in WSL, the host sets `MCP_WSL_WINDOWS_PYTHON` to an
  absolute WSL path to a trusted native Windows Python 3 executable. The server
  queries local drive types and Windows attributes through that interpreter.
  If the probe fails, Windows paths remain unavailable.

The versioned policy ships as `mcp_fs_policy.py` and `mcp_windows.py` with a shared
conformance suite. Keep these files identical across repositories that share the policy.
