---
gist: "Read me when: choosing an FFmpeg tool, checking its arguments, or migrating a request from the old API."
---

# FFmpeg tool reference

Send the exact tool name and a JSON object of arguments to MCP `tools/call`.
Use `tools/list` to get the input schemas. The examples use synthetic local
paths. See the [README](../README.md#start-over-stdio) for setup.

## Conversion discovery

Check `tools/list` on the connected server. If `list_media_formats` or a
profile in the conversion schema is missing after an upgrade, check the
registered command and environment. Restart the server and refresh the
client's tool list. Use only profiles in the live schema.

Call `list_media_formats` with `{}` before you choose a conversion profile.
The check runs on this host and has a 30-second deadline. It uses private
temporary files. It does not open your media or write to your output folder.

- `inputs` lists permitted container readers that FFmpeg and ffprobe both
  report. Use `input_extensions` for examples. The `mov` reader includes MP4
  and 3GP. Check each source with `probe` because its codecs can vary.
- `profiles` maps each `convert_audio` and `convert_video` profile name to
  its tool, extension, stream requirements, default and batch flags, and
  `available` result. Only use a profile with `available: true`. The server
  encoded a short synthetic sample and checked the staged container and
  codecs with ffprobe. Video checks include audio. A silent source still
  gives a silent video. The sample cannot test every input or device.
- `outputs` lists verified output suffixes without the dot. For a failed
  profile, check `reason`. `sample_unavailable` means the server could not
  make or read the test input. The video test needs the FFmpeg color
  source, raw video and AVI support. Other codes describe the conversion
  failure. An unavailable reader listing fails the discovery call.
- `limits` gives file count, directory scan, input byte, output byte and
  aggregate duration limits for conversions.

## Common arguments and limits

- Call `list_roots` with no arguments to see the available local directories.
- Each media workflow requires `input`. It is a path string except for `join_clips`, which
  requires an ordered list. Every media workflow except `probe` also requires `output`.
  Use the extension shown for the chosen output. MP4 playback uses H.264
  with the medium preset, CRF 20, and yuv420p. When audio is present, it uses
  128 kb/s AAC at 48 kHz stereo.
- Relative paths start at your home directory unless the host sets
  `FFMPEG_MCP_INPUT_ROOT` or `FFMPEG_MCP_OUTPUT_ROOT`. The Docker image
  sets both to `/media`. Set `input_root` or `output_root` to select a narrower
  base for one call. Absolute paths must also stay within the selected roots.
  These rules cover all clips, subtitle files and generated channel names.
  Paths can contain up to 1,024 characters. Create output directories first.
  Publication requires a hard link or an atomic rename that cannot replace
  another file.
- `include_hidden`, `allow_hydration` and `allow_appdata_write` default to
  `false`. See the [README](../README.md) for the local storage policy.
- Inputs must be nonempty. Edits accept at most 1 GiB. The backend accepts ASF (WMV/WMA), AVI,
  MOV/MP4/3GP, Matroska/WebM, MPEG program and transport streams, WAV, FLAC, MP3,
  AAC, Ogg, and JPEG as regular media inputs. Each input can have up to 32
  streams and 100 chapters. The video limits are 3840 pixels on the long
  side, 2160 on the short side, and 60 fps.
- Use absolute stream indices from `probe`. Indices are integers from 0
  through 31. The schema default for an optional selector is `null`. This
  selects the default stream of that type, then the lowest eligible index
  if there is no default. Video selection excludes attached pictures. For
  video tools that accept `audio_index`, audio is optional when there is
  no audio stream and the selector is omitted. An explicit index must
  identify an eligible stream of the specified type. Selected audio must
  have one or two channels at up to 96 kHz.
- Use finite numeric seconds from the start of the input timeline. Start and
  end offsets range from 0 through 1,800 seconds. Positive lengths must be
  at least one microsecond. A range includes the start and excludes the end.
  Timed work needs usable duration information. The input and aggregate
  duration limit for edits is 1,800 seconds. Conversion batches and joins need known durations.
- Only `probe`, `convert_video` and `convert_audio` accept globs. Use `*` or `?` in the last
  path component. The server scans up to 4,096 directory entries and accepts
  up to 16 matches. For batch conversion, supply an existing directory as
  `output`. Each artifact keeps its input stem and uses the profile extension.
  For example, `{"input":"clips/*.avi","output":"playback/"}` with
  `convert_video` writes one MP4 per successful input. The same profile
  and stream selectors apply to every input. The server checks all target
  names before encoding. Names that differ only by case or Unicode
  normalization conflict. Review
  each result. A failed item does not roll back successful files.
- The server accepts two concurrent calls, with one native process at a time
  per call. The native job has up to 600 seconds, each ffprobe invocation up
  to 30 seconds, and captured native output up to 1 MiB per process. Staged
  outputs must stay below the remaining 512 MiB budget for the call.

## Large archive probes

Use `probe` for local videos of any length. Above 32 MiB a separate PyAV
process lets FFmpeg seek to late indexes. It can read up to 32 MiB, seek
256 times and inspect 32 streams in 30 seconds. Its JSON limit is 512 KiB.
A metered limit returns `resource_limit`. Check `media.io` for actual reads
and seeks. These samples always set `media.detection_partial`. They can omit
chapters, rotation and stream properties. Do not infer equality from matching
stream reports. Small inputs use ffprobe. Globs never hydrate cloud files.

## Results and errors

Read `structuredContent`. A successful single-file call returns `ok: true`
and the path of each input or output relative to its root. A write returns
`artifact` with measured size, container, streams, and duration when available.
A channel split returns these fields for each file in `artifacts`. Writes
report selected streams, discarded subtitle indices, and discarded chapter
IDs. A join gives this information in `sources`. Missing measurements can
be `null`.

Each successful probe returns `media.date_evidence`. Its `observations` list records
`creation_time`, `date` and `com.apple.quicktime.creationdate` from the
format and streams. Raw values and offsets come from the selected backend,
ffprobe or PyAV. A bounded probe can omit metadata.
The muxer or reader can normalize an original offset. Only explicit zoned
instants contribute to `disagreement`. Check `unresolved` and `omitted`
before comparing. `omitted` counts non-string values, nonprintable text and
values over 80 characters. `unresolved` counts observations without a UTC
instant. A container timestamp does not establish a capture date.

A glob returns `results` in sorted input order, even for one match. Check
`ok` on every entry. A write stages and verifies its output before publishing
it. Existing files are preserved. Profiles fix encoder settings and stream
selection rules. Check measured properties if you change backend builds.

A failed single request sets MCP `isError` and supplies `error.code` and
`error.message`. A failed item in a batch supplies the same error fields.

| Code | When it occurs |
| --- | --- |
| `hydration_required` | The exact input is available online only. Set `allow_hydration` to read it within the download limit. |
| `hydration_limit` | The requested online files exceed the download limit. |
| `invalid_input` | The arguments, path, stream selection, or requested range fail validation. Unknown fields also fail validation. |
| `conflict` | An output exists, inputs map to the same output, or both job slots are busy. Use a new destination for an output conflict. Retry a busy call later. |
| `unsupported_capability` | A required backend feature is absent, or the input is incompatible with the requested profile. |
| `native_failure` | A native operation fails, reaches a resource limit, or produces an unusable result. |

## High quality HEVC viewing copies

Call `list_media_formats` first. Use `convert_video` with
`{"input":"clip.mov","output":"copies/clip.mp4","profile":"mp4_hevc"}`.
Probe both files. The profile uses libx265, CRF 20, medium speed, the
`hvc1` tag and fast start. It keeps the frame size and passes through
frame timing. It copies AAC or encodes other audio to AAC at 192 kb/s.
Check the actual duration, color, frame count and audio parameters.
The profile checks declared frame counts when available.

Use simple 8-bit yuv420p SDR sources with known duration, even dimensions,
one video and at most one audio track. Keep HEVC, AV1, VP9, chapters,
extra streams, interlaced video, rotation and HDR out of this workflow.
The checks use probe data. They cannot detect all in-band metadata.

`comparison.ssim` is the mean structural similarity over overlapping
decoded video. A score near 1 indicates similar frames. It is not a
percentage of quality or a check of sound or metadata. Review motion,
detail, sync and player support. Check `audio_copied` and `bytes_saved`.
Savings can be negative. Keep original metadata separately and include
its storage in the comparison. Never use a score as permission to delete.

## Core tools

All arguments and defaults below are in addition to the common path and
stream rules. An example shows an MCP arguments object.

| Tool | Use this when and example | Defaults, limits, and result |
| --- | --- | --- |
| `probe` | Inspect a file before editing. `{"input":"sample.mkv"}` | Accepts a file or glob. Returns `media` with the container, time, size, streams, and chapter IDs. Video streams include coded and display dimensions when available. An unreadable file can return `native_failure`. |
| `convert_video` | Convert an old AVI for legacy playback. `{"input":"old.avi","output":"legacy.mpg","profile":"mpeg2_ps"}` | The default `mp4_playback` writes H.264 MP4 with optional AAC stereo. [`mp4_hevc`](#high-quality-hevc-viewing-copies) writes a full-size HEVC viewing copy for simple SDR video. `mpeg2_ps` writes `.mpg` with MPEG-2 video at 25 fps, fitted within 720×576 at a 2 Mb/s video target, and optional 192 kb/s MP2 at 48 kHz stereo. Accepts `video_index` and `audio_index`. A mismatched extension gives `invalid_input`. |
| `convert_audio` | Archive WAV files as FLAC. `{"input":"raw/*.wav","output":"encoded/"}` | Default `flac_lossless` writes `.flac` and preserves sample rate and channel count. It requires supported integer PCM or FLAC up to 24 bits. An incompatible source gives `unsupported_capability`. Use `mp3_podcast` for 128 kb/s, 48 kHz stereo `.mp3`. Accepts `audio_index`. |
| `extract_audio` | Save a section of one audio stream. `{"input":"interview.mp4","output":"excerpt.flac","start_seconds":1.4,"duration_seconds":0.8}` | Accepts `audio_index`. The default `flac_lossless` writes 16-bit, 48 kHz stereo FLAC from the decoded source. `mp3_podcast` writes the MP3 profile above. `start_seconds` defaults to 0. A `null` or omitted `duration_seconds` uses the rest of the stream. A range outside the selected stream gives `invalid_input`. |
| `compress_video` | Make a sharing copy. `{"input":"sample.mp4","output":"share.mp4"}` | The only profile and default is `mp4_share`. It writes H.264 MP4 with optional AAC, using CRF 28 and a fit within 1280×720 with no upscale. Accepts `video_index` and `audio_index`. Read the measured size and dimensions. This quality profile gives no fixed target size. |
| `generate_thumbnail` | Save a still at a selected time. `{"input":"sample.mp4","output":"still.jpg","timestamp_seconds":1.4}` | `timestamp_seconds` is required. Accepts `video_index`. Writes the first available frame at or after that time as a JPEG within 1280×1280, with no upscale. If there is no frame, the call returns `invalid_input`. |
| `trim_media` | Cut an accurately timed clip. `{"input":"sample.mp4","output":"clip.mp4","start_seconds":1.4,"end_seconds":2.2}` | Both time fields are required. Accepts `video_index` and `audio_index`. Re-encodes video to playback MP4, or audio-only input to 16-bit 48 kHz PCM WAV. Reports the requested range and measured duration. Invalid ranges and extensions give `invalid_input`. |
| `resize_video` | Fit a portrait clip into a 720p frame with black padding. `{"input":"portrait.mp4","output":"framed.mp4","mode":"pad"}` | Defaults to 1280×720 and `fit`. `fit` preserves display aspect and uses even dimensions. `pad` fills the exact box. Resizing can enlarge the source. `width` and `height` must be even integers from 64 through 1920 with area at most 2,073,600 pixels. Writes playback MP4. Accepts `video_index` and `audio_index`. An invalid box gives `invalid_input`. |
| `remux_video` | Move compatible streams from MKV into MP4 without re-encoding. `{"input":"sample.mkv","output":"copy.mp4"}` | The only profile and default is `mp4_copy`. Copies H.264 video and optional AAC audio into MP4 and preserves display geometry. Accepts `video_index` and `audio_index`. Incompatible codecs give `unsupported_capability`. Use `convert_video` if the source needs re-encoding. |

## Expanded tools

| Tool | Use this when and example | Defaults, limits, and result |
| --- | --- | --- |
| `join_clips` | Assemble takes in the supplied order. `{"input":["first.mp4","second.mp4"],"output":"joined.mp4"}` | Requires 2–8 clips with the same audio presence. Selects default streams for each clip. Default `mode: "normalize"` writes playback MP4 with 1280×720 padded video at 25 fps and optional stereo AAC. `copy` requires compatible H.264 and optional AAC, matching stream layouts and parameters, and suitable packet timing. An incompatible copy returns `unsupported_capability`. |
| `normalize_audio` | Level speech before publication. `{"input":"speech.wav","output":"leveled.wav"}` | The only preset and default is `speech`. It uses two passes with targets of −16 LUFS integrated loudness, 7 LU loudness range, and −1.5 dBTP true peak. Accepts `audio_index`. Writes 16-bit 48 kHz PCM WAV with the selected channel count. Returns before and after measurements. Unmeasurable input, such as silence, can give `invalid_input`. |
| `create_contact_sheet` | Review sampled frames together. `{"input":"sample.mp4","output":"sheet.png"}` | Defaults to 3 `columns` and 2 `rows`. Each must be an integer from 1 through 6, with at most 24 cells. Accepts `video_index`. Writes one PNG with 160×90 cells sampled across the video. Invalid grid sizes give `invalid_input`. |
| `rotate_video` | Correct a sideways video. `{"input":"sideways.mp4","output":"upright.mp4","turn":"clockwise_90"}` | Requires `turn` of `clockwise_90`, `half_turn`, or `counterclockwise_90`. Applies the turn after the source display rotation. Accepts `video_index` and `audio_index`. Writes playback MP4 with the turn applied to the pixels. Other turn values give `invalid_input`. |
| `extract_subtitles` | Save one embedded text track. `{"input":"sample.mkv","output":"captions.srt","subtitle_index":3}` | Requires `subtitle_index`. Reads SubRip, WebVTT, or MOV text streams and writes plain SRT up to 1 MiB. The result marks the treatment as `plain_text`. Bitmap tracks and other unsupported codecs give `unsupported_capability`. |
| `burn_subtitles` | Make captions part of the video. `{"input":"sample.mp4","output":"captioned.mp4","subtitles":"captions.srt"}` | Requires a local UTF-8 `.srt` path under the input root. Use numbered cues with increasing times within each cue and text. The file may have up to 1 MiB. Accepts `video_index` and `audio_index`. Writes playback MP4 with captions in the pixels. Malformed SRT gives `invalid_input`. The backend needs the subtitle filter and fonts. |
| `split_audio_channels` | Save the left and right channels of a recording. `{"input":"stereo.wav","output":"take.wav"}` | Default `mode: "split"` writes `take-left.wav` and `take-right.wav`. `mono` writes `take.wav` with an equal mix of both channels. Accepts `audio_index`. Both modes write mono 16-bit 48 kHz PCM WAV and require stereo input. An incompatible layout gives `invalid_input`. |
| `create_waveform` | Preview the shape of a short recording. `{"input":"speech.wav","output":"wave.png","duration_seconds":2}` | Defaults to `start_seconds: 0`, width 640, and height 160. An explicit `duration_seconds` ranges from one microsecond through 60 seconds. A `null` or omitted value uses up to 60 seconds of the remaining stream. Width is 160–1920 and height 64–480, both integers. Accepts `audio_index`. Writes one PNG and reports the processed range. An out-of-range request gives `invalid_input`. |
| `trim_silence` | Remove quiet edges from a voice clip. `{"input":"speech.wav","output":"clean.wav","edges":"both"}` | `edges` defaults to `both` and also accepts `leading` or `trailing`. Accepts `audio_index` and requires a known duration of at most 60 seconds. Uses a −45 dB activity threshold and a 20 ms minimum activity period. Keeps interior pauses. Writes 16-bit 48 kHz PCM WAV and reports original, final, and removed seconds. A range with no qualifying audio can give `invalid_input`. |

## Migrate old requests

`ffmpeg_passthrough` is retired. Use `trim_media` for cuts, `join_clips` to
assemble clips, or `remux_video` for compatible stream copy. Use the typed
tool above for each other supported operation.

| Old input | Current request |
| --- | --- |
| `convert_video` with `output_format: "mp4"` or `quality_preset` | Use `profile: "mp4_playback"` or omit it. Use `profile: "mpeg2_ps"` with a `.mpg` output for legacy MPEG. |
| `convert_audio` with `output_format: "mp3"` and a `bitrate` | Use `profile: "mp3_podcast"` and a `.mp3` output. The profile uses 128 kb/s. Use `flac_lossless` for supported lossless conversion. |
| `extract_audio` with `timestamp: "30"` and `duration: "60"` | Use `start_seconds: 30` and `duration_seconds: 60`. Choose `mp3_podcast` for MP3, or use the default FLAC profile. |
| `generate_thumbnail` with `timestamp: "00:02:30"` | Use the required `timestamp_seconds: 150` and a `.jpg` output. |
| `compress_video` with `output_format`, `quality_preset`, or `max_bitrate` | Use a `.mp4` output and `profile: "mp4_share"` or omit the profile. Read the resulting size. |
| A glob on another tool or a new output directory | Use a literal input on single-file tools. For a batch, create the directory and use `convert_video` or `convert_audio`. Use `probe` for batch inspection. |

### Verified thumbnails

`generate_thumbnail` returns `requested.timestamp_seconds` and the selected
frame's `actual.timestamp_seconds`, `actual.width` and `actual.height`.
Times use the input timeline from the start of the media. Dimensions include
display rotation. The server decodes the staged JPEG with the MJPEG decoder
and checks the frame count and dimensions before publication. It never replaces
the destination. For a `.jpg` or `.jpeg` input, `probe` tries this decoder
if ffprobe returns `native_failure`. A single still can have no duration.
A probe glob can include it.

Check `error.stage` for source inspection (`source_probe`), frame selection
(`seek`), encoding (`encode`), readback (`derivative_probe`) or publication
(`publish`). Invalid tool arguments can fail before these stages.
