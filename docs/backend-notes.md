---
gist: "Read me when: selecting bounded media profiles, implementing the tool catalog, or reproducing native backend checks."
---

# FFmpeg backend evidence

This is the R1 record for the [tool catalog](../plans/archive/sharpen-mcp/catalog.md).
The API names, defaults, and limits below are decisions for implementation. The
measurements describe the synthetic files in the recipe.

## Builds and sources

On 2026-11-22 the repository Dockerfile built on Linux amd64 from
`python:3.12-slim-bookworm`. Both FFmpeg and ffprobe reported
`5.1.9-0+deb12u1`. The relevant library versions were libavcodec 59.37.100,
libavformat 59.27.100, and libavfilter 8.44.100. The image is the acceptance
baseline. The Dockerfile uses a mutable image tag and Debian package sources.
Recheck versions and capabilities after each build.

The encoder, muxer and filter inventory commands produced 227, 187 and 535
lines respectively, including headers. The recipe prints the relevant
entries. The Docker configuration includes libx264, libmp3lame, libass and
fontconfig. The burn test confirmed that the image can render text with its
installed fonts. An available encoder and muxer do not establish compatibility
on their own. The profile table lists combinations tested together.

The host man pages were from FFmpeg 6.1.1-3ubuntu5. Read these sections with
`man ffmpeg`, `man ffprobe`, `man ffmpeg-formats` and `man ffmpeg-filters`.
The online manuals can describe newer options. Use the tested build to resolve
differences. The Ubuntu host reported FFmpeg and ffprobe 6.1.1-3ubuntu5.
On that host, the Docker fixture command with `-metadata:s:v:0 rotate=90`
did not write a display matrix. The host fixture uses `-display_rotation 90`
as an input option. Media tools read the matrix with ffprobe.

| Primary reference | Relevant sections |
| --- | --- |
| [FFmpeg CLI](https://ffmpeg.org/ffmpeg.html) | Stream selection, Stream specifiers, Main options for `-ss` and `-t`, Video options for autorotation, Advanced options for `-map`, `-map_chapters` and accurate seek |
| [ffprobe](https://ffmpeg.org/ffprobe.html) | Main options for stream, frame, packet, format and chapter fields, Writers for JSON |
| [FFmpeg formats](https://ffmpeg.org/ffmpeg-formats.html) | concat demuxer and safe mode, image2 muxer, MPEG program stream muxers, MOV/MP4 muxers |
| [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html) | Filtergraph syntax and escaping, scale, pad, setsar, fps, tile, transpose, subtitles, pan, loudnorm, showwavespic, silenceremove, areverse and concat |

## Shared contract for implementation

- Use local paths under configured roots. Apply the plan's path and dispatch
  rules. Use server-generated staging names for filter inputs and concat
  manifests. Supply no caller text to a native filter expression or manifest.
  Resolve artifact collisions before any write.
- Limit each edit input to 1 GiB. See [large probes](tool-reference.md#large-archive-probes) for read limits. Limit single-file duration to 1,800 seconds, coded
  video to 3840×2160 or 2160×3840 at 60 fps, and selectable audio to mono or
  stereo at up to 96 kHz. Limit each input to 32 streams and 100 chapters.
  Reject timed work if the selected stream and container give no usable time
  bounds. Use a finite bound on decoded work even if a header is incorrect.
- Limit a batch to 16 files, a join to 8 clips, and each call to 1,800 seconds of
  aggregate input duration. Process batches in sorted path order and join
  clips in supplied order. Limit each call to 600 seconds of wall time and
  512 MiB of staged outputs. Limit native jobs to two concurrent processes
  and one process per call. Bound captured native output to 1 MiB per process.
  For waveform and silence trim, limit the processed range to 60 seconds.
  These are initial service limits. The media probes do not measure resource ceilings.
- Above 32 MiB, the read-only `probe` tool uses PyAV with byte, seek,
  stream and time limits. Treat its stream inventory as partial.
  For smaller inputs and edit checks, probe with `ffprobe -v error -of json -show_format -show_streams -show_chapters`.
  Read `format_name`, `start_time`, `duration`, `size`, stream `index`,
  `codec_type`, `codec_name`, `disposition`, dimensions, sample aspect ratio,
  time base, frame rate, audio sample rate, channels, layout and display-matrix
  rotation. Return unavailable fields as null. Use video stream duration or
  decoded frame timing for video bounds when available. Container duration can
  include other streams and mux overhead. Interpret rotation and sample aspect
  ratio before sizing. Report coded and display geometry separately.
- Select by absolute ffprobe index, with integer selectors from 0 through 31.
  Validate the stream type and reject attached pictures for video. For omitted
  selectors, choose the default-disposition stream of the correct type, then
  the lowest eligible index. Audio is optional on video outputs. An explicit
  absent or wrong-type selector is invalid. Map only these streams. Drop
  chapters with `-map_chapters -1` on media outputs. Report selected indices,
  discarded subtitle indices and discarded chapter IDs per input. Report when
  subtitle content becomes pixels or plain text.
- Time offsets are finite numbers in seconds, from 0 through 1,800, relative
  to the input timeline start. Ranges are start-inclusive and end-exclusive.
  Require a positive length and an end within the source bounds. Transcode
  through accurate seek and use measured output duration. For image extraction
  choose the first decoded frame at or after the offset. Fail when no frame
  exists, even if the native tool returns zero.
- For a successful write, return the relative artifact path, measured size,
  container, stream properties, and duration when present. Publish staged
  outputs only after verification. Include requested and measured values for
  operations with time, geometry or loudness targets. Return per-file batch
  outcomes. Use `invalid_input`, `unsupported_capability`, `conflict` and
  `native_failure` for invalid values, unavailable backend features, output
  collisions and native processing failures respectively.

## Output profiles

| Profile | Fixed output | Rules |
| --- | --- | --- |
| `mp4_playback` | MP4, libx264 H.264, yuv420p, AAC-LC at 128 kb/s and 48 kHz stereo if audio exists | Medium preset, CRF 20, faststart. Apply input display rotation during decoding. Use even dimensions. |
| `mp4_hevc` | MP4, libx265 HEVC, hvc1, yuv420p, optional AAC | Medium preset, CRF 20. Check the staged copy with ffprobe and the FFmpeg SSIM filter. See [input limits](tool-reference.md#high-quality-hevc-viewing-copies). |
| `mpeg2_ps` | `.mpg`, `vob` muxer for MPEG-2 program stream, MPEG-2 video yuv420p, MP2 at 192 kb/s and 48 kHz stereo if audio exists | 25 fps, 2 Mb/s video target, even dimensions within 720×576. Fit to this bound and preserve aspect. Use generic program stream settings. |
| `flac_lossless` | FLAC with original mono or stereo layout and sample rate | For lossless conversion accept integer PCM or FLAC up to 24 bits. Use s16 up to 16 bits or s32 with 24 significant bits above that. Decoded sample equality is the acceptance check. Audio extracted from lossy sources can use FLAC with fixed s16 output at 48 kHz stereo. |
| `mp3_podcast` | MP3, libmp3lame, 128 kb/s, 48 kHz stereo | Use a fixed bitrate. Account for encoder delay in measured duration. |
| `mp4_share` | MP4 with the `mp4_playback` codecs, pixel and audio formats | Medium preset, CRF 28 and aspect-preserving fit within 1280×720 with no upscale. Report output bytes and dimensions. A quality profile gives no fixed byte ceiling below the service limit. |
| `mp4_copy` | MP4, stream-copy H.264 video and optional AAC audio, faststart | Preflight codec, stream parameters and target muxing. Confirm output streams and preserve the display matrix. Copy may change packet time bases or container metadata. |
| `wav_pcm` | WAV, signed 16-bit PCM at 48 kHz | Use the selected mono or stereo layout for analysis and silence trim. Channel split outputs mono. |

## Tool schemas and output checks

Each write takes a typed local input and explicit output of the required
extension. Batch conversion takes a local glob and output directory. Time and
selector fields use the rules above. The commands in the recipe are native
examples of these choices. Some resize and filter examples use smaller targets
to keep the corpus small.

| Tool | Parameters and defaults | Backend and result check |
| --- | --- | --- |
| `probe` | Input file or bounded local glob | Use ffprobe JSON or the bounded PyAV report. Check `media.detection_partial`. The fixture has video 0, mono audio 1, default stereo audio 2, SRT 3 and one chapter. |
| `list_media_formats` | No arguments | Check the readers in FFmpeg and ffprobe. Test the conversion profiles with temporary samples. Check each profile's `available` flag, even when another profile uses the same extension. |
| `convert_video` | `profile=mp4_playback\|mpeg2_ps\|mp4_hevc`, default playback, optional video and audio indices, optional batch | Select and encode explicitly. AVI → MPEG PS produced MPEG-2/yuv420p and stereo MP2. See duration checks below. |
| `convert_audio` | `profile=flac_lossless\|mp3_podcast`, default FLAC, optional audio index, optional batch | 16- and 24-bit FLAC matched decoded PCM exactly. MP3 was 48 kHz stereo, 3.024 s for the 3 s source. |
| `extract_audio` | Optional audio index and FLAC or MP3 profile, default FLAC. `start_seconds=0`, optional `duration_seconds` to limit the remainder | Explicit audio map and input `-ss` with output `-t`. Stereo index 2, 1.4 s offset and 0.8 s length gave 0.799833 s of FLAC. |
| `compress_video` | `profile=mp4_share`, optional video and audio indices | Fit and CRF encode. The small target test made 160×90 and 53,982 bytes from a 314,856-byte AVI. Compare bytes on this fixture and report actual bytes for all outputs. |
| `generate_thumbnail` | Required `timestamp_seconds`, optional video index, JPEG with longest dimension at most 1280 | Accurate seek, one frame, MJPEG and image2 single-file mode. 1.4 s gave 320×180. 9 s returned native success with no file. |
| `trim_media` | `start_seconds` and `end_seconds` required, optional video and audio indices. Use playback profile for video or PCM WAV for audio-only | Decode and re-encode. At 1.4–2.2 s the MP4 measured 0.800 s and began with the expected blue frame. |
| `resize_video` | Even integer width and height from 64 through 1920, at most 2,073,600 pixels. Defaults 1280×720 and `mode=fit`; also accept `pad`. Optional video and audio indices | Scale in display orientation and write square pixels. Fit stays within the box. Pad centers the fitted image on a black canvas of the requested size. Derive even fit dimensions from display aspect if input pixels are non-square. The rotated portrait test gave a 100-pixel-wide image centered in a 320×180 canvas. |
| `remux_video` | `profile=mp4_copy`, optional video and audio indices | H.264/AAC from Matroska to MP4 with `-c copy`. Decoded stream hashes matched. An MP4-to-MP4 copy preserved a 90° display matrix. No time clipping option. |
| `join_clips` | 2–8 ordered inputs, `mode=normalize\|copy`, default normalize | Copy uses a server-authored concat manifest and `-safe 1` with relative staging names. Require matching selected stream order, codecs, codec configuration, time bases, display metadata and audio layout. Normalize uses playback at 1280×720 padded, 25 fps, square pixels, and 48 kHz stereo, with each timeline starting at zero. Require the same audio presence across inputs. This test gave 6.058 s for copy and 6.059 s for normalized join. |
| `normalize_audio` | `preset=speech`, optional audio index, WAV | Two-pass loudnorm with -16 LUFS, 7 LU range and -1.5 dBTP limit. Measure printed numeric fields, reject non-finite measurements, request linear gain and allow FFmpeg dynamic fallback. Measure final output. The synthetic tone changed from -23.15 to -16.05 LUFS and measured -13.84 dBTP. |
| `create_contact_sheet` | `columns` 1–6, `rows` 1–6, at most 24 cells. Defaults 3×2. Optional video index | Even samples over the selected stream duration, one image, 160×90 aspect-fit padded cells. Use server-authored fps/scale/pad/tile. The 2 fps example sampled six frames over 3 s and gave 480×180 PNG. |
| `rotate_video` | `turn=clockwise_90\|half_turn\|counterclockwise_90` required, optional video and audio indices | Apply turn to the display-oriented frame with transpose or two flips. Re-encode and verify output has no nonzero rotation matrix. A 90° matrix on 320×180 reported portrait display size. Autorotation followed by a clockwise turn gave 320×180 with no rotation tag. |
| `extract_subtitles` | Required subtitle index and fixed SRT output | Allow probed subrip, WebVTT and mov_text. Map one text track and use the SRT encoder. Compare cue text and time. Styling is discarded. Reject bitmap tracks. |
| `burn_subtitles` | Required external local UTF-8 `.srt`, optional video and audio indices | Require libass and working fonts. Copy and validate a subtitle file of at most 1 MiB into a generated staging name. Render with the subtitles filter. Verify video output and visible change on the cue fixture. The service profile accepts SRT. |
| `split_audio_channels` | Optional audio index, `mode=split\|mono` default split, WAV | Require stereo. Use pan to write one output per channel or the equal-weight mono mix. Verify channels with decoded samples and publish split artifacts as a group. |
| `create_waveform` | Optional audio index, `start_seconds=0`, optional `duration_seconds` up to 60. Integer width 160–1920 and height 64–480, defaults 640×160 | Apply the range before showwavespic. Use one composite waveform and fixed PNG encoding, with no caller filter settings. Verify one image and exact dimensions. |
| `trim_silence` | Optional audio index, `edges=both\|leading\|trailing` default both. At most 60 s input | Use silenceremove with -45 dBFS start threshold and 20 ms minimum activity. For trailing trim, reverse and apply the leading trim, then reverse again. Preserve interior pauses. Reject all-silent output. Return original and final duration and removed duration. |

## Expanded workflow details

- Pass the ordered paths as the `input` array for `join_clips`. Copy mode
  requires matching stream order, selected codec configuration, time bases,
  and display metadata. The concat manifest adds one AAC frame at each
  boundary with audio to give the next clip's priming packet room. This can
  add a small gap. Use normalize mode when the copy preflight fails or when
  each clip needs a common display size or audio layout.
- For `split_audio_channels` with `mode="split"`, an `output` of
  `channels.wav` writes `channels-left.wav` and `channels-right.wav`.
  The response lists the left artifact first. The service checks both files
  before publication and removes its first file if the second path collides.
  With `mode="mono"`, the service writes the requested path.
- For `burn_subtitles`, the `subtitles` argument names the separate local
  SRT file. For `create_waveform`, omitting `duration_seconds` processes
  up to the first 60 seconds after `start_seconds`.

## Measurements and limits

- Legacy PS began at about 0.53 s in the container clock. ffprobe reported
  2.976 s for the container and 2.720 s for the video stream. Decode and count
  video frames for this fixture. It gave 75 frames at 25 fps, or 3.000 s of
  presentation. Expect exactly 75 frames and 25 fps, and allow ±0.10 s on
  container duration. Check the program stream and codec identities separately.
- Use ±one video frame plus one audio codec frame for duration checks on
  this continuous 25 fps trim fixture where both streams are present. Use
  ±0.025 s for the 0.8 s FLAC extraction and ±0.10 s for the two-clip joins.
  Check decoded color at the requested offset as well as duration. Both
  trim variants displayed blue first, but the copy output kept a keyframe
  flagged `KD` at -0.400 s. Its edit list hid preroll and ffprobe showed
  0.821 s. Copy is keyframe-limited and is outside the accurate trim API.
- The subtitle text matched across SubRip, WebVTT and mov_text. SubRip in
  Matroska shifted the cue from 1200–2000 ms to 1221–2021 ms because of the
  mux timeline offset. Allow ±25 ms for these cue checks. The burn test
  changed 219 luma pixels by more than 32 at 1.4 s. Require a visible
  change in at least 100 pixels on this synthetic frame. The fixture's video
  output kept input streams 0 and 2, and omitted subtitle stream 3 and the one
  input chapter.
- Compare exact image dimensions and channel counts. For the portrait pad
  fixture allow ±2 pixels in fitted width to account for even scaling.
  Docker gave 100 pixels at columns 110–209. The host gave 102 pixels at
  columns 108–209. The yuv420p pad aligns the left edge to an even column,
  which can move the content center by one pixel.
  Compare FLAC and channel splits by decoded samples. Allow one signed
  16-bit sample unit of error on the mono mix. Require no loss of interior
  silence on the trim fixture, and allow ±0.05 s around its 1.5 s expected
  result. It measured 1.499396 s in Docker and 1.459396 s on the host,
  both from 2.500000 s.
- Measure loudness from the PCM output. Use ±0.5 LU for the synthetic tone
  and require true peak at or below -1.5 dBTP. Require actual measurements
  for other inputs. Codec, frame-rate, geometry and audio-layout checks
  should use decoded properties or ffprobe JSON. Encoded file sizes in this
  record are observations for this build.

| Probe | Docker exit | Diagnostic or result |
| --- | --- | --- |
| Copy SubRip to MP4 | 1 | `Could not find tag for codec subrip in stream #1, codec not currently supported in container` |
| Encode a text subtitle as DVD bitmap | 1 | `Subtitle encoding currently only possible from text to text or bitmap to bitmap` |
| Encode MPEG-2 at 13 fps | 1 | `MPEG-1/2 does not support 13/1 fps` |
| Request a thumbnail at 9 s from a 3 s clip | 0 | No output file |

This plan omits embedded subtitles from video outputs and exposes separate text
extraction and SRT burn. Bitmap-to-text conversion would require OCR. The
MPEG-2 profile fixes a tested frame rate. The service must check time bounds
and artifact existence.

## Reproduce the probes

Build from the repository root. Extract the marked recipe into an offline
container. All input media and outputs are temporary.

```sh
docker build -t ffmpeg-mcp-backend-evidence:01 .
awk '/^# BEGIN BACKEND PROBE$/{inside=1; next} /^# END BACKEND PROBE$/{inside=0} inside' docs/backend-notes.md |
  docker run --rm --pull never --network none -i ffmpeg-mcp-backend-evidence:01 sh -s
```

```sh
# BEGIN BACKEND PROBE
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

ffmpeg -version
ffprobe -version | head -1
for inventory in encoders muxers filters; do
  ffmpeg -hide_banner "-$inventory" > "$inventory.txt"
  wc -l "$inventory.txt"
  awk '$2 ~ /^(libx264|aac|mpeg2video|mp2|flac|libmp3lame|pcm_s16le|pcm_s24le|png|mjpeg|srt|mov_text|mpeg|vob|mp4|matroska|mp3|wav|image2|scale|pad|setsar|fps|tile|transpose|subtitles|pan|loudnorm|showwavespic|silenceremove|areverse|concat)$/ {print}' "$inventory.txt"
done

ff() { ffmpeg -nostdin -hide_banner -loglevel error -xerror -n -filter_threads 1 -filter_complex_threads 1 "$@"; }
probe() { ffprobe -v error -of json -show_format -show_streams -show_chapters "$1"; }
printf '%s\n' '1' '00:00:01,200 --> 00:00:02,000' 'Synthetic caption' > captions.srt
printf '%s\n' 'WEBVTT' '' '00:01.200 --> 00:02.000' 'Synthetic caption' > captions.vtt
printf '%s\n' ';FFMETADATA1' '[CHAPTER]' 'TIMEBASE=1/1000' 'START=0' 'END=3000' 'title=Fixture' > chapters.txt
ff -f lavfi -i color=red:s=320x180:r=25:d=3 -f lavfi -i sine=f=440:r=48000:d=3 \
  -vf "drawbox=color=blue:t=fill:enable='gte(t,1.2)'" -c:v mpeg4 -c:a pcm_s16le old.avi
ff -f lavfi -i 'aevalsrc=0.05*sin(2*PI*440*t)|0.09*sin(2*PI*880*t):s=48000:d=3:c=stereo' stereo.wav
ff -i old.avi -i stereo.wav -i captions.srt -f ffmetadata -i chapters.txt \
  -map 0:v -map 0:a -map 1:a -map 2:s -map_chapters 3 \
  -disposition:a:0 0 -disposition:a:1 default -c:v libx264 -g 25 -sc_threshold 0 -bf 0 \
  -pix_fmt yuv420p -c:a aac -c:s srt multi.mkv
ff -i multi.mkv -map 0:0 -map 0:2 -map_chapters -1 -c copy -movflags +faststart copy.mp4
if ffmpeg -hide_banner -h full | grep -q '^-display_rotation '; then
  ff -display_rotation 90 -i copy.mp4 -map 0:v -map 0:a -c copy rotated.mp4
else
  ff -i copy.mp4 -map 0:v -map 0:a -c copy -metadata:s:v:0 rotate=90 rotated.mp4
fi
ff -i rotated.mp4 -map 0:0 -map 0:1 -map_chapters -1 -c copy -movflags +faststart rotated-copy.mp4

ff -i old.avi -map 0:0 -map 0:1 -map_chapters -1 -c:v mpeg2video -pix_fmt yuv420p \
  -r 25 -b:v 2000k -c:a mp2 -ar 48000 -ac 2 -b:a 192k -f vob legacy.mpg
ff -i multi.mkv -map 0:0 -map 0:2 -map_chapters -1 -c:v libx264 -preset medium -crf 20 \
  -pix_fmt yuv420p -c:a aac -ar 48000 -ac 2 -b:a 128k -movflags +faststart playback.mp4
ff -i stereo.wav -map 0:0 -c:a flac -sample_fmt s16 lossless.flac
ff -f lavfi -i 'aevalsrc=0.05*sin(2*PI*440*t)|0.09*sin(2*PI*880*t):s=48000:d=3:c=stereo' \
  -c:a pcm_s24le stereo24.wav
ff -i stereo24.wav -map 0:0 -c:a flac -sample_fmt s32 -bits_per_raw_sample 24 lossless24.flac
ff -i stereo.wav -map 0:0 -c:a libmp3lame -ar 48000 -ac 2 -b:a 128k podcast.mp3
ff -ss 1.4 -i multi.mkv -t 0.8 -map 0:2 -map_chapters -1 -c:a flac -sample_fmt s16 -ar 48000 -ac 2 extract.flac
ff -i old.avi -map 0:0 -map 0:1 \
  -vf 'scale=160:90:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1' \
  -c:v libx264 -preset medium -crf 28 -pix_fmt yuv420p \
  -c:a aac -ar 48000 -ac 2 -b:a 128k -movflags +faststart share.mp4
ff -ss 1.4 -i copy.mp4 -map 0:0 -frames:v 1 -c:v mjpeg -f image2 -update 1 thumb.jpg
ff -ss 1.4 -i copy.mp4 -t 0.8 -map 0:0 -map 0:1 -map_chapters -1 \
  -c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p -c:a aac -ar 48000 -ac 2 -b:a 128k accurate.mp4
ff -ss 1.4 -i copy.mp4 -t 0.8 -map 0:0 -an -c copy copy-seek.mp4
ff -i rotated.mp4 -map 0:0 -map 0:1 -vf \
  'scale=320:180:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=320:180:(ow-iw)/2:(oh-ih)/2,setsar=1' \
  -c:v libx264 -pix_fmt yuv420p -c:a aac resized.mp4

printf '%s\n' 'ffconcat version 1.0' 'file copy.mp4' 'file copy.mp4' > same.ffconcat
ff -f concat -safe 1 -i same.ffconcat -map 0:0 -map 0:1 -map_chapters -1 -c copy joined.mp4
ff -i copy.mp4 -i rotated.mp4 -filter_complex \
  '[0:0]scale=320:180:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=320:180:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25,setpts=PTS-STARTPTS[v0];[1:0]scale=320:180:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=320:180:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25,setpts=PTS-STARTPTS[v1];[0:1]aformat=sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[a0];[1:1]aformat=sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[a1];[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]' \
  -map '[v]' -map '[a]' -c:v libx264 -pix_fmt yuv420p -c:a aac joined-normalized.mp4
loud='loudnorm=I=-16:LRA=7:TP=-1.5'
measure() {
  ffmpeg -nostdin -hide_banner -i "$1" -map 0:a:0 -af "$loud:print_format=json" -f null - 2>"$2"
}
measure stereo.wav before.log
values=$(python3 - <<'PY'
import json, math
from pathlib import Path
log = Path("before.log").read_text()
m = json.loads(log[log.rindex("{"):])
keys = {"measured_I":"input_i", "measured_LRA":"input_lra", "measured_TP":"input_tp",
        "measured_thresh":"input_thresh", "offset":"target_offset"}
assert all(math.isfinite(float(m[key])) for key in keys.values())
print(":".join(f"{option}={float(m[key])}" for option, key in keys.items()))
PY
)
ff -i stereo.wav -map 0:0 -af "$loud:$values:linear=true" -ar 48000 -c:a pcm_s16le normalized.wav
measure normalized.wav after.log

ff -i copy.mp4 -map 0:0 -vf 'fps=2,scale=160:90,tile=3x2' -frames:v 1 -c:v png -f image2 -update 1 sheet.png
ff -i rotated.mp4 -map 0:0 -map 0:1 -vf transpose=clock -c:v libx264 -pix_fmt yuv420p -c:a aac turned.mp4
ff -i multi.mkv -map 0:3 -c:s srt text.srt
ff -i captions.vtt -map 0:0 -c:s srt from-vtt.srt
ff -i copy.mp4 -i captions.srt -map 0:0 -map 1:0 -c:v copy -c:s mov_text text.mp4
ff -i text.mp4 -map 0:1 -c:s srt from-mov.srt
ff -i copy.mp4 -map 0:0 -map 0:1 -vf subtitles=filename=captions.srt \
  -c:v libx264 -pix_fmt yuv420p -c:a aac burned.mp4
ff -i stereo.wav -map 0:0 -af 'pan=mono|c0=FL' -c:a pcm_s16le left.wav \
  -map 0:0 -af 'pan=mono|c0=FR' -c:a pcm_s16le right.wav \
  -map 0:0 -af 'pan=mono|c0=0.5*FL+0.5*FR' -c:a pcm_s16le mono.wav
ff -i stereo.wav -filter_complex '[0:0]showwavespic=s=640x160:split_channels=0[wave]' \
  -map '[wave]' -frames:v 1 -c:v png -f image2 -update 1 wave.png
ff -f lavfi -i "aevalsrc=if(between(t\,0.5\,1)+between(t\,1.5\,2)\,0.1*sin(2*PI*440*t)\,0):s=48000:d=2.5" speech.wav
lead='silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB'
ff -i speech.wav -map 0:0 -af "$lead,areverse,$lead,areverse" -c:a pcm_s16le speech-trim.wav

expect_failure() {
  if ff "$@" 2>expected.log; then
    echo 'Expected failure' >&2
    exit 1
  else
    printf 'Expected rejection (exit %s)\n' "$?"
  fi
  head -2 expected.log
}
expect_failure -i multi.mkv -map 0:0 -map 0:3 -c copy bad.mp4
expect_failure -i captions.srt -map 0:0 -c:s dvdsub bad.mkv
expect_failure -i old.avi -map 0:0 -c:v mpeg2video -enc_time_base 1:13 -r 13 bad.mpg
ffmpeg -nostdin -hide_banner -loglevel error -n -ss 9 -i copy.mp4 -map 0:0 \
  -frames:v 1 -c:v mjpeg -f image2 -update 1 missing.jpg
test ! -e missing.jpg
echo 'Out-of-range thumbnail: exit 0, no file'

for media in old.avi multi.mkv legacy.mpg playback.mp4 lossless.flac lossless24.flac podcast.mp3 extract.flac share.mp4 \
  thumb.jpg accurate.mp4 copy-seek.mp4 rotated.mp4 rotated-copy.mp4 resized.mp4 copy.mp4 joined.mp4 joined-normalized.mp4 \
  normalized.wav sheet.png turned.mp4 text.srt burned.mp4 left.wav right.wav mono.wav wave.png speech.wav speech-trim.wav; do
  probe "$media" > "$media.json"
done
python3 - <<'PY2'
from pathlib import Path

def milliseconds(value):
    hours, minutes, seconds = value.split(":")
    seconds, ms = seconds.split(",")
    return ((int(hours)*60+int(minutes))*60+int(seconds))*1000+int(ms)

for filename in ("text.srt", "from-vtt.srt", "from-mov.srt"):
    index, times, text = Path(filename).read_text().strip().splitlines()
    start, end = map(milliseconds, times.split(" --> "))
    assert index == "1" and text == "Synthetic caption"
    assert abs(start - 1200) <= 25 and abs(end - 2000) <= 25
    print(filename, start, end, text)
PY2
ffprobe -v error -select_streams v:0 -show_packets -show_entries packet=pts_time,flags \
  -of json copy-seek.mp4 > seek-packets.json
ffprobe -v error -select_streams v:0 -skip_frame nokey -show_frames \
  -show_entries frame=best_effort_timestamp_time -of json copy.mp4 > keyframes.json
for media in accurate.mp4 copy-seek.mp4; do
  ff -i "$media" -map 0:0 -frames:v 1 -vf scale=1:1 -pix_fmt rgb24 -f rawvideo "$media.rgb"
done
for media in copy.mp4 burned.mp4; do
  ff -ss 1.4 -i "$media" -map 0:0 -frames:v 1 -pix_fmt gray -f rawvideo "$media.gray"
done
for media in multi.mkv copy.mp4; do
  ffmpeg -nostdin -v error -i "$media" -map 0:v:0 -map "0:a:$(test "$media" = multi.mkv && echo 1 || echo 0)" \
    -f streamhash -hash sha256 "$media.hash"
done
cmp multi.mkv.hash copy.mp4.hash
for pair in 'stereo.wav lossless.flac' 'stereo24.wav lossless24.flac'; do
  for media in $pair; do
    ff -i "$media" -map 0:0 -c:a pcm_s24le -f hash -hash sha256 "$media.pcmhash"
  done
  set -- $pair
  cmp "$1.pcmhash" "$2.pcmhash"
done
ffprobe -v error -select_streams v:0 -count_frames \
  -show_entries stream=nb_read_frames,avg_frame_rate -of json legacy.mpg > legacy-frames.json
ff -ss 1.4 -i resized.mp4 -map 0:0 -frames:v 1 -pix_fmt rgb24 -f rawvideo resized.rgb
python3 - <<'PY'
import json
from pathlib import Path

def read(name):
    return json.loads(Path(name + ".json").read_text())

def codecs(name, expected):
    data = read(name)
    assert [s["codec_name"] for s in data["streams"]] == expected, name

def duration(name, expected, tolerance):
    actual = float(read(name)["format"]["duration"])
    assert abs(actual - expected) <= tolerance, (name, actual)

def geometry(name, width, height):
    stream = read(name)["streams"][0]
    assert (stream["width"], stream["height"]) == (width, height), name

source = read("multi.mkv")
assert [stream["index"] for stream in source["streams"]] == [0, 1, 2, 3]
assert source["streams"][2]["disposition"]["default"]
assert len(source["chapters"]) == 1
codecs("legacy.mpg", ["mpeg2video", "mp2"])
assert read("legacy.mpg")["format"]["format_name"] == "mpeg"
legacy = read("legacy-frames")["streams"][0]
assert (legacy["nb_read_frames"], legacy["avg_frame_rate"]) == ("75", "25/1")
duration("legacy.mpg", 3, 0.10)
for name in ("playback", "share", "accurate", "resized", "turned", "burned", "copy",
             "joined", "joined-normalized"):
    codecs(name + ".mp4", ["h264", "aac"])
    data = read(name + ".mp4")
    assert data["streams"][0]["pix_fmt"] == "yuv420p", name
    assert not data["chapters"], name
    matrix = data["streams"][0].get("side_data_list", [])
    assert not any(item.get("rotation", 0) for item in matrix), name
codecs("podcast.mp3", ["mp3"])
duration("podcast.mp3", 3, 0.05)
for name in ("lossless", "lossless24", "extract"):
    codecs(name + ".flac", ["flac"])
assert read("lossless24.flac")["streams"][0]["bits_per_raw_sample"] == "24"
duration("extract.flac", 0.8, 0.025)
duration("accurate.mp4", 0.8, 1/25 + 1024/48000)
for name in ("joined", "joined-normalized"):
    duration(name + ".mp4", 6, 0.10)
duration("speech-trim.wav", 1.5, 0.05)
geometry("share.mp4", 160, 90)
geometry("resized.mp4", 320, 180)
geometry("turned.mp4", 320, 180)
for name, codec, width, height in (("thumb.jpg", "mjpeg", 320, 180),
                                    ("sheet.png", "png", 480, 180),
                                    ("wave.png", "png", 640, 160)):
    codecs(name, [codec])
    geometry(name, width, height)
codecs("rotated-copy.mp4", ["h264", "aac"])
for name in ("rotated.mp4", "rotated-copy.mp4"):
    geometry(name, 320, 180)
    assert read(name)["streams"][0]["side_data_list"][0]["rotation"] == 90
assert int(read("share.mp4")["format"]["size"]) < int(read("old.avi")["format"]["size"])
first_packet = read("seek-packets")["packets"][0]
assert float(first_packet["pts_time"]) < 0 and "K" in first_packet["flags"]

for path in sorted(Path().glob("*.json")):
    data = json.loads(path.read_text())
    if "format" not in data:
        if "streams" in data:
            print("legacy frames", data["streams"][0])
        elif "packets" in data:
            print("copy seek first packet", data["packets"][0])
        else:
            print("keyframes", [f.get("best_effort_timestamp_time") for f in data["frames"]])
        continue
    form = data["format"]
    streams = [tuple(s.get(k) for k in ("index", "codec_name", "width", "height",
                "pix_fmt", "sample_rate", "channels", "start_time", "duration"))
               for s in data["streams"]]
    rotation = [d["rotation"] for s in data["streams"] for d in s.get("side_data_list", [])
                if "rotation" in d]
    print(path.stem, form["format_name"], form.get("duration"), form["size"],
          streams, "rotation", rotation, "chapters", len(data["chapters"]))
for name in ("before", "after"):
    log = Path(name + ".log").read_text()
    values = json.loads(log[log.rindex("{"):])
    print(name, {k: values[k] for k in ("input_i", "input_tp", "input_lra")})
    if name == "after":
        assert abs(float(values["input_i"]) + 16) <= 0.5
        assert float(values["input_tp"]) <= -1.5
for name in ("accurate", "copy-seek"):
    rgb = tuple(Path(name + ".mp4.rgb").read_bytes())
    assert rgb[2] > 200 and rgb[0] < 40 and rgb[1] < 40
    print(name, rgb)
plain, burned = (Path(name + ".mp4.gray").read_bytes() for name in ("copy", "burned"))
changed = sum(abs(a-b) > 32 for a, b in zip(plain, burned))
assert changed >= 100
print("caption pixels with luma delta > 32", changed)

import struct, wave

def samples(name):
    with wave.open(name) as audio:
        return struct.unpack("<" + "h" * audio.getnframes() * audio.getnchannels(),
                             audio.readframes(audio.getnframes()))

stereo = samples("stereo.wav")
assert samples("left.wav") == stereo[::2]
assert samples("right.wav") == stereo[1::2]
assert max(abs(mono - (left + right) / 2)
           for mono, left, right in zip(samples("mono.wav"), stereo[::2], stereo[1::2])) <= 1
trimmed = samples("speech-trim.wav")
middle = trimmed[int(.55*48000):int(.95*48000)]
assert max(abs(x) for x in middle) == 0
frame = Path("resized.rgb").read_bytes()
row = frame[90*320*3:91*320*3]
columns = [x for x in range(320) if row[3*x+2] > 200]
assert abs(len(columns) - 100) <= 2
assert columns == list(range(min(columns), max(columns) + 1))
expected_left = ((320 - len(columns)) // 4) * 2
assert min(columns) == expected_left
print("portrait content columns", min(columns), max(columns), len(columns))
print("PCM and channel checks passed. Interior silence preserved.")
PY
# END BACKEND PROBE
```
