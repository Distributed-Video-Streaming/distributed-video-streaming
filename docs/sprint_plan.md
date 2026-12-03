# DVS Sprint Plan

**Project:** Distributed Video Streaming (DVS)
**Document:** `docs/sprint_plan.md`
**Version:** 1.1 (draft for team review)
**Owner:** Architecture team
**Read first:** `docs/architecture.md` (§12, §15), `docs/protocol.md`, `docs/testing.md` (§7)
**Task details per team:** `docs/team_tasks.md` (task IDs used below)

> **Planning basis (architecture O1):** about **3 weeks** before the final review, planned as **3 sprints of 1 week each**, with the last **~4 days of sprint 3 kept as buffer**. If the review date is closer, sprint 3 shrinks first (M5 performance work is reduced, M6 delivery never moves).
>
> Rule from the architecture (§15): **a thin end-to-end slice first, then improve it.**
>
> **Consequence of the 4-day buffer:** sprint 3 has only about 3 working days before the buffer. So the plan moves work earlier: audio is built in sprint 2 (not sprint 3), error paths are built in sprint 2, and all documents and UML are drafted in sprints 1–2. Sprint 3 is integration, measurement, and polish.

---

## Sprint overview

| Sprint                | Milestones covered                                                | Goal in one sentence                                                                                                        |
| --------------------- | ----------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| **Sprint 1** (week 1) | M0 Foundations, M1 Source → Proxy over TCP, S1 quick check        | Protocol frozen, stand-ins ready, and a real C++ Source streams into a real Python Proxy over TCP.                          |
| **Sprint 2** (week 2) | M2 Proxy core, M3 Signaling + WebRTC, audio and error paths built | The Proxy manages sessions and buffers correctly, and a real browser plays video **and audio** from the Proxy over WebRTC.  |
| **Sprint 3** (week 3) | M4 End-to-end, M5 Quality, M6 Delivery                            | The 10-step system test passes, errors and performance are measured, and the project is presented. Last ~4 days are buffer. |

Dependencies between milestones (architecture §15): M1 needs M0. M2 needs M1. M3 needs M0 and S1 (runs in parallel with M1–M2 using stand-ins). M4 needs M2 and M3. M5 needs M4. M6 needs everything.

**About Spike S1:** the team will do it with AI help. It is a quick check (about 1 day), not a planning gate: the Python team confirms `aiortc` shows frames in a browser, records the numbers in `docs/spike_s1.md`, and tells Architecture only if it fails. The headless WebRTC trial (Test team) is the one real gate left.

---

## Sprint 1: Foundations and the first byte (M0, M1)

**Sprint goal:** every team can work without waiting for another (protocol frozen + stand-ins), and the Source → Proxy TCP link carries real video.

### C++ team (Source) (CPP-1 to CPP-5)

- `ProtocolMessage` encode/decode (16-byte header, big-endian); load `vectors.json` in GoogleTest, **all 35 vectors pass**.
- `readExact` / `writeAll` over TCP; `TcpStreamTransport` (connect, handshake, wait for `START_SENDING`, `MSG_NOSIGNAL`).
- Packetizer and main loop, video only for now: file → FFmpeg → 640×360 RGB24 → packetize → send.
- Test against `scripts/fake_proxy.py` until the real Proxy is ready.

### Python team (Proxy) (PY-1 to PY-6)

- **`scripts/fake_proxy.py` first (day 1–2):** the C++ team is blocked without it.
- `protocol.py` (encode/decode, `struct.unpack(">IIQ")`, error codes); all 35 vectors pass in pytest.
- Source Manager: asyncio TCP server, `reader.readexactly`, header validation in the order of protocol §3.8, state checks of §3.6, read timeout only while waiting for bytes in Streaming.
- `scripts/fake_source.py` (valid stream, with switches for bad messages).
- S1 quick check (about 1 day, with AI help): `aiortc` track visible in a browser; note pacing approach, CPU for 1 browser, A/V sync after Play click. Write `docs/spike_s1.md`.

### JS team (Browser) (JS-1 to JS-3)

- Rework `browser/`: keep the UI layout, remove HTTP catalog playback.
- `config.js` and `signaling.js` against a **mock WebSocket** (canned `offer`/`answer`/`stream-ended`).
- Define the status states (connecting, waiting-for-source, playing, ended, error) with Architecture.

### Test team (Jest) (TS-1 to TS-3)

- Headless WebRTC trial: can headless Chromium play a WebRTC track in the team's environment? If not, document the headed-Chromium + virtual display fallback.
- `tests/system` skeleton (Jest + Puppeteer/Playwright driven from Jest only, D9).
- Start Jest unit tests for `signaling.js` against the mock WebSocket.

### Sprint 1 done criteria

- `protocol.md` and `vectors.json` frozen; C++ and Python both pass all 35 vectors.
- `fake_source.py` and `fake_proxy.py` work and follow the frozen protocol.
- Headless WebRTC trial answered; S1 quick-check notes written.
- Real C++ Source streams a real file into the real Python Proxy: Proxy receives, validates, and logs `HELLO`, `STREAM_START`, and `VIDEO_DATA` (M1).
- Integration test "handshake and media flow" (fake Source + real Proxy) passes.

---

## Sprint 2: Proxy core, the browser plays, audio and errors built (M2, M3)

**Sprint goal:** the Proxy is a real proxy (sessions, states, bounded queues, clean shutdown), a browser completes signaling and plays video **and audio**, and both Source and Proxy already handle their error paths.

### Python team (Proxy) (PY-7 to PY-14)

- Stream Manager + bounded queues (`asyncio.Queue(maxsize=30)`), one for video and one for audio.
- Client Manager and the two session state machines with allowed-message checks.
- Signaling Server (`aiohttp` WebSocket): `offer` → `answer`, invalid JSON → close 1003 and survive, `stream-ended` with 3 reasons; serve `browser/` files (D10).
- WebRTC Manager behind the Adapter: **video and audio tracks**, paced from the same clock.
- Graceful shutdown (Ctrl+C, exit code 0). `START_SENDING` only when `STREAM_START` is valid **and** a browser is ready.
- Error integration tests: bad messages, Source dies, browser leaves.
- **Stretch (only if Architecture agrees, PY-14):** several viewers, each with its own bounded queue, frames dropped for a slow viewer (architecture §17).

### C++ team (Source) (CPP-6 to CPP-9)

- `IAudioSource` + `FileAudioSource` (48 kHz, 2 channels, S16LE; add `swresample` to CMake in all branches) with unit tests.
- Main loop interleaves video and audio by timestamp; `AUDIO_DATA` messages.
- Source error paths: invalid file exit code 2 before connecting, peer closed, `STREAM_END` then `GOODBYE`, exit codes 0/1/2.
- Support sprint: fix what integration with the real Proxy exposes.

### JS team (Browser) (JS-4 to JS-7)

- `webrtc.js`: receive-only video + audio peer connection, remote description from `answer`, attach stream to `<video>`, clean close.
- `app.js`: Play button (sound unblocked by the click), Stop button, status states.
- Keep `WebSocket` / `RTCPeerConnection` injectable so the Test team can mock them.
- Connect to the real Proxy as soon as the Signaling Server is up (daily sync with Python team).

### Test team (Jest) (TS-4 to TS-7)

- Jest unit tests for `signaling.js`, `webrtc.js`, `app.js` with mocks (D9: Test team owns them).
- System test "Happy path" in headless Chromium.
- System tests "Audio" and "End of video".
- Scaffolds for the failure system tests (source killed, browser closed, no source, missing file).

### Sprint 2 done criteria

- Queue tests pass: max 30, producer waits when full, timestamp order, emptied on stop.
- State machine tests pass: only the transitions of architecture §8.
- Browser connects to the real Proxy: Offer/Answer completes, video **and audio** arrive (M3).
- Integration tests "Source waits for browser", "Browser leaves", "Source dies", "Bad messages" pass.
- System happy-path test passes in headless Chromium.
- All drafts of `requirements.md`, `security.md`, `deployment.md` and the six UML diagrams exist.

---

## Sprint 3: End-to-end, quality, delivery (M4, M5, M6)

**Sprint goal:** the full 10-step system test passes with video **and** audio, error cases and performance are measured and documented, and the project is ready to show. **Last ~4 days are buffer: fixes only.**

### Days 1–3 (before buffer)

**M4 end-to-end (all teams, day 1):** run the 10-step flow with real Source, real Proxy, real browser. Video first, then audio on top. Fix integration issues.

**M5 quality (day 1–3):**

- Python team: performance script (`aiortc` fake clients + `psutil`): throughput, CPU, memory, latency, A/V drift < 100 ms; 1/2/5/10/20 clients as far as the Proxy supports (see PY-14). Numbers into `docs/performance.md` with the bottleneck explanation. If compressed packets are measured as needed, discuss with Architecture first, otherwise leave out.
- Test team: full system suite of testing.md §4.6 (audio, end of video, no source, source killed, browser closed, missing file).
- C++ team: remaining Source fixes found by the system tests.

**M6 delivery (day 2–3):**

- Architecture team: finalize the six UML diagrams and the docs (drafts already exist), check `docs/` against the deliverables checklist (architecture §19), presentation, demo script.
- All teams: README per component (how to build, run, configure; defaults from architecture §18).
- Full test run recorded: every suite of testing.md §6, results in `docs/performance.md` and the presentation.
- Demo rehearsed once end-to-end.

### Days 4–7: buffer

Fixes only. No new features. Final demo rehearsal.

### Sprint 3 done criteria

- The 10-step system test passes with video and audio, with the real C++ Source (M4).
- All error system tests pass; the Proxy survives bad input and stays alive for the next Source (M5).
- Performance table filled with measured numbers and bottleneck analysis (M5).
- Every box of the deliverables checklist (architecture §19) is checked; demo rehearsed (M6).
- Buffer days untouched by new features.

---

## Cross-team dependency map (who waits for whom)

| Blocked team   | Needs                                    | From             | Available            |
| -------------- | ---------------------------------------- | ---------------- | -------------------- |
| C++ team       | Frozen protocol + vectors                | Architecture     | Sprint 1, day 1–2    |
| C++ team       | `fake_proxy.py`                          | Python (PY-1)    | Sprint 1, day 2      |
| Python team    | Real Source for the last integration row | C++              | Sprint 1 end         |
| JS team        | Real Signaling Server                    | Python           | Sprint 2, mid        |
| Test team      | Headless-browser result                  | Test team itself | Sprint 1             |
| Test team      | Working Proxy + Source for system tests  | Python + C++     | Sprint 2, mid-to-end |
| Test team      | Injectable mocks in browser code         | JS               | Sprint 2, early      |
| Everyone       | Protocol clarifications                  | Architecture     | same day             |
| M5 performance | End-to-end working (M4)                  | all              | Sprint 3, day 1      |

## Standing rules

- **Definition of Done** for every task: testing.md §5 (code + unit tests in the same PR, tests pass, protocol docs updated first if touched, errors logged, one review).
- Protocol changes: Architecture first, then announcement, then code. Never code first.
- A blocked task is raised in the team channel the same day. A one-day silence in a 7-day sprint is 15% of the sprint.
- The headless WebRTC trial is the one gate that can change this plan; it lands in sprint 1 on purpose.
- Exit codes everywhere: `0` clean, `1` runtime error, `2` configuration or input error (architecture §18).
