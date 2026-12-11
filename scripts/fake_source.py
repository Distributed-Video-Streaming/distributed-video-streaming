#!/usr/bin/env python3
"""
fake_source.py - a stand-in for the real Video Source (used by the Python team).

It speaks the DVS protocol to a Proxy: HELLO, STREAM_START, waits for
START_SENDING, then sends VIDEO_DATA / AUDIO_DATA (whichever timestamp is
earlier), then STREAM_END and GOODBYE.

Two modes
---------
    python fake_source.py                      # built-in test pattern + 440 Hz tone
    python fake_source.py input.mp4            # real frames/audio decoded by the ffmpeg CLI

Options
-------
    --proxy-host H --proxy-port P   Proxy address (default 127.0.0.1:5000)
    --width W --height H --fps F    frame size and rate (default 640x360, 30 fps)
    --duration S                    seconds to send (test pattern: default 10; file: whole file)
    --no-audio                      send video only
    --realtime                      pace sending at real speed (default: as fast as TCP allows,
                                    like the real Source, so the Proxy must pace)
    --start-timeout S               give up waiting for START_SENDING (default 30, 0 = forever)

Exit codes: 0 finished (or Proxy said GOODBYE), 1 runtime error (connection
failed / lost, Proxy sent ERROR), 2 configuration or input error (bad file,
missing ffmpeg).  An invalid file exits BEFORE connecting.

NOTE: payload layouts below are the PROPOSAL from architecture.md section 6.
Update the PAYLOAD LAYOUTS block when protocol.md is final.
"""
import argparse
import itertools
import logging
import math
import os
import select
import shutil
import socket
import struct
import subprocess
import sys
import time

# ------------------------------------------------------------------ protocol
# Keep this block identical in fake_proxy.py.
HEADER = struct.Struct(">IIQ")            # type, payload size, sequence no.
HEADER_SIZE = HEADER.size                 # 16
HELLO, STREAM_START, VIDEO_DATA, STREAM_END, ERROR, GOODBYE, START_SENDING, AUDIO_DATA = range(1, 9)
NAMES = {1: "HELLO", 2: "STREAM_START", 3: "VIDEO_DATA", 4: "STREAM_END",
         5: "ERROR", 6: "GOODBYE", 7: "START_SENDING", 8: "AUDIO_DATA"}
MAX_PAYLOAD = 10 * 1024 * 1024            # P10
FIRST_SEQ = 0                             # each side counts its own messages from 0
PROTOCOL_VERSION = 1
PIXEL_RGB24 = 1
SAMPLE_S16LE = 1
# PAYLOAD LAYOUTS (all big-endian, P1)
HELLO_FMT = struct.Struct(">I")                    # version
STREAM_START_FMT = struct.Struct(">IIIIIIII")      # width, height, pixel_format, fps,
                                                   # audio_present, sample_rate, channels, sample_format
TS_FMT = struct.Struct(">Q")                       # first 8 bytes of VIDEO/AUDIO_DATA: microseconds (P8)
ERROR_FMT = struct.Struct(">I")                    # error code, then UTF-8 text
# ---------------------------------------------------------------------------

RATE, CHANNELS = 48000, 2                 # P14
CHUNK_SAMPLES = 960                       # 20 ms of audio per AUDIO_DATA
CHUNK_BYTES = CHUNK_SAMPLES * CHANNELS * 2

log = logging.getLogger("fake_source")


class InputError(Exception):
    """Bad file / bad configuration (exit code 2)."""


class ProxyLost(Exception):
    """Connection to the Proxy failed or closed (exit code 1)."""


# ------------------------------------------------------------ media sources
BARS = [(255, 255, 255), (255, 255, 0), (0, 255, 255), (0, 255, 0),
        (255, 0, 255), (255, 0, 0), (0, 0, 255), (30, 30, 30)]


def pattern_video(w, h, fps, duration):
    """Colour bars that scroll to the right, one step per frame."""
    bar_w = max(1, w // len(BARS))
    one = b"".join(bytes(c) * bar_w for c in BARS)
    one += bytes(BARS[-1]) * (w - bar_w * len(BARS))       # pad to exactly w pixels
    two = one + one
    for n in range(int(duration * fps)):
        off = (n * 4) % w
        row = two[off * 3: (off + w) * 3]
        yield n * 1_000_000 // fps, row * h


def pattern_audio(duration):
    """440 Hz sine, stereo S16LE, in 20 ms chunks."""
    total = int(duration * RATE)
    for start in range(0, total, CHUNK_SAMPLES):
        n = min(CHUNK_SAMPLES, total - start)
        vals = []
        for i in range(start, start + n):
            s = int(9000 * math.sin(2 * math.pi * 440 * i / RATE))
            vals += (s, s)
        yield start * 1_000_000 // RATE, struct.pack(f"<{len(vals)}h", *vals)


class Ffmpeg:
    """Runs the ffmpeg CLI and gives raw output through read(n)."""

    def __init__(self, args):
        self.proc = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", *args, "-"],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=1 << 20)

    def read(self, n):
        return self.proc.stdout.read(n)

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()
        self.proc.stderr.close()


def file_video(ff, w, h, fps):
    size = w * h * 3
    n = 0
    while True:
        frame = ff.read(size)
        if len(frame) < size:
            return
        yield n * 1_000_000 // fps, frame
        n += 1


def file_audio(ff, first):
    chunk = first
    n = 0
    while chunk:
        chunk = chunk[: len(chunk) - len(chunk) % 4]
        if chunk:
            yield n * CHUNK_SAMPLES * 1_000_000 // RATE, chunk
            n += 1
        chunk = ff.read(CHUNK_BYTES)


def open_file_sources(path, w, h, fps, want_audio, duration):
    """Open the file and decode the first frame BEFORE connecting (invalid file -> exit 2)."""
    name = os.path.basename(path)                       # never log full paths
    if not os.path.isfile(path):
        raise InputError(f"video file not found: {name}")
    if not shutil.which("ffmpeg"):
        raise InputError("ffmpeg was not found in PATH (needed for file input; test-pattern mode needs nothing)")
    log.info("Opening video: %s", name)
    lim = ["-t", str(duration)] if duration else []
    vff = Ffmpeg(["-i", path, *lim, "-an", "-vf", f"fps={fps},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24"])
    video = file_video(vff, w, h, fps)
    first = next(video, None)
    if first is None:
        err = vff.proc.stderr.read().decode(errors="replace").strip().splitlines()
        vff.close()
        for line in err[-3:]:
            log.debug("ffmpeg: %s", line.replace(path, name))
        raise InputError(f"cannot open or decode video: {name}")
    video = itertools.chain([first], video)
    audio, aff = None, None
    if want_audio:
        aff = Ffmpeg(["-i", path, *lim, "-vn", "-ar", str(RATE), "-ac", str(CHANNELS), "-f", "s16le"])
        a0 = aff.read(CHUNK_BYTES)
        if a0:
            audio = file_audio(aff, a0)
        else:
            log.info("No audio stream in the file: sending video only")
            aff.close()
            aff = None
    return video, audio, [x for x in (vff, aff) if x]


# ------------------------------------------------------------------ network
class Link:
    def __init__(self, sock):
        self.sock = sock
        self.seq = FIRST_SEQ
        self.expected = FIRST_SEQ

    def send(self, mtype, payload=b""):
        try:
            self.sock.sendall(HEADER.pack(mtype, len(payload), self.seq) + payload)
        except (BrokenPipeError, ConnectionError, OSError) as e:
            raise ProxyLost(f"send failed ({e.__class__.__name__})")
        log.debug("-> %s seq=%d size=%d", NAMES[mtype], self.seq, len(payload))
        self.seq += 1

    def _exact(self, n, timeout):
        buf = b""
        deadline = None if timeout is None else time.monotonic() + timeout
        while len(buf) < n:
            left = None if deadline is None else max(0.0, deadline - time.monotonic())
            self.sock.settimeout(left)
            try:
                part = self.sock.recv(n - len(buf))
            except socket.timeout:
                raise TimeoutError()
            except OSError as e:
                raise ProxyLost(f"receive failed ({e.__class__.__name__})")
            if not part:
                raise ProxyLost("Proxy closed the connection")
            buf += part
        return buf

    def recv(self, timeout=None):
        mtype, size, seq = HEADER.unpack(self._exact(HEADER_SIZE, timeout))
        if mtype not in NAMES or size > MAX_PAYLOAD:
            raise ProxyLost("invalid message from the Proxy")
        payload = self._exact(size, timeout) if size else b""
        if seq != self.expected:
            log.warning("Proxy sequence gap: expected %d, got %d", self.expected, seq)
        self.expected = seq + 1
        log.debug("<- %s seq=%d size=%d", NAMES[mtype], seq, size)
        return mtype, payload

    def poll(self):
        """Non-blocking: a message from the Proxy if one is waiting, else None."""
        r, _, _ = select.select([self.sock], [], [], 0)
        return self.recv(5) if r else None


def describe_error(payload):
    code = ERROR_FMT.unpack_from(payload)[0] if len(payload) >= 4 else 0
    return f"code={code} text={payload[4:].decode(errors='replace')}"


def stream(link, video, audio, realtime):
    """Single-threaded loop: send whichever of video/audio has the earlier timestamp."""
    v = next(video, None)
    a = next(audio, None) if audio else None
    t0 = time.monotonic()
    nv = na = nbytes = 0
    while v is not None or a is not None:
        use_video = a is None or (v is not None and v[0] <= a[0])
        ts, data = v if use_video else a
        if realtime:
            wait = t0 + ts / 1e6 - time.monotonic()
            if wait > 0:
                time.sleep(wait)
        msg = link.poll()                                # did the Proxy say something?
        if msg:
            if msg[0] == ERROR:
                raise ProxyLost("Proxy sent ERROR: " + describe_error(msg[1]))
            if msg[0] == GOODBYE:
                log.warning("Proxy said GOODBYE: stopping")
                return False
        link.send(VIDEO_DATA if use_video else AUDIO_DATA, TS_FMT.pack(ts) + data)
        nbytes += len(data)
        if use_video:
            nv += 1
            v = next(video, None)
            if nv % 30 == 0:
                log.info("Sent %d video frames, %d audio chunks", nv, na)
        else:
            na += 1
            a = next(audio, None)
    el = time.monotonic() - t0
    log.info("Sent %d video frames and %d audio chunks (%.1f MB in %.1f s)", nv, na, nbytes / 1e6, el)
    return True


def run(args):
    w, h, fps = args.width, args.height, args.fps
    if min(w, h, fps) < 1 or w * h * 3 + 8 > MAX_PAYLOAD:
        raise InputError(f"frame size {w}x{h} does not fit the {MAX_PAYLOAD} byte payload limit")
    cleanup = []
    if args.file:
        video, audio, cleanup = open_file_sources(args.file, w, h, fps, not args.no_audio, args.duration)
    else:
        dur = args.duration or 10.0
        log.info("Using the built-in test pattern (%.0f s)", dur)
        video = pattern_video(w, h, fps, dur)
        audio = None if args.no_audio else pattern_audio(dur)
    try:
        log.info("Connecting to proxy %s:%d", args.proxy_host, args.proxy_port)
        try:
            sock = socket.create_connection((args.proxy_host, args.proxy_port), timeout=5)
        except OSError as e:
            raise ProxyLost(f"connection to the Proxy failed ({e.__class__.__name__})")
        link = Link(sock)
        try:
            link.send(HELLO, HELLO_FMT.pack(PROTOCOL_VERSION))
            link.send(STREAM_START, STREAM_START_FMT.pack(
                w, h, PIXEL_RGB24, fps, 1 if audio else 0, RATE if audio else 0,
                CHANNELS if audio else 0, SAMPLE_S16LE if audio else 0))
            log.info("Handshake sent. Waiting for START_SENDING (no video yet)")
            while True:
                try:
                    mtype, payload = link.recv(args.start_timeout or None)
                except TimeoutError:
                    raise ProxyLost(f"no START_SENDING within {args.start_timeout:g} s")
                if mtype == START_SENDING:
                    break
                if mtype == ERROR:
                    raise ProxyLost("Proxy sent ERROR: " + describe_error(payload))
                if mtype == GOODBYE:
                    raise ProxyLost("Proxy closed before START_SENDING")
                log.warning("Ignoring unexpected %s while waiting", NAMES[mtype])
            log.info("START_SENDING received: streaming")
            finished = stream(link, video, audio, args.realtime)
            if finished:
                link.send(STREAM_END)
            link.send(GOODBYE)
            log.info("Stream ended")
        finally:
            sock.close()
    finally:
        for c in cleanup:
            c.close()


class Fmt(logging.Formatter):
    def format(self, r):
        return f"{'[' + r.levelname + ']':<10}{r.getMessage()}"


def main():
    ap = argparse.ArgumentParser(description="Fake Video Source for testing the Proxy.")
    ap.add_argument("file", nargs="?", help="video file (needs the ffmpeg CLI); omit for a test pattern")
    ap.add_argument("--proxy-host", default="127.0.0.1")
    ap.add_argument("--proxy-port", type=int, default=5000)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=360)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--duration", type=float, default=None)
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--realtime", action="store_true")
    ap.add_argument("--start-timeout", type=float, default=30.0)
    ap.add_argument("--log-level", default="info", choices=["debug", "info", "warning", "error"])
    args = ap.parse_args()
    h = logging.StreamHandler()
    h.setFormatter(Fmt())
    logging.basicConfig(level=args.log_level.upper(), handlers=[h])
    try:
        run(args)
        return 0
    except InputError as e:
        log.error("%s", e)
        return 2
    except ProxyLost as e:
        log.error("%s", e)
        return 1
    except KeyboardInterrupt:
        log.warning("Interrupted")
        return 1


if __name__ == "__main__":
    sys.exit(main())