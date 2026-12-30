"""Seekable, metered FFmpeg input for large local files. Run in a child process."""

import json
import os
import sys

MAX_READ = 32 << 20
MAX_SEEKS = 256
MAX_STREAMS = 32


class Meter:
    def __init__(self, source):
        self.source = source
        self.used = self.seeks = 0
        self.exhausted = None

    def read(self, size):
        if self.used >= MAX_READ:
            self.exhausted = "bytes"
            raise OSError("read budget")
        data = self.source.read(min(size if size >= 0 else MAX_READ, MAX_READ - self.used))
        self.used += len(data)
        return data

    def seek(self, offset, whence=0):
        if self.seeks >= MAX_SEEKS:
            self.exhausted = "seeks"
            raise OSError("seek budget")
        self.seeks += 1
        return self.source.seek(offset, whence)

    def tell(self):
        return self.source.tell()


def stream_record(stream):
    ctx = stream.codec_context
    result = dict(index=stream.index, codec_type=stream.type, codec_name=ctx.name if ctx else None,
                  time_base=str(stream.time_base), tags=stream.metadata,
                  duration=float(stream.duration * stream.time_base) if stream.duration is not None else None,
                  disposition=dict(default=int(stream.disposition) & 1,
                                   attached_pic=int(stream.disposition) & 1024))
    if ctx and stream.type == "video":
        result.update(width=ctx.width, height=ctx.height, avg_frame_rate=str(stream.average_rate),
                      pix_fmt=ctx.pix_fmt, sample_aspect_ratio=str(ctx.sample_aspect_ratio))
    if ctx and stream.type == "audio":
        result.update(channels=ctx.channels, sample_rate=ctx.sample_rate,
                      channel_layout=ctx.layout.name if ctx.layout else None)
    return result


def inspect(source, formats):
    import av

    options = dict(format_whitelist=formats, protocol_whitelist="none",
                   max_streams=str(MAX_STREAMS), probesize=str(5 << 20),
                   analyzeduration="5000000", max_pixels=str(3840 * 2160), threads="1")
    meter = Meter(source)
    def collect():
        with av.open(meter, mode="r", options=options) as media:
            if len(media.streams) > MAX_STREAMS:
                return {"limit": "streams"}
            streams = [stream_record(item) for item in media.streams]
            if not streams:
                return {"error": "invalid_media"}
            return {"format": dict(format_name=media.format.name, tags=media.metadata,
                                   duration=media.duration / av.time_base if media.duration else None,
                                   size=os.fstat(source.fileno()).st_size),
                    "streams": streams, "io": dict(bytes_read=meter.used, seeks=meter.seeks)}
    try:
        result = collect()
    except (OSError, ValueError, OverflowError):
        result = {"error": "invalid_media"}
    return {"limit": meter.exhausted} if meter.exhausted else result


if __name__ == "__main__":
    with open(sys.argv[1], "rb", buffering=0) as handle:
        report = inspect(handle, sys.argv[2])
    encoded = json.dumps(report)
    print(encoded if len(encoded) <= 512 << 10 else '{"limit":"response_bytes"}')
