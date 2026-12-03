# DVS Requirements Specification

**Project:** Distributed Video Streaming (DVS)
**Document:** `docs/requirements.md`
**Version:** 1.0 (draft for team review; replaces the HTTP-streaming version)
**Owner:** Architecture team
**Read first:** `docs/architecture.md`, `docs/protocol.md`

> This file says **what the system must do**. How it does it is in `architecture.md`; the exact messages are in `protocol.md`. IDs (FR = functional, NFR = non-functional) are used by tests and the final report.

---

## 1. Purpose and scope

DVS plays a video file in a web browser as a live stream, using three independent programs: **Video Source** (C++), **Video Proxy** (Python), **Browser Client** (JavaScript). The first version serves one Source and one browser. Audio is included (decision D11).

**Out of scope** (unless time remains after M5): multiple Sources or channels, authentication, adaptive bitrate, transcoding, Docker, load balancing, auto-retry of the Source connection.

## 2. Functional requirements

### 2.1 Video Source (C++)
| ID | Requirement |
|---|---|
| FR-S1 | Accept a video file name as its first argument. |
| FR-S2 | Open the file with FFmpeg; if it is missing, corrupt or unsupported, print a readable message and exit with code 2 **before** connecting. |
| FR-S3 | Decode video to RGB24 at 640×360 by default (`--width`, `--height`). |
| FR-S4 | Decode audio to PCM S16LE, 48 kHz, 2 channels, in chunks of 1,024 samples. A file without audio streams video only. |
| FR-S5 | Connect to the Proxy over TCP (`--proxy-host`, `--proxy-port`, default `127.0.0.1:5000`) and follow the handshake of `protocol.md`. |
| FR-S6 | Send nothing until `START_SENDING` arrives. |
| FR-S7 | Send video and audio interleaved by timestamp, then `STREAM_END`, then `GOODBYE`. |
| FR-S8 | Detect communication failures (peer closed, send error) and close cleanly without crashing (`MSG_NOSIGNAL`). |
| FR-S9 | Log with levels INFO, WARNING, ERROR (`--log-level`); never log file system paths. |

### 2.2 Video Proxy (Python)
| ID | Requirement |
|---|---|
| FR-P1 | Listen for Sources on TCP (`--source-port`, default 5000) and serve the page plus WebSocket signaling (`--web-port`, default 8080) on `--host` (default `127.0.0.1`). |
| FR-P2 | Read and validate every Source message in the order of `protocol.md` §3.8; bad input closes the session and never crashes the Proxy. |
| FR-P3 | Accept one Source at a time; a second Source gets `ERROR SOURCE_BUSY`. |
| FR-P4 | Keep two bounded frame queues (video, audio), default 30 frames (`--queue-size`); when full, stop reading so TCP slows the Source. |
| FR-P5 | Send `START_SENDING` only when `STREAM_START` is valid **and** a browser is ready. |
| FR-P6 | Run the session state machines of architecture §8. |
| FR-P7 | Exchange `offer` / `answer` over WebSocket; invalid JSON closes the socket with 1003 and the Proxy survives. |
| FR-P8 | Send video and audio to the browser over WebRTC, released at the video's real frame rate (pacing), from the same clock. |
| FR-P9 | Tell the browser `stream-ended` with reason `finished`, `source-disconnected` or `error`. |
| FR-P10 | If the browser leaves, stop the stream and send `GOODBYE` to the Source (P13). |
| FR-P11 | Shut down gracefully on Ctrl+C (cancel tasks, drain queues, close sockets, exit code 0). |
| FR-P12 | After any session ends, stay alive and ready for the next Source. |

### 2.3 Browser Client (JS)
| ID | Requirement |
|---|---|
| FR-B1 | Show a Play button; pressing it opens the WebSocket and starts the session (this click also unblocks sound). |
| FR-B2 | Send an `offer` that asks to receive one video and one audio track, then handle the `answer`. |
| FR-B3 | Show video and play audio in the `<video>` element. |
| FR-B4 | Show the connection status (connecting, waiting-for-source, playing, ended, error) and a different message for each `stream-ended` reason. |
| FR-B5 | Offer a Stop button; the page keeps working after an error. |
| FR-B6 | Ignore unknown signaling message types safely. |

## 3. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-1 | **Performance:** sustain 30 fps at 640×360 from Source to one browser on one machine; CPU, memory, latency, and many-client behavior are measured and reported in `docs/performance.md`. |
| NFR-2 | **A/V sync:** audio and video drift under 100 ms at the client. |
| NFR-3 | **Memory:** the Proxy's memory stays flat (queues bounded). |
| NFR-4 | **Robustness:** malformed packets, killed Source, killed browser never crash the Proxy. |
| NFR-5 | **Security:** see `docs/security.md`; default listen address is `127.0.0.1`. |
| NFR-6 | **Maintainability:** parts are separated by interfaces (`IVideoSource`, `IAudioSource`, `IStreamTransport`, WebRTC Adapter). |
| NFR-7 | **Testability:** every component has unit tests; protocol agreement is proven by the shared 35 vectors. |
| NFR-8 | **Portability:** Source builds with CMake; Proxy installs with `requirements.txt`; browser is a recent Chromium-based browser. |
| NFR-9 | **Observability:** every ERROR log says what happened and in which session. |
| NFR-10 | **Exit codes (both programs):** 0 clean, 1 runtime error, 2 configuration or input error. |

## 4. Assumptions and constraints

- Source, Proxy and browser normally run on one machine; a network demo means setting the Proxy host and the Source's `--proxy-host`.
- Chosen technologies: C++/FFmpeg/CMake, Python/`asyncio`/`aiohttp`/`aiortc`, HTML/CSS/JS (architecture §13.2).
- The review is about 3 weeks away (O1), planned in `docs/sprint_plan.md`.

## 5. Traceability

| Requirement group | Main tests (see `testing.md`) |
|---|---|
| FR-S* | GoogleTest unit tests (§4.1), system "Missing file" |
| FR-P* | pytest unit (§4.2), integration (§4.5) |
| FR-B* | Jest unit (§4.3), system tests (§4.6) |
| NFR-1…3 | Performance tests (§4.7) |
| NFR-4 | Integration "Bad messages", system "Source killed" |
