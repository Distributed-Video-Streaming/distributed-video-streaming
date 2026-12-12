# Browser Client (JS team)

Plain HTML, CSS and JavaScript. No framework, no build step. One page that plays the live stream from the Video Proxy over WebRTC (video and audio).

## Folder layout

```
browser/
├── css/
│   └── style.css          Styles
├── js/
│   ├── config.js          Signaling address (same host:port as the page + /ws) and timeouts
│   ├── signaling.js       SignalingClient: JSON over WebSocket
│   ├── webrtc.js          WebRTCClient: receive-only video + audio
│   └── app.js             App: wires the page, status, errors
├── scripts/
│   └── fake_webRTC.py     Fake Proxy: signaling + real WebRTC media, no Source needed
├── index.html             Page: video, status, Play / Stop
├── package.json           Jest setup (npm install, npm test)
└── README.md
```

## Run it with the fake Proxy

**1. Install the Python libraries (once).** Python 3.10 to 3.12 is recommended.

```
python -m pip install aiohttp aiortc numpy av
```

| Library | Why |
|---------|-----|
| `aiohttp` | HTTP + WebSocket server (serves the page, signaling on `/ws`) |
| `aiortc` | WebRTC on the server side |
| `numpy` | Generates the test video frames and the audio tone |
| `av` | Builds the video/audio frames (installed with aiortc, listed to be sure) |

Check: `python -c "import av, aiortc, aiohttp; print('ok')"`

**2. Start the fake Proxy** (from the `scripts/` folder, keep the terminal open):

```
cd scripts
python fake_webRTC.py --web-dir ..
```

`--web-dir ..` means "the folder above `scripts/`", which is `browser/` where `index.html` is. The terminal must print `Serving the page from ...`. If it prints `No browser/index.html found`, the path is wrong and you will see the plain white built-in test page instead of ours.

**3. Open** `http://127.0.0.1:8080/` in Chrome and press **Play**. You should see moving colour bars and hear a tone. Stop the server with `Ctrl+C`.

**4. See every "ended" state.** While playing, open one of these in another tab:

```
http://127.0.0.1:8080/control/end?reason=finished
http://127.0.0.1:8080/control/end?reason=source-disconnected
http://127.0.0.1:8080/control/end?reason=error
```

Other options: `--no-audio`, `--port 9000`, `--width 640 --height 360`. `/status` shows the server side state as JSON.

### Why not double-click index.html?

- The page finds the Proxy from its own address (`ws://host:port/ws`, see `js/config.js`). A double-click opens `file:///...`, which has no host and port.
- The WebSocket and the WebRTC server only exist when the Proxy (or the fake) is running, and the Proxy is also the web server for this page (architecture decision D10). Running it the same way now means the final demo works the same.
- Browsers restrict some features for `file://` pages.

So always open the page from `http://127.0.0.1:8080/`.

## Status

One element (`#status`, `data-state`) shows the state (names for JS-3):

| State | When |
|-------|------|
| `idle` | Page loaded, or Stop pressed |
| `connecting` | Play pressed, until WebRTC is connected (15 s timeout) |
| `waiting-for-source` | WebRTC connected, no video frames yet (Source not started) |
| `playing` | The video element is playing frames |
| `ended` | `stream-ended` with reason `finished` or `source-disconnected` (`data-reason` has the reason) |
| `error` | `stream-ended` with reason `error`, connection failed or lost, or the server rejected us |

## Signaling (protocol.md Part B)

| Direction | Message |
|-----------|---------|
| Browser to Proxy | `{"type":"offer","sdp":"..."}` (once, after ICE gathering is finished: there are no separate ICE messages) |
| Proxy to Browser | `{"type":"answer","sdp":"..."}` |
| Proxy to Browser | `{"type":"stream-ended","reason":"finished" \| "source-disconnected" \| "error"}` |

Close codes: `1013` another browser is already connected, `1003` / `1008` the server rejected a message, `1001` server shutting down. Any other unexpected close is shown as a lost connection.

## Testing (JS-6)

`SignalingClient`, `WebRTCClient` and `App` receive their dependencies in the constructor (`WebSocket`, `RTCPeerConnection`, `MediaStream`, config), so Jest can pass mocks. Each file exports its class with `module.exports`. Run with `npm install` then `npm test`.

## Changes from the Sprint 2 code, and why

| Change | Why (source) |
|--------|--------------|
| Home page, `watch.html`, film catalog, local mp4 mode and `?proxy=1` removed. Now one `index.html` with video, Play, Stop, status. | JS-1: "remove HTTP catalog playback"; the repo structure lists one page with a `<video>`, a Play button and the status. Also the Proxy serves `browser/` at `/` (PY-9, D10). |
| `player.js` removed, logic moved into `app.js`. | The structure gives `app.js` the job of Play/Stop and status; `player.js` is not in it. |
| New `config.js`: signaling URL is `ws://<page host:port>/ws`. | Structure: "same address the page was loaded from". Hard-coded `localhost:8080` removed. |
| Offer asks for video and audio (`recvonly` for both). | JS-4: receive-only video + audio. Sprint 2 asked for video only. |
| Offer is sent only after ICE gathering finishes (3 s limit). `candidate` messages removed. | protocol.md Part B has no ICE messages; the fake server states the browser must wait for ICE before the offer. |
| Video and audio tracks are put in one `MediaStream`. | One `<video>` element must play both tracks. |
| New states `idle`, `waiting-for-source`, `playing`, `ended`, `error` replace connecting/connected/disconnected. | JS-3 and testing needs. "Connected" meant different things; waiting for the Source is now visible. |
| `stream-ended` handled with its 3 reasons; Stop and ended both close the socket and the peer connection. | PY-9 / Part B. Closing frees the "one browser at a time" slot. |
| Close codes 1013, 1003, 1008, 1001 show their own messages. | Part B rules (second browser closed with 1013, bad messages 1003/1008). |
| Old `{type:"error"}` message removed. | Not part of Part B. |
| Seek bar, rewind, time display, play/pause button removed. Mute, volume, PiP, fullscreen kept. | It is a live stream: no duration, no seeking. Play/Stop start and end the session. |
| `SignalingClient`, `WebRTCClient`, `App` take injected `WebSocket`, `RTCPeerConnection`, `MediaStream`, config and export with `module.exports`. | JS-6 and TS-4: Test team must be able to mock them in Jest. |
| `package.json` added (Jest + jsdom). | Structure lists it under browser/. |
| Sample mp4 and design screenshots removed from `browser/`. | Test videos live in `tests/data/` (shared). Not needed by the page. |
| CSS merged into one `style.css` and trimmed to what the page uses. | Simplicity; the Relay look is kept. |
