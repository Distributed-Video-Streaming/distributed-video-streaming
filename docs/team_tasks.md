# DVS Team Tasks

**Project:** Distributed Video Streaming (DVS)
**Document:** `docs/team_tasks.md`
**Version:** 1.0 (draft for team review)
**Owner:** Architecture team
**Read first:** `docs/sprint_plan.md` (schedule), `docs/testing.md` (Definition of Done, §5), `docs/protocol.md`

> One table per team. **S1/S2/S3** = sprint. Every task follows the Definition of Done (code + unit tests in the same PR, tests pass, protocol docs first if touched, errors logged, one review). Spike S1 is only a quick check (about 1 day, with AI help), see PY-5.

---


## C++ team (Source)

| ID | Task | Sprint | Depends on | Done when |
|---|---|---|---|---|
| CPP-1 | `ProtocolMessage` encode/decode (16-byte header, big-endian) and load `vectors.json` in GoogleTest | S1 | AR-1 (draft is enough to start) | All 35 vectors pass |
| CPP-2 | `readExact` / `writeAll` handling partial reads and writes | S1 | none | Unit tests with 1-byte reads pass |
| CPP-3 | `TcpStreamTransport`: connect, handshake, wait for `START_SENDING`, `MSG_NOSIGNAL`, sequence counters | S1 | CPP-1, CPP-2, PY-1 | Handshake works against `fake_proxy.py`; sends nothing before `START_SENDING` |
| CPP-4 | Packetizer and video main loop: file → FFmpeg → 640×360 RGB24 → `VIDEO_DATA` | S1 | CPP-3 | Real file streams to `fake_proxy.py` |
| CPP-5 | Real Source into real Proxy | S1 | PY-3 | Proxy logs `HELLO`, `STREAM_START`, `VIDEO_DATA` (M1) |
| CPP-6 | `IAudioSource` + `FileAudioSource` (48 kHz, 2 ch, S16LE, 1,024-sample chunks); add `swresample` to CMake (all branches) | S2 | none | PCM format, chunk size, timestamps, no-audio file tests pass |
| CPP-7 | Main loop interleaves video and audio by timestamp; `AUDIO_DATA` | S2 | CPP-4, CPP-6 | Real Proxy accepts the mixed stream |
| CPP-8 | Error paths: invalid file → exit 2 before connecting; peer closed; `STREAM_END` then `GOODBYE`; stop on `ERROR`/`GOODBYE`; exit codes 0/1/2 | S2 | CPP-4 | Unit tests and system test "missing file" pass |
| CPP-9 | Integration support: fix what the real Proxy exposes (partial reads, sequence, messages) | S2 | PY-3 | No open integration bug |
| CPP-10 | Fixes from system tests; README (build, run, defaults of architecture §18) | S3 | TS-8 | README reviewed; ctest green |

---

## Python team (Proxy)

| ID | Task | Sprint | Depends on | Done when |
|---|---|---|---|---|
| PY-1 | `scripts/fake_proxy.py`: accepts a Source, replies `HELLO`, sends `START_SENDING`, prints what it received (**first task, C++ is blocked on it**) | S1 day 1–2 | none | C++ team can connect |
| PY-2 | `protocol.py`: encode/decode, `struct.unpack(">IIQ")`, message classes, error codes | S1 | AR-1 | All 35 vectors pass in pytest |
| PY-3 | Source Manager: asyncio TCP server, `readexactly`, validation in the order of protocol §3.8, state checks §3.6, handshake timeout, read timeout in Streaming that counts only waiting for bytes | S1 | PY-2 | Unit tests pass; `SOURCE_BUSY` for a second Source |
| PY-4 | `scripts/fake_source.py` with switches for bad messages | S1 | PY-2 | Used by integration tests |
| PY-5 | S1 quick check (about 1 day, with AI): `aiortc` track visible in a real browser; note pacing, CPU for 1 browser at 640×360/30 fps, A/V sync | S1 | none | `docs/spike_s1.md` written; Architecture told only if it fails |
| PY-6 | Integration test "handshake and media flow" (fake Source + real Proxy) | S1 | PY-3, PY-4 | Test passes |
| PY-7 | Stream Manager + two bounded queues (`asyncio.Queue(maxsize=30)`, producer waits when full) | S2 | PY-3 | Queue tests: max 30, order, emptied on stop, no memory growth |
| PY-8 | Client Manager and the two session state machines (architecture §8) | S2 | PY-3 | Only allowed transitions possible |
| PY-9 | Signaling Server (`aiohttp`): `offer` → `answer`, bad JSON → close 1003 and survive, 3 `stream-ended` reasons, serve `browser/` (D10) | S2 | PY-8 | Real browser gets an answer |
| PY-10 | WebRTC Manager behind the Adapter (`aiortc`): video and audio tracks, paced from the same clock | S2 | PY-7, PY-9 | Browser plays video and audio |
| PY-11 | Graceful shutdown (Ctrl+C, drain, close, exit 0); `START_SENDING` only when `STREAM_START` valid **and** browser ready | S2 | PY-7, PY-10 | Shutdown test passes |
| PY-12 | Integration tests "Source waits for browser" and "Browser leaves" | S2 | PY-10 | Both pass |
| PY-13 | Integration tests "Source dies" and "Bad messages" (Proxy stays alive for the next Source) | S2 | PY-10 | Both pass |
| PY-14 | **Stretch, needs AR-9:** several viewers, one bounded queue each, frames dropped for a slow viewer (architecture §17) | S2–S3 | PY-10, AR-9 | Two browsers watch; slow one does not stall the other |
| PY-15 | Performance script (`aiortc` fake clients + `psutil`): throughput, CPU, memory, latency, A/V drift; 1/2/5/10/20 clients as far as supported | S3 day 1–2 | M4, PY-14 (for many clients) | Script runs repeatably |
| PY-16 | `docs/performance.md` with numbers and bottleneck explanation; README for `proxy/` | S3 | PY-15 | Table filled; compressed-packet idea discussed with Architecture only if measured as needed |

---

## JS team (Browser)

| ID | Task | Sprint | Depends on | Done when |
|---|---|---|---|---|
| JS-1 | Rework `browser/`: keep the UI layout, remove HTTP catalog playback | S1 | none | Page loads with Play and Stop |
| JS-2 | `config.js` and `signaling.js` against a mock WebSocket | S1 | AR-1 (Part B) | Works with canned messages |
| JS-3 | Status display states: connecting, waiting-for-source, playing, ended, error | S1 | AR (agree names) | States defined and shown |
| JS-4 | `webrtc.js`: receive-only video + audio, remote description from `answer`, attach to `<video>`, clean close | S2 | JS-2 | Works against the real Proxy |
| JS-5 | `app.js`: Play starts the session (click unblocks sound), Stop, status wired | S2 | JS-3, JS-4 | Full flow in the browser |
| JS-6 | Keep `WebSocket` / `RTCPeerConnection` injectable so Test team can mock them | S2 early | none | Test team confirms testable |
| JS-7 | Connect to the real Proxy as soon as the Signaling Server is up; daily sync with Python team | S2 mid | PY-9 | Offer/Answer completes |
| JS-8 | Fixes from system tests; README (how to run the page) | S3 | TS-8 | README reviewed |

---

## Test team (Jest only, D9)

| ID | Task | Sprint | Depends on | Done when |
|---|---|---|---|---|
| TS-1 | Headless WebRTC trial: can headless Chromium play a WebRTC track here? If not, document headed Chromium + virtual display | S1 | none | Result written in `testing.md` open points |
| TS-2 | `tests/system` skeleton (Jest + Puppeteer/Playwright from Jest, starts Proxy and Source itself) | S1 | TS-1 | `npm test` runs an empty suite |
| TS-3 | Start Jest unit tests for `signaling.js` (mock WebSocket) | S1 | JS-2 | Tests pass |
| TS-4 | Jest unit tests for `signaling.js`, `webrtc.js`, `app.js` (mocks), as in testing.md §4.3 | S2 | JS-4, JS-5, JS-6 | `cd browser && npm test` green |
| TS-5 | System test "Happy path": video element non-zero size, `currentTime` advances, frames change | S2 | PY-10, CPP-5 | Passes headless |
| TS-6 | System tests "Audio" and "End of video" | S2 | TS-5, CPP-7 | Pass |
| TS-7 | Scaffolds for "Source not started", "Source killed", "Browser closed", "Missing file" | S2 | TS-5 | Scaffolds in place |
| TS-8 | Full system suite of testing.md §4.6 | S3 day 1–3 | M4 | All pass |
| TS-9 | Record the full run (every suite of testing.md §6) and give results to Architecture | S3 | TS-8 | Results in `docs/performance.md` and presentation |

---

## Shared checkpoints

| When | Check | Who |
|---|---|---|
| End S1 | 35 vectors pass in C++ and Python; real Source → real Proxy (M1) | C++, Python |
| Mid S2 | Browser completes Offer/Answer with the real Proxy | JS, Python |
| End S2 | Happy path system test passes; video **and** audio play | all |
| S3 day 1 | 10-step end-to-end flow works (M4) | all |
| S3 day 3 | Performance table filled, docs complete, demo rehearsed | Python, Architecture |
| S3 day 4–7 | Buffer: fixes only | all |

## Sprint coverage per team

| Team | Sprint 1 | Sprint 2 | Sprint 3 |
|---|---|---|---|
| C++ | CPP-1 to CPP-5 | CPP-6 to CPP-9 | CPP-10 |
| Python | PY-1 to PY-6 | PY-7 to PY-14 | PY-15, PY-16 (PY-14 may extend) |
| JS | JS-1 to JS-3 | JS-4 to JS-7 | JS-8 |
| Test | TS-1 to TS-3 | TS-4 to TS-7 | TS-8, TS-9 |

AR-14 (answer protocol questions the same day) runs through all three sprints.