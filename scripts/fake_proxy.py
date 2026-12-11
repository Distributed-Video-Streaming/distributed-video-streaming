#!/usr/bin/env python3
"""
fake_proxy.py - a stand-in for the real Video Proxy (used by the C++ team).

It accepts ONE Source over TCP, validates every message against the DVS
protocol, answers START_SENDING when a "browser" would be ready, and logs
everything it sees.  There is no WebRTC and no browser: it only exists so the
Source can be tested without the real Proxy.

Usage
-----
    python fake_proxy.py                       # listen on 127.0.0.1:5000
    python fake_proxy.py --port 5000 --log-level debug
    python fake_proxy.py --once                # exit after the first session
    python fake_proxy.py --dump-frame first.ppm

Fault injection (to test how the Source reacts)
-----------------------------------------------
    --start-delay S     seconds to wait before START_SENDING (default 1.0)
    --never-start       never send START_SENDING (the Source must keep waiting)
    --drop-after N      close the socket abruptly after N video frames

Exit codes: 0 clean shutdown / clean session, 1 runtime error or failed
session (with --once), 2 configuration error.

NOTE: payload layouts below are the PROPOSAL from architecture.md section 6.
Update the PAYLOAD LAYOUTS block when protocol.md is final.
"""
import argparse
import asyncio
import logging
import os
import struct
import sys
import time

# ------------------------------------------------------------------ protocol
# Keep this block identical in fake_source.py.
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
E_UNKNOWN_TYPE, E_TOO_LARGE, E_BAD_SEQ, E_NOT_ALLOWED, E_MALFORMED, E_BUSY = range(1, 7)
# ---------------------------------------------------------------------------

DISCONNECTED, CONNECTING, CONNECTED, STREAMING, STOPPING = (
    "Disconnected", "Connecting", "Connected", "Streaming", "Stopping")
ALLOWED = {  # section 8 (AUDIO_DATA added to Streaming: it is a normal media message)
    CONNECTING: {HELLO},
    CONNECTED: {STREAM_START, ERROR, GOODBYE},
    STREAMING: {VIDEO_DATA, AUDIO_DATA, STREAM_END, ERROR, GOODBYE},
    STOPPING: set(),
}

log = logging.getLogger("fake_proxy")


class Violation(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


class Closed(Exception):
    """The Source went away (normally or not)."""


class Session:
    def __init__(self, peer):
        self.peer = peer
        self.state = DISCONNECTED
        self.expected_seq = FIRST_SEQ     # next sequence number we expect from the Source
        self.send_seq = FIRST_SEQ         # our own counter
        self.video = None                 # dict from STREAM_START
        self.frames = self.chunks = self.bytes = 0
        self.last_ts = {VIDEO_DATA: -1, AUDIO_DATA: -1}
        self.t0 = time.monotonic()
        self.clean = False
        self.dumped = False


async def send(sess, writer, mtype, payload=b""):
    writer.write(HEADER.pack(mtype, len(payload), sess.send_seq) + payload)
    await writer.drain()
    log.debug("-> %s seq=%d size=%d", NAMES[mtype], sess.send_seq, len(payload))
    sess.send_seq += 1


async def send_error(sess, writer, code, text):
    try:
        await send(sess, writer, ERROR, ERROR_FMT.pack(code) + text.encode()[:200])
    except (ConnectionError, OSError):
        pass


async def read_message(sess, reader, timeout):
    """Read exactly 16 bytes, validate the header, then read exactly `size` bytes."""
    try:
        raw = await asyncio.wait_for(reader.readexactly(HEADER_SIZE), timeout)
    except asyncio.IncompleteReadError as e:
        if e.partial:
            log.warning("Partial header (%d of %d bytes): treated as a disconnection", len(e.partial), HEADER_SIZE)
        raise Closed()
    mtype, size, seq = HEADER.unpack(raw)
    if mtype not in NAMES:
        raise Violation(E_UNKNOWN_TYPE, f"unknown message type {mtype}")
    if size > MAX_PAYLOAD:
        raise Violation(E_TOO_LARGE, f"payload size {size} is over the {MAX_PAYLOAD} byte maximum")
    if seq != sess.expected_seq:
        raise Violation(E_BAD_SEQ, f"expected sequence {sess.expected_seq}, got {seq}")
    if mtype not in ALLOWED[sess.state]:
        raise Violation(E_NOT_ALLOWED, f"{NAMES[mtype]} is not allowed in state {sess.state}")
    try:
        payload = await asyncio.wait_for(reader.readexactly(size), timeout) if size else b""
    except asyncio.IncompleteReadError:
        log.warning("Partial %s message: treated as a disconnection", NAMES[mtype])
        raise Closed()
    sess.expected_seq += 1
    log.debug("<- %s seq=%d size=%d", NAMES[mtype], seq, size)
    return mtype, payload


def media_check(sess, mtype, payload):
    if len(payload) < TS_FMT.size:
        raise Violation(E_MALFORMED, f"{NAMES[mtype]} payload shorter than the 8-byte timestamp")
    ts = TS_FMT.unpack_from(payload)[0]
    if ts < sess.last_ts[mtype]:
        log.warning("%s timestamp went backwards (%d < %d)", NAMES[mtype], ts, sess.last_ts[mtype])
    sess.last_ts[mtype] = ts
    return ts, payload[TS_FMT.size:]


async def run_session(sess, reader, writer, args):
    sess.state = CONNECTING
    while True:
        timeout = {CONNECTING: args.handshake_timeout,
                   STREAMING: args.read_timeout or None}.get(sess.state)  # P11: no timeout in Connected
        try:
            mtype, payload = await read_message(sess, reader, timeout or None)
        except asyncio.TimeoutError:
            log.error("Read timeout in state %s", sess.state)
            sess.state = STOPPING
            return
        if mtype == HELLO:
            if len(payload) != HELLO_FMT.size or HELLO_FMT.unpack(payload)[0] != PROTOCOL_VERSION:
                raise Violation(E_MALFORMED, "bad HELLO or unsupported protocol version")
            log.info("HELLO received (protocol version %d)", PROTOCOL_VERSION)
            sess.state = CONNECTED
        elif mtype == STREAM_START:
            if len(payload) != STREAM_START_FMT.size:
                raise Violation(E_MALFORMED, "STREAM_START payload has the wrong size")
            w, h, pf, fps, a_on, rate, ch, sf = STREAM_START_FMT.unpack(payload)
            if pf != PIXEL_RGB24 or not (w and h and fps) or w * h * 3 + 8 > MAX_PAYLOAD:
                raise Violation(E_MALFORMED, f"unsupported video format {w}x{h} pixfmt={pf} fps={fps}")
            if a_on and (sf != SAMPLE_S16LE or not (rate and ch)):
                raise Violation(E_MALFORMED, "unsupported audio format")
            sess.video = dict(w=w, h=h, fps=fps, audio=bool(a_on), rate=rate, ch=ch)
            log.info("Stream started: video %dx%d RGB24 %d fps; audio: %s", w, h, fps,
                     f"{rate} Hz, {ch} ch, S16LE" if a_on else "none")
            if args.never_start:
                log.warning("--never-start: START_SENDING will not be sent")
                continue
            await asyncio.sleep(args.start_delay)      # "waiting for a browser"
            await send(sess, writer, START_SENDING)
            log.info("START_SENDING sent: Source may stream")
            sess.state = STREAMING
        elif mtype == VIDEO_DATA:
            ts, frame = media_check(sess, mtype, payload)
            v = sess.video
            if len(frame) != v["w"] * v["h"] * 3:
                raise Violation(E_MALFORMED, f"VIDEO_DATA frame is {len(frame)} bytes, expected {v['w'] * v['h'] * 3}")
            sess.frames += 1
            sess.bytes += len(payload)
            if args.dump_frame and not sess.dumped:
                with open(args.dump_frame, "wb") as f:
                    f.write(b"P6\n%d %d\n255\n" % (v["w"], v["h"]) + frame)
                sess.dumped = True
                log.info("First frame saved to %s", os.path.basename(args.dump_frame))
            if sess.frames % args.stats_every == 0:
                log.info("Received %d video frames, %d audio chunks (%.1f MB)",
                         sess.frames, sess.chunks, sess.bytes / 1e6)
            if args.drop_after and sess.frames >= args.drop_after:
                log.warning("--drop-after: closing the connection abruptly")
                writer.transport.abort()
                raise Closed()
        elif mtype == AUDIO_DATA:
            ts, pcm = media_check(sess, mtype, payload)
            v = sess.video
            if not v["audio"]:
                raise Violation(E_MALFORMED, "AUDIO_DATA but STREAM_START declared no audio")
            if len(pcm) % (v["ch"] * 2):
                raise Violation(E_MALFORMED, "AUDIO_DATA is not a whole number of samples")
            sess.chunks += 1
            sess.bytes += len(payload)
        elif mtype == STREAM_END:
            el = time.monotonic() - sess.t0
            log.info("STREAM_END: %d video frames, %d audio chunks, %.1f MB in %.1f s (%.1f MB/s)",
                     sess.frames, sess.chunks, sess.bytes / 1e6, el, sess.bytes / 1e6 / max(el, 1e-9))
            sess.state = STOPPING
            sess.clean = True
            try:        # the Source normally sends GOODBYE next; in Stopping it is ignored
                await asyncio.wait_for(reader.readexactly(HEADER_SIZE), 2)
            except (asyncio.TimeoutError, asyncio.IncompleteReadError):
                pass
            return
        elif mtype == ERROR:
            code = ERROR_FMT.unpack_from(payload)[0] if len(payload) >= 4 else 0
            log.error("ERROR from Source: code=%d text=%s", code, payload[4:].decode(errors="replace"))
            sess.state = STOPPING
            return
        elif mtype == GOODBYE:
            log.info("GOODBYE received")
            sess.state = STOPPING
            sess.clean = sess.clean or sess.frames > 0
            try:
                await send(sess, writer, GOODBYE)
            except (ConnectionError, OSError):
                pass
            return


async def handle(reader, writer, args, server_state):
    peer = writer.get_extra_info("peername")
    sess = Session(peer)
    if server_state["busy"]:
        log.warning("Second Source from %s rejected (one Source at a time)", peer)
        await send_error(sess, writer, E_BUSY, "another Source is already connected")
        writer.close()
        return
    server_state["busy"] = True
    log.info("TCP connection accepted from %s:%s", *peer[:2])
    try:
        await run_session(sess, reader, writer, args)
    except Violation as v:
        log.error("Invalid message: %s. Sending ERROR and closing", v.text)
        await send_error(sess, writer, v.code, v.text)
    except Closed:
        log.warning("Source disconnected (state %s)", sess.state)
    except (ConnectionError, OSError) as e:
        log.error("Connection failure: %s", e.__class__.__name__)
    finally:
        sess.state = DISCONNECTED
        writer.close()
        server_state["busy"] = False
        log.info("Session closed (%d video frames, %d audio chunks)", sess.frames, sess.chunks)
        if args.once:
            server_state["result"] = 0 if sess.clean else 1
            server_state["done"].set()


async def main_async(args):
    st = {"busy": False, "result": 0, "done": asyncio.Event()}
    try:
        server = await asyncio.start_server(lambda r, w: handle(r, w, args, st), args.host, args.port)
    except OSError as e:
        log.error("Cannot listen on %s:%d (%s)", args.host, args.port, e.strerror)
        return 1
    log.info("Fake Proxy listening on %s:%d", args.host, args.port)
    async with server:
        if args.once:
            await st["done"].wait()
        else:
            await server.serve_forever()
    return st["result"]


class Fmt(logging.Formatter):
    def format(self, r):
        return f"{'[' + r.levelname + ']':<10}{r.getMessage()}"


def main():
    ap = argparse.ArgumentParser(description="Fake Video Proxy for testing the Source.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--log-level", default="info", choices=["debug", "info", "warning", "error"])
    ap.add_argument("--once", action="store_true", help="exit after the first session")
    ap.add_argument("--start-delay", type=float, default=1.0, help="seconds before START_SENDING")
    ap.add_argument("--never-start", action="store_true", help="never send START_SENDING")
    ap.add_argument("--drop-after", type=int, default=0, help="abort the connection after N video frames")
    ap.add_argument("--read-timeout", type=float, default=10.0, help="Streaming-state read timeout (0 = off)")
    ap.add_argument("--handshake-timeout", type=float, default=10.0)
    ap.add_argument("--stats-every", type=int, default=30, help="log a line every N video frames")
    ap.add_argument("--dump-frame", metavar="FILE.ppm", help="save the first video frame as a PPM image")
    args = ap.parse_args()
    if not (0 < args.port < 65536) or args.stats_every < 1 or args.start_delay < 0:
        print("Configuration error", file=sys.stderr)
        return 2
    h = logging.StreamHandler()
    h.setFormatter(Fmt())
    logging.basicConfig(level=args.log_level.upper(), handlers=[h])
    try:
        return asyncio.run(main_async(args))
    except KeyboardInterrupt:
        log.info("Stopped")
        return 0


if __name__ == "__main__":
    sys.exit(main())