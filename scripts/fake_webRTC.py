#!/usr/bin/env python3
"""
fake_webrtc_server.py - stand-in for the Video Proxy, for the JS and Test teams.

It speaks Part B of docs/protocol.md (signaling over WebSocket) and sends real
WebRTC media, but it needs NO Source, NO TCP and NO DVS protocol: the video
(moving colour bars + a frame counter) and the audio (440 Hz tone) are generated
here. So the browser code can be tried against real WebRTC from day one.

What it does
  * GET  /            -> browser/index.html (if --web-dir has one), else the built-in test page
  * GET  /dev         -> the built-in test page (always available)
  * WS   /ws          -> signaling: offer -> answer, then stream-ended on demand
  * GET  /status      -> JSON: is a browser connected, WebRTC state, frames sent
  * GET  /control/end?reason=finished|source-disconnected|error
                      -> sends {"type":"stream-ended","reason":...} to the browser
                         (so the JS/Test teams can see every "ended" state at once)

Rules from protocol.md Part B that it follows
  * one browser at a time (a second WebSocket is closed with code 1013)
  * invalid JSON, a non-object, or a missing/empty "sdp"  -> close 1003, server keeps running
  * unknown "type" or wrong order (offer twice)           -> close 1008, logged
  * the browser creates the offer, the server answers; no separate ICE messages,
    so the browser MUST wait for ICE gathering to finish before sending the offer

Usage
  pip install aiohttp aiortc numpy
  python fake_webrtc_server.py                      # http://127.0.0.1:8080
  python fake_webrtc_server.py --web-dir ../browser # serve the real page from browser/
  python fake_webrtc_server.py --no-audio           # video only
"""
import argparse
import asyncio
import json
import os
import sys
import time
from fractions import Fraction

import av
import numpy as np
from aiohttp import WSMsgType, web
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import AudioStreamTrack, VideoStreamTrack

REASONS = ("finished", "source-disconnected", "error")


def log(level, msg):
    print(f"[{level}] {msg}", flush=True)


# --------------------------------------------------------------------------- media
def make_frame(n, w, h):
    """RGB frame n: background colour changes, a white bar moves, and the bottom
    strip shows n in binary (16 blocks) so a test can see that frames change."""
    img = np.empty((h, w, 3), dtype=np.uint8)
    img[:] = ((n * 3) % 256, (n * 2) % 256, 128)
    x = (n * 8) % w
    img[:, x:x + 20] = 255
    for i in range(16):
        bit = (n >> i) & 1
        img[max(0, h - 24):h, i * 16:(i + 1) * 16] = 255 if bit else 0
    return img


class ColorBarsTrack(VideoStreamTrack):
    """Video track. VideoStreamTrack.next_timestamp() paces it at 30 fps."""

    def __init__(self, width, height):
        super().__init__()
        self.width, self.height, self.sent = width, height, 0

    async def recv(self):
        pts, time_base = await self.next_timestamp()
        frame = av.VideoFrame.from_ndarray(make_frame(self.sent, self.width, self.height), format="rgb24")
        frame.pts, frame.time_base = pts, time_base
        self.sent += 1
        return frame


class SineAudioTrack(AudioStreamTrack):
    """Audio track: 440 Hz tone, 48 kHz stereo, 20 ms frames, paced in real time."""

    RATE, SAMPLES = 48000, 960

    def __init__(self, freq=440):
        super().__init__()
        self.freq, self.sent, self._t0, self._n = freq, 0, None, 0

    async def recv(self):
        if self._t0 is None:
            self._t0 = time.time()
        wait = self._t0 + self._n / self.RATE - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
        idx = np.arange(self._n, self._n + self.SAMPLES)
        mono = (0.3 * 32767 * np.sin(2 * np.pi * self.freq * idx / self.RATE)).astype(np.int16)
        stereo = np.repeat(mono[:, None], 2, axis=1).reshape(1, -1)  # packed L R L R ...
        frame = av.AudioFrame.from_ndarray(stereo, format="s16", layout="stereo")
        frame.sample_rate, frame.pts, frame.time_base = self.RATE, self._n, Fraction(1, self.RATE)
        self._n += self.SAMPLES
        self.sent += 1
        return frame


# ------------------------------------------------------------------------ signaling
class State:
    def __init__(self):
        self.ws = None
        self.pc = None
        self.video = None
        self.audio = None


async def make_answer(state, args, sdp):
    """Build the RTCPeerConnection for one browser and return it (answer is set)."""
    pc = RTCPeerConnection()

    @pc.on("connectionstatechange")
    async def on_state():
        log("INFO", f"WebRTC connection state: {pc.connectionState}")
        if pc.connectionState == "failed":
            await pc.close()

    try:
        await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
        offered = {t.kind for t in pc.getTransceivers()}  # only answer m-lines that were offered
        if not offered:  # aiortc silently accepts text that is not an SDP, so check it ourselves
            raise ValueError("the offer contains no audio or video media section")
        if "video" in offered:
            state.video = ColorBarsTrack(args.width, args.height)
            pc.addTrack(state.video)
        if "audio" in offered and not args.no_audio:
            state.audio = SineAudioTrack()
            pc.addTrack(state.audio)
        await pc.setLocalDescription(await pc.createAnswer())
    except Exception:
        await pc.close()
        raise
    return pc


async def ws_handler(request):
    state, args = request.app["state"], request.app["args"]
    ws = web.WebSocketResponse()
    await ws.prepare(request)

    if state.ws is not None and not state.ws.closed:
        log("WARNING", "second browser refused (one browser at a time)")
        await ws.close(code=1013, message=b"busy")
        return ws

    state.ws, state.pc, state.video, state.audio = ws, None, None, None
    got_offer = False
    log("INFO", "Browser connected (WebSocket)")
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                log("WARNING", "non-text WebSocket frame, closing 1003")
                await ws.close(code=1003, message=b"text only")
                break
            try:
                data = json.loads(msg.data)
            except ValueError:
                log("WARNING", "invalid JSON from browser, closing 1003")
                await ws.close(code=1003, message=b"invalid JSON")
                break
            if not isinstance(data, dict):
                log("WARNING", "JSON message is not an object, closing 1003")
                await ws.close(code=1003, message=b"expected a JSON object")
                break

            mtype = data.get("type")
            if mtype == "offer" and not got_offer:
                sdp = data.get("sdp")
                if not isinstance(sdp, str) or not sdp.strip():
                    log("WARNING", "offer without a usable sdp, closing 1003")
                    await ws.close(code=1003, message=b"missing sdp")
                    break
                got_offer = True
                try:
                    state.pc = await make_answer(state, args, sdp)
                except Exception as e:  # bad SDP etc.: the server must survive
                    log("WARNING", f"could not use the offer ({type(e).__name__}: {e}), closing 1003")
                    await ws.close(code=1003, message=b"bad sdp")
                    break
                await ws.send_json({"type": "answer", "sdp": state.pc.localDescription.sdp})
                log("INFO", "offer received, answer sent")
            else:
                log("WARNING", f"unexpected message type {mtype!r} (offer already received: {got_offer}), closing 1008")
                await ws.close(code=1008, message=b"unexpected message")
                break
    finally:
        log("INFO", "Browser WebSocket closed")
        if state.pc is not None:
            await state.pc.close()
        if state.ws is ws:
            state.ws = state.pc = state.video = state.audio = None
    return ws


# ------------------------------------------------------------------- helper routes
async def status(request):
    s = request.app["state"]
    connected = s.ws is not None and not s.ws.closed
    return web.json_response({
        "browser_connected": connected,
        "connection_state": s.pc.connectionState if s.pc else None,
        "video_frames_sent": s.video.sent if s.video else 0,
        "audio_frames_sent": s.audio.sent if s.audio else 0,
    })


async def control_end(request):
    reason = request.query.get("reason", "finished")
    if reason not in REASONS:
        return web.json_response({"error": f"reason must be one of {REASONS}"}, status=400)
    ws = request.app["state"].ws
    if ws is None or ws.closed:
        return web.json_response({"error": "no browser connected"}, status=409)
    await ws.send_json({"type": "stream-ended", "reason": reason})
    log("INFO", f"stream-ended ({reason}) sent to the browser")
    return web.json_response({"sent": reason})


DEV_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>fake_webrtc_server test page</title></head>
<body style="font-family:sans-serif;max-width:720px;margin:2em auto">
<h3>fake_webrtc_server test page</h3>
<p>Status: <b id="status">idle</b></p>
<button id="play">Play</button> <button id="stop">Stop</button><br><br>
<video id="v" autoplay playsinline controls width="640" height="360" style="background:#000"></video>
<script>
const $ = id => document.getElementById(id);
let ws = null, pc = null;
const setStatus = s => { $('status').textContent = s; };
function stop(label) { if (pc) pc.close(); if (ws) ws.close(); pc = ws = null; setStatus(label || 'stopped'); }
$('stop').onclick = () => stop();
$('play').onclick = async () => {
  setStatus('connecting');
  ws = new WebSocket(`ws://${location.host}/ws`);
  pc = new RTCPeerConnection();
  pc.addTransceiver('video', {direction: 'recvonly'});
  pc.addTransceiver('audio', {direction: 'recvonly'});
  pc.ontrack = e => { if ($('v').srcObject !== e.streams[0]) $('v').srcObject = e.streams[0]; $('v').play().catch(()=>{}); };
  pc.onconnectionstatechange = () => { if (pc && pc.connectionState === 'connected') setStatus('playing'); };
  ws.onmessage = async ev => {
    const m = JSON.parse(ev.data);
    if (m.type === 'answer') await pc.setRemoteDescription({type: 'answer', sdp: m.sdp});
    else if (m.type === 'stream-ended') stop('ended: ' + m.reason);
  };
  ws.onclose = () => { if (pc) setStatus('socket closed'); };
  await pc.setLocalDescription(await pc.createOffer());
  // No separate ICE messages: wait until the offer SDP contains the candidates.
  await new Promise(res => {
    if (pc.iceGatheringState === 'complete') return res();
    pc.onicegatheringstatechange = () => { if (pc.iceGatheringState === 'complete') res(); };
    setTimeout(res, 3000);
  });
  if (ws.readyState !== 1) await new Promise(res => ws.addEventListener('open', res, {once: true}));
  ws.send(JSON.stringify({type: 'offer', sdp: pc.localDescription.sdp}));
};
</script></body></html>
"""


async def dev_page(request):
    return web.Response(text=DEV_PAGE, content_type="text/html")


def find_web_dir(arg):
    candidates = [arg] if arg else ["browser", os.path.join("..", "browser")]
    for c in candidates:
        if c and os.path.isfile(os.path.join(c, "index.html")):
            return os.path.abspath(c)
    return None


async def on_shutdown(app):
    s = app["state"]
    if s.ws is not None and not s.ws.closed:
        await s.ws.close(code=1001, message=b"server shutting down")
    if s.pc is not None:
        await s.pc.close()


def main():
    p = argparse.ArgumentParser(description="Fake Proxy for the JS and Test teams: signaling + real WebRTC media, no Source needed.")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--web-dir", help="folder with index.html to serve at / (default: ./browser or ../browser if present)")
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=360)
    p.add_argument("--no-audio", action="store_true", help="do not send an audio track")
    args = p.parse_args()
    if args.width < 256 or args.height < 24:
        p.error("--width must be >= 256 and --height >= 24 (the frame counter strip needs room)")

    web_dir = find_web_dir(args.web_dir)
    app = web.Application()
    app["state"], app["args"] = State(), args
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/status", status)
    app.router.add_get("/control/end", control_end)
    app.router.add_post("/control/end", control_end)
    app.router.add_get("/dev", dev_page)
    if web_dir:
        app.router.add_get("/", lambda r: web.FileResponse(os.path.join(web_dir, "index.html")))
        app.router.add_static("/", web_dir)
        log("INFO", f"Serving the page from {web_dir}")
    else:
        app.router.add_get("/", dev_page)
        log("INFO", "No browser/index.html found: / shows the built-in test page")
    app.on_shutdown.append(on_shutdown)

    log("INFO", f"Open http://{args.host}:{args.port}/   (built-in test page: /dev)")
    log("INFO", f"Signaling: ws://{args.host}:{args.port}/ws   End the stream: /control/end?reason=finished|source-disconnected|error")
    try:
        web.run_app(app, host=args.host, port=args.port, print=None)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())