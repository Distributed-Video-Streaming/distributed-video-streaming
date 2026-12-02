# DVS Testing Strategy

**Project:** Distributed Video Streaming (DVS)
**Document:** `docs/testing.md`
**Version:** 0.2 (draft for team review)
**Owner:** Architecture team
**Read first:** `docs/architecture.md` (§4, §12 decision D9 and D12, §13), `docs/protocol.md`

> This file says **which tests exist, who writes them, with which tool, and when a part counts as "done"**. It does not repeat how the parts work. For that, see the architecture and protocol files.

---

## 1. Test levels

| Level | What it checks | Needs other parts running? | Tool |
|---|---|---|---|
| **Unit** | One class or function alone | No | GoogleTest (C++), pytest (Python), Jest (JS) |
| **Protocol** | Both encoders/decoders agree with `protocol.md` | No | The same `vectors.json` loaded by GoogleTest and by pytest |
| **Integration** | Two real parts together (e.g. real Proxy + fake Source) | Yes, one fake side | pytest (Python team) |
| **System** | Whole chain: Source → Proxy → real browser | Yes, all of it | Jest + headless browser (Test team) |
| **Performance** | Speed, CPU, memory, many clients | Yes | pytest + `aiortc` fake clients + `psutil` (Python team) |

Ownership (decisions D9, D12): **unit = each team for its own code, except the browser unit tests, which the Test team writes (D9)**, **protocol = each team for its own side**, **integration = Python team**, **system = Test team**, **performance = Python team**. The Architecture team writes this file and `vectors.json` and does not write product tests.

The Test team uses **Jest only** (decision D9). Playwright/Puppeteer is a library called **from** Jest to drive a headless browser, not a second test framework.

## 2. Stand-ins (so no team waits for another)

| Script | Replaces | Used by |
|---|---|---|
| `scripts/fake_source.py` | The C++ Source. Sends a valid DVS stream from generated frames, with switches to send bad messages | Python team (integration), Test team |
| `scripts/fake_proxy.py` | The Python Proxy. Accepts a Source, replies `HELLO`, sends `START_SENDING`, prints what it received. **Written by the Python team** | C++ team |
| Mock `WebSocket` / `RTCPeerConnection` objects | The Proxy on the browser side | JS team (unit) |

Both scripts MUST follow `protocol.md` and be checked against `vectors.json`.

## 3. Test data

One small sample file is shared by everybody: `tests/data/sample.mp4`, 5 seconds, 640×360, 30 fps, H.264 video + AAC audio. Create it with:

```
ffmpeg -f lavfi -i testsrc=duration=5:size=640x360:rate=30 \
       -f lavfi -i sine=frequency=440:duration=5 \
       -c:v libx264 -pix_fmt yuv420p -c:a aac tests/data/sample.mp4
```

Also keep: one **video-only** file, one **corrupt** file (truncate the sample), one **unsupported** file (for example a text file renamed `.mp4`), and unit tests build tiny 2×2 frames in memory instead of using files.

## 4. What to test in each component

### 4.1 Video Source (C++), GoogleTest, C++ team

| Component | Tests |
|---|---|
| **Video File Reader** (`FileVideoSource`) | Opens a valid file; fails cleanly on missing / corrupt / unsupported file with a readable message; frame size and format are RGB24 640×360; timestamps start at 0 and increase; returns "end of file" after the last frame; `close()` twice is safe. The 147 existing tests stay and are extended |
| **Audio Source** (`FileAudioSource`) | Output is PCM S16LE, 48 kHz, 2 channels; chunk of 1,024 samples; timestamps increase; a file with no audio is reported as "no audio" |
| **Packetizer / protocol codec** | Encode each message type to the exact bytes in `vectors.json`; big-endian header; payload size fields correct; refuses a payload over 10 MB; sequence counter starts at 1 and increments |
| **Stream Transport** (`TcpStreamTransport`) | Against `fake_proxy.py`: handshake; waits for `START_SENDING` (sends nothing before it); `readExact`/`writeAll` handle partial reads and writes; reports peer closed; sends `STREAM_END` then `GOODBYE` |
| **Main loop** | Interleaves video and audio by timestamp; stops on `ERROR` or `GOODBYE`; exit code 0 / 1 / 2 as in architecture §18; unsupported media → exit 2 before connecting |

### 4.2 Video Proxy (Python), pytest, Python team

| Component | Tests |
|---|---|
| **Protocol codec** (`protocol.py`) | Decode/encode against `vectors.json`; every invalid vector gives the expected error code at the expected message |
| **Source Manager** | Handshake with `fake_source.py`; version mismatch → `ERROR`; second Source → `SOURCE_BUSY`; abrupt TCP close → session stops; read timeout while Streaming (the timeout counts only waiting for bytes, never time paused on a full queue); sends `START_SENDING` only when browser ready and `STREAM_START` valid |
| **Stream Manager + Frame Queues** | Queue holds max 30 and the producer waits when full; frames leave in timestamp order; video and audio queues independent; queue emptied on stop; no growth in memory when the consumer is slow |
| **Client Manager** | One browser at a time; client leaving triggers stop and `GOODBYE` to the Source; state machine moves only along the allowed transitions (architecture §8) |
| **Signaling Server** | `offer` → `answer`; invalid JSON → close 1003 and the Proxy survives; unknown `type` ignored/closed per Part B; `stream-ended` sent with the 3 reasons; serves the files in `browser/` (decision D10) |
| **WebRTC Manager** (behind the Adapter) | With a fake Adapter: tracks created, frames passed in order at the video rate (pacing), close releases everything. With real `aiortc`: see integration |
| **Graceful shutdown** | Ctrl+C cancels all tasks, closes sockets, exit code 0 |

### 4.3 Browser Client (JS), Jest, Test team (D9). The JS team keeps the code testable (injectable `WebSocket` / `RTCPeerConnection`)

| Component | Tests |
|---|---|
| **`signaling.js`** | Opens a WebSocket on Play; sends a valid `offer` JSON; handles `answer`; each `stream-ended` reason shows its own message; ignores unknown `type`; socket error shows an error state |
| **`webrtc.js`** | Creates the peer connection with receive-only video + audio; sets the remote description from the `answer`; attaches the incoming stream to the `<video>` element; closes on stop |
| **`app.js` / UI** | Play button starts everything; **autoplay-block**: sound starts after the Play click; status messages (connecting, playing, ended, error); Stop button; page still works after an error |
| **Config** | `config.js` URL used by signaling |

### 4.4 Protocol (both sides), shared

Both the C++ and the Python unit tests load `tests/protocol/vectors.json` and must give the same decoded result or the same error code for all 35 vectors, including the three byte-stream cases (1-byte reads, glued messages, truncation).

### 4.5 Integration (Python team)

| Test | Setup | Pass when |
|---|---|---|
| Handshake and media flow | Real Proxy + `fake_source.py` + `aiortc` fake client | Fake client receives N video frames and audio, in order |
| Source waits for browser | Source connects first, client 2 s later | Source sends no media for 2 s, then media flows |
| Browser leaves | Client disconnects mid-stream | Source gets `GOODBYE`, Proxy returns to idle, no leftover tasks |
| Source dies | Kill the fake Source | Client gets `stream-ended` with `source-disconnected` |
| Bad messages | `fake_source.py` switches (wrong size, wrong sequence, unknown type) | Proxy sends the right `ERROR`, closes, stays alive for the next Source |
| Real C++ Source | Actual Source binary + sample file | Same as the first row (run once the C++ transport exists) |

### 4.6 System (Test team, Jest)

| Test | Setup | Pass when |
|---|---|---|
| Happy path | Start Proxy + real Source + sample file; open the page in headless Chromium; press Play | Video element has non-zero size, `currentTime` advances, frames change |
| Audio | Same, check the audio track | Audio track exists and is not muted after Play |
| End of video | Let the 5 s file finish | Page shows "ended" |
| Source not started | Open the page with no Source | Page shows waiting/no-source state, no crash |
| Source killed mid-stream | Kill Source | Page shows `source-disconnected` message |
| Browser closed mid-stream | Close the page | Proxy log shows clean stop; Source exits |
| Missing file | Start Source with a bad path | Source exits with code 2 and a readable message, before connecting |

Headless WebRTC is not proven yet: the Test team confirms it in sprint 1, alongside the S1 quick check (architecture §15). If it fails in headless mode, fall back to headed Chromium with a virtual display.

### 4.7 Performance (Python team)

| Measure | Method | Target (to be confirmed by Spike S1) |
|---|---|---|
| Throughput Source → Proxy | `fake_source.py` sending as fast as allowed | Sustains 30 fps at 640×360 (about 21 MB/s) |
| CPU for 1 browser | `psutil` while 1 fake client plays 60 s | Stays under one core; no growth over time |
| Memory | `psutil` over 5 minutes | Flat (queue is bounded at 30 frames ≈ 21 MB) |
| Latency | Timestamp in frame vs time received by client | Documented, no hard limit |
| Many clients | 5, 10, 20 `aiortc` fake clients (needs the multi-viewer extension, architecture §17) | Documented where it breaks (not a requirement for first version) |
| A/V sync | Compare audio and video timestamps at the client | Drift under 100 ms |

## 5. Definition of Done (for a task)

A task is done only when:
1. Code is merged **and** its unit tests are in the same pull request.
2. All tests of that part pass locally and in CI.
3. If it touches the protocol, `protocol.md` and `vectors.json` were updated **first**, and both sides still pass.
4. Errors are logged at the right level (architecture §10) and not swallowed.
5. Another team member reviewed it.

## 6. How to run (target commands)

| Part | Command |
|---|---|
| C++ | `cmake -B build && cmake --build build && ctest --test-dir build` |
| Python unit + integration | `cd proxy && pytest tests/` (integration tests marked `-m integration`) |
| Performance | `pytest tests/performance -m performance` |
| JS unit | `cd browser && npm test` |
| System | `cd tests/system && npm test` (starts Proxy and Source by itself) |

## 7. Suggested order (milestones as in architecture §15)

| Milestone | Tests that must exist by then |
|---|---|
| M0 Foundations | `vectors.json` frozen; headless WebRTC trial result; S1 quick-check notes; `fake_source.py` and `fake_proxy.py` checked against the vectors |
| M1 Source → Proxy over TCP | `vectors.json` passes in C++ and Python; Source Manager unit tests; integration "handshake and media flow" |
| M2 Proxy core | Stream Manager + queue tests; state machine tests; Client Manager tests; graceful shutdown test; integration "Source waits for browser" and "Browser leaves" |
| M3 Signaling + WebRTC | Signaling Server and WebRTC Manager unit tests; browser Jest tests (Test team); first system test (happy path) |
| M4 End-to-end | Audio unit tests (C++, Python, browser); system tests "Audio" and "End of video" |
| M5 Quality | All error integration tests; failure system tests; performance numbers; shutdown tests |
| M6 Delivery | Full run of every suite in section 6, results recorded in `docs/performance.md` |

## 8. Open points

- Exact performance targets are confirmed by the first measurements (S1 quick check, then M5).
- CI: whether the team repo runs the tests automatically is not known yet. If it does not, the Definition of Done relies on local runs.
