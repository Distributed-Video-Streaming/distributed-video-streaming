# Architecture: Distributed Video Streaming

**Status:** Draft v0.5 — Architecture Team
**Follows:** the course chapter *"Engineering a Distributed Video Streaming Application"* (the doctor's text). Where we add to the chapter or differ from it, section 12.4 says so and why.
**Replaces:** v0.1 (HTTP progressive streaming), which did not follow the chapter.
**Companion files:** `protocol.md` (exact messages between Source and Proxy), `requirements.md`, `testing.md`.

> **How to read this file.** Sections 1–3 explain the idea in plain words. Sections 4–11 explain each part and the rules between the parts. Section 12 lists every decision and every open question. Sections 13–19 cover repo layout, gap analysis, roadmap, security, extensibility, configuration, and deliverables. New to the project? Read sections 1, 2, 5, then 12.

### What changed since v0.2

- **Proxy language is Python** (decided). Justification in D6.
- **Q1 is decided: the Source sends decoded RGB frames** (not compressed packets). Reasons in D7.
- **Concurrency rewritten for Python `asyncio`** (section 7), with a mapping to every issue the chapter lists.
- **`common/` folder removed.** Source (C++) and Proxy (Python) share the protocol through a written spec plus shared test vectors (section 13).
- **Decisions and questions restructured** (section 12): decided / defaults / still open / differences from the chapter.
- **Added a Spike (S1)** for the biggest technical risk (section 15).
- **Audio is included** (D11): the protocol, the Source, the Proxy, and the browser carry video and audio.
- **The Proxy also serves the browser page** (D10).
- **The Test team writes Jest only** (D9); the integration, system, and performance tests have owners (D12).
- **Sprint planning assumes about 3 weeks** before the final review (O1).
- **Added sections 16–18:** security considerations, extensibility, and configuration with a deployment diagram (the chapter asks for all three).

---

## 1. The idea in one minute

We have a video file on a computer, and we want it to play in a web browser as a live stream.

One program doing everything would be hard to build, test, and share between teams. So the chapter splits the work into **three independent programs**, each with one responsibility:

```
Video File  →  Video Source  →  (TCP)  →  Video Proxy  →  (WebRTC)  →  Browser
```

| Program | Language | One-line job |
|---|---|---|
| **Video Source** | C++ | Reads the video file and sends its video frames and its audio to the Proxy. |
| **Video Proxy** | Python | The middle man. Receives the video, buffers it, manages sessions, and serves browsers. |
| **Browser Client** | JavaScript | The web page the user sees. Connects to the Proxy and plays the video. |

**Analogy:** a TV channel. The video file is the film reel, the Source is the person who plays it, the Proxy is the broadcasting station, and the browser is the viewer's TV.

**Why a Proxy in the middle?** A browser cannot open a raw TCP socket to another program and does not understand our message format. It does speak WebRTC and WebSocket. The Proxy is the bridge between the two worlds. It also keeps the Source simple: the Source never needs to know anything about browsers.

---

## 2. The big picture

```mermaid
flowchart LR
  VF[("Video File")]
  subgraph SRC["Video Source (C++)"]
    RD["Video File Reader<br/>IVideoSource + FFmpeg"]
    PK["Packetizer"]
    TR["Stream Transport<br/>IStreamTransport (TCP)"]
    RD --> PK --> TR
  end
  subgraph PX["Video Proxy (Python, asyncio)"]
    SM["Source Manager"]
    ST["Stream Manager<br/>+ Frame Queue"]
    CM["Client Manager"]
    SG["Signaling Server"]
    WM["WebRTC Manager"]
    SM --> ST --> WM
    CM --- SG
    CM --> WM
  end
  subgraph BR["Browser Client (HTML, CSS, JS)"]
    SC["Signaling Client"]
    RC["WebRTC Client"]
    VE["video element"]
    SC --> RC --> VE
  end
  VF --> RD
  TR -- "TCP + DVS protocol" --> SM
  SC <-->|"WebSocket (signaling)"| SG
  WM ==>|"WebRTC media (UDP, encrypted)"| RC
```

There are **three communication paths**, and each uses the tool that fits its data:

| Path | Technology | Carries | Why this technology |
|---|---|---|---|
| Source → Proxy | **TCP** with our own message format (the DVS protocol) | Video frames, audio, and control messages | Stable link; we need every byte, in order. |
| Browser ↔ Proxy (setup) | **WebSocket** (JSON messages) | Signaling: Offer, Answer, status | Small messages that must arrive complete; browsers support it natively. |
| Proxy → Browser (media) | **WebRTC** (UDP, encrypted) | The video and the audio themselves | Low delay matters more than perfect delivery. A late frame is useless. |

---

## 3. Glossary

| Term | Meaning |
|---|---|
| **Component** | One of the independent programs (Source, Proxy, Browser). |
| **Protocol** | The written agreement on the shape of messages between two components. "DVS protocol" is just our own label for ours. |
| **Packet / Message** | One unit of data with a header (what it is, how big, its number) and a payload (the data). |
| **Header / Payload** | The label on the parcel / the content of the parcel. |
| **Packetization** | Building a message (header + payload) from raw data, and parsing it back. |
| **Sequence No.** | A counter that increases by one per packet. It reveals missing or repeated packets. |
| **TCP** | Transport that guarantees complete, ordered delivery, but waits for lost data (adds delay). |
| **UDP** | Transport with no guarantees; lost data is skipped (low delay). WebRTC uses it. |
| **WebSocket** | A persistent two-way channel between browser and server, built on TCP. |
| **Signaling** | The setup conversation before WebRTC starts: "what can you do, and how do I reach you?" No video travels here. |
| **SDP** | Text that describes a side's media capabilities (codecs, encryption fingerprint). Sent as an **Offer** and answered with an **Answer**. |
| **ICE / Candidate** | The process of finding a working network path; a Candidate is one possible address (IP:port). |
| **STUN / TURN** | Helper servers for hard networks (NAT). Not needed on a local network. |
| **WebRTC** | Browser technology for real-time video and audio. Handles transport, encryption, codec agreement, and path finding. |
| **DTLS / SRTP** | The encryption WebRTC uses for its handshake and for the media packets. |
| **Codec** | The compression format of video (e.g. H.264). Encode = compress, decode = decompress. |
| **Container** | The file format that bundles video, audio, and timing (e.g. mp4). A container is not a codec. |
| **Transcoding** | Re-compressing video into a different codec or quality. |
| **FFmpeg** | An open-source library that opens containers, separates streams, and decodes video. We integrate it; we do not write codecs. |
| **Frame** | One image of the video. |
| **RGB24** | A raw (uncompressed) pixel format: 3 bytes per pixel. A 640×360 frame is 691,200 bytes. |
| **PCM** | Raw (uncompressed) audio samples. 48,000 samples per second, 2 channels, 16 bits each is 192,000 bytes per second. |
| **Buffer / Queue** | Temporary storage between a fast part and a slow part. |
| **Bounded buffer** | A buffer with a fixed capacity. |
| **Backpressure** | A slow receiver making a fast sender wait. |
| **Producer / Consumer** | The part that puts data into a queue / the part that takes data out. |
| **asyncio / Event loop** | Python's way to run many waiting jobs (network reads, timers) on one thread. A job that blocks freezes all the others. |
| **Race condition** | A bug when two threads touch the same data at the same time without protection. |
| **Pacing** | Releasing frames at the video's real speed, not as fast as they arrive. |
| **Session** | One running connection (a Source session, or one browser's session). |
| **State machine** | A fixed list of states and allowed moves between them. |
| **Graceful shutdown** | Stopping in order: stop tasks, empty buffers, close sockets, log the reason. |
| **Latency** | Delay. Startup latency = time until the first picture; end-to-end latency = delay from file to screen. |
| **Spike** | A short, time-boxed experiment to answer a technical risk before designing around it. |

---

## 4. The components

### 4.1 Video File
Passive data on disk (e.g. `input.mp4`). It is a container: compressed video, optional audio, and timing.

### 4.2 Video Source (C++, FFmpeg)
**Does:** opens the file with FFmpeg, decodes the video frames (converted to RGB24 at the agreed size) and the audio (converted to 48 kHz, 2-channel, 16-bit PCM), wraps each piece in a protocol message, and sends it to the Proxy over TCP.
**Does not:** know anything about browsers, WebRTC, or how many viewers exist.

Three internal parts, kept separate on purpose (the chapter: video code must not be tightly coupled to network code):

| Part | Interface | Concrete class |
|---|---|---|
| Video File Reader | `IVideoSource` | `FileVideoSource` (FFmpeg) — **already exists** |
| Audio File Reader | `IAudioSource` (new, same style as `IVideoSource`) | `FileAudioSource` (FFmpeg) — new |
| Packetizer | none needed | builds and parses protocol messages (new) |
| Stream Transport | `IStreamTransport` | `TcpStreamTransport` (new) |

**How it runs:** a single-threaded loop: take whichever of the next video frame or the next audio chunk has the earlier timestamp, packetize it, send it. Sending is blocking, so if the Proxy is slow, TCP makes the Source wait automatically. The Source needs no queue and no threads. After `STREAM_START` it waits for the Proxy's start message before the loop begins. A file with no audio stream simply sends video only.

**Sizes:** the Source scales frames to **640×360** by default (configurable), so one frame is about 0.69 MB (see D7 for why frames and not compressed packets). Raw audio is small: 192 KB per second.

Source requirements (chapter): accept a filename; open and process the video; connect to the Proxy; send data; detect communication failures; log usefully.

### 4.3 The Source → Proxy link (TCP + DVS protocol)
TCP delivers a **stream of bytes with no message boundaries**, so we define our own message format: a 16-byte header followed by a payload. Full details are in `protocol.md`; the summary is in section 6.

### 4.4 Video Proxy (Python)
The most complex component. It receives video from the Source, buffers it, manages sessions, runs signaling, and sends video to browsers. Internal parts (names from the chapter), with the Python tool we expect each to use:

| Part | Responsibility | Expected tool |
|---|---|---|
| **Source Manager** | Accepts TCP connections from Sources; reads and validates messages; owns the Source session. | `asyncio` TCP server |
| **Stream Manager** | Owns the frame queues (buffers: one for video, one for audio); decides when the Source may start; connects a Source to the browsers watching it. | `asyncio.Queue` |
| **Client Manager** | Tracks browser sessions: connect, disconnect, status. | plain Python classes |
| **Signaling Server** | WebSocket server that exchanges Offer and Answer. | `aiohttp` (WebSocket) |
| **WebRTC Manager** | Creates the WebRTC connection per browser and sends the video and audio frames through it (one video track and one audio track). | `aiortc` (behind an Adapter, section 11) |

The tools are the expectation, not a commitment; Spike S1 confirms them.

**Signaling vs. media (the two paths).** Signaling and media are different channels. Signaling *creates* the WebRTC connection, so it cannot run on it. Signaling uses WebSocket (small, must be complete). Media uses WebRTC (large, must be fast).

### 4.5 Browser Client (HTML, CSS, JavaScript)
| Part | Job |
|---|---|
| Signaling Client | Opens the WebSocket and exchanges signaling messages. |
| WebRTC Client | Uses the browser's `RTCPeerConnection` API to receive the stream. |
| Video element | Shows the video and plays the audio. Browsers block sound until the user clicks, so the page has a Play button that starts the session. |
| Status display | Shows the connection state (required by the chapter). |

---

## 5. End-to-end flow

This follows the chapter's system test, with one project decision added: **video starts only after a browser is ready** (the Source waits).

```mermaid
sequenceDiagram
  participant F as Video File
  participant S as Video Source
  participant P as Video Proxy
  participant B as Browser

  Note over P: 1. Start. Listen for Sources (TCP) and browsers (WebSocket)
  S->>F: 2. Open file with FFmpeg
  S->>P: 3. TCP connect, then HELLO
  S->>P: STREAM_START (video info)
  Note over S,P: Source waits. No video yet.
  B->>P: 4. WebSocket connect (signaling)
  B->>P: 5. Offer (SDP)
  P-->>B: Answer (SDP)
  Note over B,P: 6. WebRTC connection established
  P->>S: 7. START_SENDING (new message)
  loop until end of file
    S->>P: VIDEO_DATA and AUDIO_DATA (sequence n)
    P-->>B: video and audio over WebRTC
  end
  Note over B: 8. Video plays in the video element
  S->>P: 9. STREAM_END
  S->>P: GOODBYE
  P-->>B: stream-ended (signaling)
```

Numbered steps:

1. **Start the Proxy.** It opens a TCP port for Sources and a WebSocket port for browsers, then waits.
2. **Start the Source** with a filename. It opens the file (if the file is invalid, it exits *before* connecting).
3. **Source connects** to the Proxy over TCP and sends `HELLO`, then `STREAM_START` with video information. The Source then **waits**.
4. **User opens the browser page.** It connects to the Proxy over WebSocket.
5. **Signaling.** The Offer and the Answer are exchanged.
6. **WebRTC connects.** Path chosen, encryption handshake done.
7. **Proxy tells the Source to start** (`START_SENDING`). The Source sends `VIDEO_DATA` and `AUDIO_DATA`; the Proxy buffers them and sends them to the browser.
8. **Browser plays** the video.
9. **End.** `STREAM_END`, then `GOODBYE`; sessions are closed cleanly, and the browser is told the stream ended.

---

## 6. Source → Proxy protocol (overview)

Full specification: `protocol.md`. This is the summary.

### Packet layout (from the chapter)

```
+----------------+----------------+----------------+------------------+
| Message Type   | Payload Size   | Sequence No.   | Payload          |
| 4 bytes        | 4 bytes        | 8 bytes        | variable         |
+----------------+----------------+----------------+------------------+
|<---------------- Header: 16 bytes ------------->|
```

### Messages

| Message | Direction | Meaning | Payload (proposal, final in `protocol.md`) |
|---|---|---|---|
| `HELLO` | Source → Proxy | Introduces the Source. | protocol version |
| `STREAM_START` | Source → Proxy | Describes the media. | video: width, height, pixel format (RGB24), frame rate; audio: present or not, sample rate, channels, sample format |
| `START_SENDING` | Proxy → Source | A browser is ready; begin sending video. | empty |
| `VIDEO_DATA` | Source → Proxy | One video frame. | timestamp (8 bytes) + raw frame bytes |
| `AUDIO_DATA` | Source → Proxy | One chunk of audio. | timestamp (8 bytes) + raw PCM samples |
| `STREAM_END` | Source → Proxy | The video is finished. | empty |
| `ERROR` | Both | Something failed. | error code + text |
| `GOODBYE` | Both | Closing the connection. | empty |

The first six names come from the chapter; `START_SENDING` and `AUDIO_DATA` are our additions (the chapter's list is introduced with "such as"). One Sequence No. counter covers all messages of a connection, whatever their type.

`STREAM_START` carries a **pixel format** field. Today the only value is RGB24. If measurement later shows we need compressed video (D7), a new value can be added without changing the header or any message layout.

### Reading messages correctly
Because TCP has no message boundaries, a receiver reads in two steps, repeating each read until the exact number of bytes arrives: **(1)** read exactly 16 bytes (header); **(2)** read exactly `Payload Size` bytes. A receiver also validates every header: known type, size under a maximum, expected sequence number, and a message type that is allowed in the current session state.

### Why a Sequence No. even though TCP keeps order
TCP orders bytes on the network only. The number lets us notice drops *inside our own program* (for example when a full buffer discards frames), makes logs precise ("packet 4021 missing"), and keeps the protocol correct if the transport is ever replaced.

---

## 7. Inside the Proxy: concurrency and buffering

### Why not one blocking loop
The Proxy does several jobs at once: receive from the Source, send to browsers, handle signaling, watch connections. If they ran one after another in one blocking loop, any slow job would freeze all the others.

### How we do it in Python: `asyncio`
The Proxy runs on **one thread with an event loop**. Each job is an `async` task; a task that is waiting (for the network, for the queue, for a timer) lets the others run. The pipeline is the chapter's producer–consumer:

```
 [Source Receiver]  →  [ Bounded frame queue ]  →  [ Stream Processor ]  →  [ WebRTC Manager ]
    (producer task)        asyncio.Queue                (consumer task)
```

There are two such pipelines: one for video and one for audio (about 1 second of audio is only 192 KB).

**Golden rule:** nothing inside the Proxy may block the thread (no `time.sleep`, no blocking socket calls, no heavy computation without `await` or an executor). One blocking call freezes everything, including signaling.

### The chapter's issues, one by one

| Issue (chapter) | Our answer |
|---|---|
| **Queue capacity** | `asyncio.Queue(maxsize=N)`; default **N = 30 frames** (about 1 second, about 21 MB at 640×360). Configurable; tuned by measurement. |
| **Blocking behavior** | When the queue is full, the producer's `await queue.put()` waits. Reading from the TCP socket pauses, so TCP slows the Source down (backpressure). Safe because the Source reads from a **file**: waiting loses nothing. (A live camera would force us to drop frames instead.) |
| **Synchronization** | All tasks share one thread, so the queue needs no mutex. If a thread is ever added, it must hand data to the loop with `call_soon_threadsafe`. |
| **Producer/consumer speed differences** | The bounded queue absorbs short differences; the blocking `put` handles long ones. |
| **Memory consumption** | Capacity × frame size. With raw frames this matters: 30 frames at 640×360 is about 21 MB; **10,000 frames would be about 6.9 GB**. Keep the queue small. |
| **Graceful shutdown** | Set a stop flag, cancel the tasks (`task.cancel()`), drain the queue, close the sockets, log the reason. |

### Queue size trade-off
Too small: the queue empties and fills constantly, the video stutters. Too large: memory grows and frames wait many seconds before display (high latency). Starting guess: about 1 second of video. **A starting value to be tuned by measurement.**

### Pacing
The Source can read a file much faster than real time, so frames arrive faster than the video should play. The consumer must therefore **release frames at the video's frame rate** (using the timestamps), not as fast as they arrive; otherwise the video plays too fast. `aiortc`'s video track base class has a helper for fixed-rate timing; the Python team confirms the exact approach in Spike S1. Audio follows the same rule with its own queue, and video and audio must be paced from the same clock so that picture and sound stay in sync (also checked in S1).

### Late data on the browser side
WebRTC does not resend lost media. If a packet is lost on the Proxy → browser path, it is skipped. The Proxy never waits in order to "retry"; it waits only when its queue is full.

---

## 8. Session states

There are two kinds of sessions, and each has its own state machine: the **Source session** (TCP) and one **Client session** per browser.

```mermaid
stateDiagram-v2
  [*] --> Disconnected
  Disconnected --> Connecting: TCP accepted
  Connecting --> Connected: valid HELLO
  Connected --> Streaming: START_SENDING sent
  Streaming --> Stopping: STREAM_END or GOODBYE
  Connecting --> Stopping: error or timeout
  Connected --> Stopping: error, timeout or GOODBYE
  Streaming --> Stopping: error or connection lost
  Stopping --> Disconnected: cleanup done
```

| State | Meaning (Source session) | Messages allowed from the Source |
|---|---|---|
| `Disconnected` | No connection | none |
| `Connecting` | TCP up, waiting for `HELLO` | `HELLO` |
| `Connected` | Handshake done; waiting for a browser | `STREAM_START`, `ERROR`, `GOODBYE` |
| `Streaming` | Video flowing | `VIDEO_DATA`, `STREAM_END`, `ERROR`, `GOODBYE` |
| `Stopping` | Cleaning up | none (ignored) |

For a **Client session**, the same names apply with different meanings: `Connecting` = WebSocket and signaling running; `Connected` = WebRTC established; `Streaming` = video being sent to that browser.

The **Stream Manager** links the two: when a Source session is `Connected` and a browser session is `Connected`, it sends `START_SENDING`.

Implementation: a plain `enum` plus an "is this message allowed now?" check is enough for five states; the **State pattern** (one class per state) is an option if behavior per state grows. We record the choice and the reason in the design notes.

---

## 9. Error handling

Rule: **bad input from the network must never crash the program.** Errors are designed in, not added later. For each failure we decide: who detects it, how, what happens, and what is logged.

| Failure | Detected by / how | Reaction |
|---|---|---|
| Connection failure | Source: `connect()` fails | Log `ERROR`, exit. (Auto-retry is an advanced extension.) |
| Connection timeout / silent dead link | Both: read timeout (only in `Streaming`, see P11) | Session → `Stopping`. |
| Partial message | Proxy: read cut off mid-message | Treated as a disconnection. |
| Invalid packet | Proxy: header validation fails | Send `ERROR`, close session. |
| Invalid video file | Source: FFmpeg cannot open it | Exit *before* connecting; clear message and exit code. |
| Unsupported format | Source: FFmpeg cannot decode it | Exit with a clear message (see P12). |
| Browser disconnects | Proxy: WebSocket/WebRTC closes | Client session → `Stopping`; the stream stops (P13). |
| Proxy fails or vanishes | Source: `send()` fails | Log, close cleanly. |
| Source disconnects | Proxy: read returns end-of-stream or error | Notify browsers ("stream ended" over signaling), clean up. |

Technical notes:
- A TCP read returning 0 bytes means the other side closed normally; an exception or error means a failure.
- In the C++ Source on Linux, sending to a closed socket raises `SIGPIPE`, which kills the program unless disabled (use the `MSG_NOSIGNAL` flag).
- Cleanup order: stop tasks/threads, empty buffers, close sockets, log the reason. In C++ use RAII; in Python use `try/finally` or `async with`.
- The browser page must show the connection status (required by the chapter).

---

## 10. Logging

Severity levels: **INFO** (normal events), **WARNING** (worrying but running: sequence gap, queue almost full), **ERROR** (failure). Every ERROR line says *what* happened and *with which session*. Example from the chapter:

```
[INFO]    Opening video: sample.mp4
[INFO]    Connecting to proxy 192.168.1.10:5000
[INFO]    Stream started
[WARNING] Network buffer is approaching capacity
[ERROR]   Connection to proxy lost
```

Do not log file system paths of the user's machine or other sensitive details.

---

## 11. Design patterns (use only where they solve a real problem)

The chapter: patterns must be justified *before* implementation, not named afterwards.

| Pattern | Where | Problem it solves |
|---|---|---|
| **Abstraction (interfaces)** | `IVideoSource`, `IStreamTransport` | Video code does not depend on network code; parts can be replaced and tested with fakes. |
| **Factory** | Creating a video source or transport | Different implementations without changing callers. |
| **Adapter** | Wrapping `aiortc` in our WebRTC Manager | Our code depends on our own interface, not on a third-party API. |
| **State** | Session states (optional) | Behavior that changes per state. |
| **Observer** | Session state changes | Logger and Stream Manager are notified without tight coupling. |
| **Strategy** | Only if we add selectable streaming modes | Not needed for the basic version. |

---

## 12. Decisions and open questions

### 12.1 Decided

| # | Decision | Reason |
|---|---|---|
| D1 | Follow the chapter: Video File → Source → TCP → Proxy → WebRTC → Browser. | It is the course specification. |
| D2 | Video starts only after a browser is ready (the Source waits). | Matches the chapter's system test; avoids buffering video nobody receives. |
| D3 | The Proxy tells the Source to start with a **new, explicit message** (not by silently not reading, and not by reusing `STREAM_START`). | Clear, loggable, testable. |
| D4 | The frame queue is bounded and the producer waits when it is full. | The Source reads from a file, so waiting is safe. |
| D5 | Repo folder layout as in section 13. | Agreed by the team. |
| D6 | **The Video Proxy is written in Python.** Source in C++, Browser in JavaScript. | The course requires several programming languages in one project. The chapter allows alternatives to its suggested stack "when there is a clear technical justification"; ours: (1) the instructor's multi-language requirement, (2) a mature server-side WebRTC library exists for Python (`aiortc`), (3) `asyncio` fits a proxy that mostly waits on the network. Cost: Python is slower than C++, so we measure performance and report it (chapter phases 10–11). |
| D7 | **The Source sends decoded RGB24 frames**, scaled to 640×360 by default. Compressed packets are a possible later optimization, not the starting point. | (1) The chapter's own interface is `readFrame(VideoFrame&)` and its Proxy pipeline carries "Video Frames", so this *is* the chapter's design. (2) `FileVideoSource` already produces these frames: **no change** to `IVideoSource`. (3) `aiortc`'s standard path takes decoded frames and compresses them itself, so the Proxy has no codec-matching problem. (4) Compressed packets would need an `IVideoSource` change, bitstream-format handling (H.264 inside mp4), and codec agreement with the browser; passthrough exists in `aiortc` but is untested for our files. **Cost we accept:** bigger data on the TCP link (about 20 MB/s at 640×360, 30 fps, fine on one machine or a wired LAN) and Python spends CPU compressing video. We measure it; if it is the bottleneck, we add compressed packets as the optimization step, using the pixel-format field (section 6). |
| D8 | Teams: C++ (Source), Python (Proxy), JS (Browser), Test (Jest), Architecture. | Stated by the team lead. |
| D9 | **The Test team writes Jest tests only** (the browser). The C++ and Python teams write the tests of their own components (GoogleTest, pytest). | Decided by the team lead. Consequence: integration, system, and performance tests needed owners (see D12). |
| D10 | **The Proxy also serves the browser page** (same address and port as the signaling WebSocket). | Decided by the team lead. One address and no CORS problems. The Browser Client stays a separate component in `browser/`. |
| D11 | **Audio is included.** The Source decodes the audio and sends it as raw PCM in a new `AUDIO_DATA` message; the Proxy sends it to the browser as an audio track of the same WebRTC connection. | Decided by the team lead. This goes beyond the chapter (it speaks about video; see 12.4). Raw audio is tiny (192 KB per second), so decoding at the Source is fine. **Consequences:** a new `IAudioSource` and `FileAudioSource`; `swresample` must be added to the Source's CMake; the browser needs a click before sound can play (browser rule); picture and sound must be kept in sync (checked in S1). |
| D12 | **Test ownership.** Unit tests: each team for its own component. Integration: Python team (pytest). System: Test team, in Jest driving a headless browser. Performance: Python team (a script with fake `aiortc` clients and `psutil`). Architecture writes the test plan (`testing.md`) and the shared protocol vectors. | Follows D9. A small trial must confirm that a headless browser can play WebRTC video in the team's environment. |

### 12.2 Defaults (we use these unless someone objects)

| # | Default | Reason |
|---|---|---|
| P1 | Byte order is **big-endian** (network order) for all header fields. | Standard for networking; both sides must agree. |
| P2 | Message type numbers: `HELLO=1, STREAM_START=2, VIDEO_DATA=3, STREAM_END=4, ERROR=5, GOODBYE=6, START_SENDING=7, AUDIO_DATA=8`. | The chapter names the messages but gives no numbers. |
| P3 | Signaling over WebSocket with JSON messages. | The chapter suggests WebSocket or HTTP; WebSocket supports server-initiated messages. |
| P4 | The browser creates the Offer; the Proxy answers. No separate ICE messages if `aiortc` gathers candidates before answering (confirmed in S1). | Simple with browser APIs. |
| P5 | All errors move the session to `Stopping`. | Simple, predictable cleanup. |
| P6 | One state machine per session type. | The two sessions have different meanings. |
| P7 | Queue capacity is a configuration value, default 30 frames, tuned by measurement. | The chapter says performance is measured, not guessed. |
| P8 | The **timestamp** is the first 8 bytes of the `VIDEO_DATA` and `AUDIO_DATA` payloads (unsigned, microseconds from the start of the video); the header stays exactly as the chapter shows. | Keeps the chapter's header. `VideoFrame` already has a `timestamps` field. |
| P9 | The start message is named `START_SENDING`, with an empty payload. | Clear meaning. |
| P10 | Maximum payload size is **10 MB** (a raw 1080p frame is about 6.2 MB, so it still fits). | Stops a fake huge size from exhausting memory. |
| P11 | **No heartbeat message.** Use TCP keepalive, and apply a read timeout only in the `Streaming` state. | In `Connected` the Source is silent on purpose while waiting for a browser, so a timeout there would cut a healthy connection. |
| P12 | Video the Source cannot open or decode: exit with a clear message before connecting. | The Source decodes, so the Proxy never sees an unsupported codec. Transcoding is an extension. |
| P13 | Browser closes mid-stream: stop everything (`GOODBYE` to the Source). | Simplest. Waiting for a new browser would need an extra message. |
| P14 | Default media: video 640×360, 30 fps, RGB24; audio 48,000 Hz, 2 channels, 16-bit PCM. A file with no audio stream streams video only. | Keeps data small; 48 kHz is the rate WebRTC audio uses. |

### 12.3 Still open (need an answer)

| # | Question | Default if no answer | Blocks |
|---|---|---|---|
| O1 | **Time left.** Estimate: about **3 weeks** before the final project review. The old `plan.md` is not needed (we re-plan from scratch; the repo shows what exists). | Plan for 3 weeks with about 4 days of buffer. Tell us if the date is closer. | Sprint plan |

### 12.4 Where we add to or differ from the chapter (and why)

| Item | Chapter | Ours | Why |
|---|---|---|---|
| Proxy language | C++ (suggested stack) | Python | D6. The chapter allows justified alternatives. |
| Concurrency | "Thread-safe frame queue", producer–consumer is "one possible solution" | `asyncio.Queue` on one event loop | Fits Python and `aiortc`; section 7 answers every issue the chapter lists. |
| Message list | `HELLO`, `STREAM_START`, `VIDEO_DATA`, `STREAM_END`, `ERROR`, `GOODBYE` ("such as") | Same, plus `START_SENDING` | D2, D3. |
| States | One generic state list | One state machine per session type | The two sessions mean different things (P6). |
| Test tools | GoogleTest | GoogleTest (C++), pytest (Python), Jest (JS) | One tool per language. |
| Protocol sharing | not specified | Written spec plus shared test vectors | The two sides use different languages, so they cannot share code. |
| Media | Video streaming (the Source and the browser requirements speak about video only) | Video and audio | Team decision (D11). Adds `AUDIO_DATA` and `IAudioSource`. |

---

## 13. Repository structure

### 13.1 Target layout

The chapter does not define a folder layout; it defines components and deliverables. This layout follows the chapter's components and the structure the team already uses.

```
distributed-video-streaming/
├── README.md
├── CMakeLists.txt              # builds source/
├── .gitignore
├── source/                     # Video Source (C++)          — owner: C++ team
│   ├── include/                #   video_source.h, file_video_source.h, stream_transport.h, packetizer.h
│   ├── src/
│   └── tests/                  #   GoogleTest
├── proxy/                      # Video Proxy (Python)        — owner: Python team
│   ├── src/dvs_proxy/          #   source_manager, stream_manager, client_manager,
│   │                           #   signaling_server, webrtc_manager, session, protocol
│   ├── tests/                  #   pytest
│   └── requirements.txt
├── browser/                    # Browser Client (JS)         — owner: JS team
│   ├── index.html
│   ├── css/
│   └── js/                     #   signaling.js, webrtc.js, app.js, config.js
├── tests/
│   ├── unit/                   # Jest tests for browser/
│   ├── protocol/               # vectors.json: shared protocol test vectors (used by C++ and Python)
│   ├── integration/            # Source↔Proxy, Proxy↔signaling, signaling↔browser, Proxy↔WebRTC
│   ├── system/                 # the 10-step end-to-end test
│   └── performance/            # clients vs CPU / memory / latency
├── docs/
│   ├── requirements.md
│   ├── architecture.md         # this file
│   ├── protocol.md
│   ├── testing.md
│   ├── performance.md
│   ├── security.md
│   ├── deployment.md
│   └── uml/                    # use-case, component, class, sequence, state, deployment
└── scripts/                    # helper tools: fake_source.py, fake_proxy.py, load client
```

**Protocol sharing.** The Source (C++) and the Proxy (Python) cannot share code, and they must agree on every byte. So the agreement lives in two places: the written spec (`protocol.md`) and **`tests/protocol/vectors.json`**, a list of messages written as exact bytes together with their decoded meaning. Both teams write their own encoder/decoder and must pass the same vectors.

### 13.2 Technology (chapter's Table 3 vs ours)

| Component | Chapter's suggestion | Ours |
|---|---|---|
| Video Source | C++ | C++ |
| Video processing | FFmpeg | FFmpeg |
| Source ↔ Proxy | TCP sockets | TCP sockets |
| Video Proxy | C++ | **Python** (D6) |
| Server-side WebRTC | a WebRTC-compatible library | `aiortc` (to confirm in S1) |
| Signaling | WebSocket or HTTP/WebSocket | WebSocket (`aiohttp`) |
| Browser | HTML, CSS, JavaScript | same |
| Build | CMake | CMake (C++), `requirements.txt` (Python) |
| Tests | GoogleTest | GoogleTest, pytest, Jest |
| Version control | Git | Git |

### 13.3 Teams and ownership

| Team | Owns |
|---|---|
| **C++** | `source/`: file reading (exists), scaling, Packetizer, TCP transport, `main`. |
| **Python** | `proxy/`: Source Manager, Stream Manager, Client Manager, signaling, WebRTC, frame queue, sessions; plus `scripts/fake_source.py`. Also `tests/integration` and `tests/performance` (D12). |
| **JS** | `browser/`: signaling client, WebRTC client, status UI. |
| **Test** | Jest tests for `browser/` (`tests/unit`) (D9). Also the system test in `tests/system`, written in Jest driving a headless browser (D12). |
| **Architecture** | `docs/`, `protocol.md`, `tests/protocol/vectors.json`, UML, the test plan (`testing.md`), freezing the protocol, reviewing interfaces. |

### 13.4 Working in parallel

Teams do not have to wait for each other if the protocol is frozen first and each team has a stand-in for its neighbor:

| Team needs to test | Stand-in |
|---|---|
| Proxy without a real Source | `scripts/fake_source.py`: speaks the protocol and sends a test pattern or frames from a file. |
| Source without a real Proxy | `scripts/fake_proxy.py`: accepts TCP, validates messages, replies `START_SENDING`, logs everything. |
| Browser without WebRTC from the Proxy | A signaling stub with canned messages. |

### 13.5 Test tools per part

| Part | Tool | Note |
|---|---|---|
| Source (C++) | GoogleTest | exists (147 tests) |
| Proxy (Python) | pytest | including the shared protocol vectors |
| Browser (JS) | Jest | the test environment (jsdom) has no WebRTC, so `RTCPeerConnection` and `WebSocket` are replaced by mocks |
| Integration | pytest, starting the real programs | `tests/integration` (Python team, D12) |
| System | Jest plus a headless browser, starting the real programs | `tests/system` (Test team, D12) |
| Performance | a Python script with `aiortc` clients and `psutil` | `tests/performance` (Python team, D12) |

---

## 14. Current repository vs. target (gap analysis)

Snapshot of `main` (read-only review). **Nothing was changed in the repo.**

| Area | Today | For the new architecture |
|---|---|---|
| `source/` | `IVideoSource`, `FileVideoSource` (FFmpeg to RGB frames), `VideoFrame` (has `frameNumber` and `timestamps`); GoogleTest suite (147 tests) in `tests/` | **Reuse as is.** Add: scaling to a target size (check whether it exists), Packetizer, `IStreamTransport` and `TcpStreamTransport`, and a real `main` taking a filename and the Proxy address. The chapter lists file processing and decoding as separate responsibilities; today both are inside `FileVideoSource` (optional internal split). |
| Audio (new) | Not present: `IVideoSource` is video only, and `CMakeLists.txt` links `avformat`, `avcodec`, `avutil`, `swscale` | Add `IAudioSource` + `FileAudioSource` (decode and convert to 48 kHz, 2-channel, 16-bit PCM). Add `swresample` to CMake (Windows branch, pkg-config branch, and `tests/CMakeLists.txt`). |
| `proxy/` | Does not exist | **Create** in Python (sections 4 and 7–9). |
| `browser/` | `index.html`, `watch.html`, `app.js`, `player.js`, CSS, UI screenshots; Jest tests | **Rework.** Today it plays a video from a catalog over HTTP. Needs a signaling client, a WebRTC client, and a status display. UI layout and Jest setup can be reused. |
| `scripts/` | Does not exist | **Create** (fake source, fake proxy, load client). |
| `tests/protocol/` | Does not exist | **Create** (shared vectors). |
| `docs/architecture.md`, `protocol.md`, `requirements.md` | Describe an **HTTP progressive-streaming design** with WebRTC explicitly out of scope | **Replace** (this file and the new `protocol.md`; rewrite `requirements.md`). |
| `docs/security.md`, `testing.md` | Written for the HTTP design | **Adapt** to the new components. |
| `docs/uml/` | Two small diagrams for the HTTP design | **Replace** with the six diagrams the chapter requires. |
| Root `CMakeLists.txt` | Builds only `source/` as `MyProject` | Keep for the Source; no Proxy build step (Python). |
| Repo hygiene | `node_modules/` is committed to git (thousands of files) even though `.gitignore` lists it; an `.mp4` is committed under `browser/assets/` although `*.mp4` is ignored | Remove them from tracking (`git rm -r --cached node_modules`); keep test media small and license-safe. |

---

## 15. Roadmap (proposal)

The chapter recommends 12 incremental phases and says to **get a simple working system first, and introduce WebRTC only after the underlying communication is validated**. This is the last sprint before the final review, so the plan is one rule: **a thin end-to-end slice first, then improve it.**

### Spike S1 (first, in parallel with the protocol work)
**Owner:** Python team. **Time-box:** 1–2 days. **Question:** can a Python Proxy using `aiortc` show frames in a real browser, and at what cost?
Done when we know, with numbers: (1) the browser plays a test-pattern or file-based track sent from Python; (2) an Offer/Answer exchange works without separate ICE messages (P4); (3) how to pace frames (section 7); (4) CPU use for one browser at 640×360, 30 fps; (5) video and audio play together in sync, with sound after the user clicks Play. If S1 fails, we write down why and fall back to the next WebRTC option before any other Proxy work depends on it.

### Milestones

| Milestone | Chapter phases | Result | Depends on |
|---|---|---|---|
| M0 Foundations | 1 | This file, `protocol.md`, `requirements.md`, UML, repo cleanup, stand-ins agreed, shared vectors | answer to O1 (time left) |
| M1 Source → Proxy over TCP | 2, 3 | Source sends a real file; Proxy receives, validates, logs it | M0 |
| M2 Proxy core | 4, 8 | Sessions, state machine, bounded queue, graceful shutdown | M1 |
| M3 Signaling + WebRTC | 5 | Browser connects, Offer/Answer complete, frames arrive | M0, S1 (parallel to M1–M2 using stand-ins) |
| M4 End-to-end | 6, 7 | The 10-step system test passes for one Source and one browser: **video first, then audio on top** (the protocol carries both from day one, so audio is an increment, not a redesign) | M2, M3 |
| M5 Quality | 9, 10, 11 | Error cases tested, performance table filled (1, 2, 5, 10, 20 clients), bottlenecks explained; compressed-packet optimization only if measured as needed | M4 |
| M6 Delivery | 12 | Final docs, UML complete, presentation, demo | all |

Advanced extensions from the chapter (multiple sources, authentication, adaptive bitrate, transcoding, Docker, load balancing) are **out of scope** unless time remains after M5. The performance table needs several clients, so M5 includes sending to more than one browser.

Mapping milestones to the remaining sprint and breaking them into tasks per team is done in the sprint plan (separate file), using the 3-week assumption (O1).

---

## 16. Security considerations

The chapter: security is not the main goal, but we must **identify the risks and propose mitigations**. `docs/security.md` is rewritten from this table (the old one was written for the HTTP design).

| Risk (chapter's list) | In our system | Mitigation | Status |
|---|---|---|---|
| Malformed network packets | The Source → Proxy parser reads bytes from the network | Strict header validation: known type, size under 10 MB (P10), expected sequence number, message allowed in the current state; read exactly the announced size; bad input closes the session, never crashes the Proxy | In scope |
| Excessive connection attempts | Anyone who can reach the ports can open connections | Accept one Source session at a time (a second Source gets `ERROR` and is closed); cap the number of browser sessions (for example 20); time out connections that never finish the handshake | In scope (basic), limits are proposals |
| Unsafe file handling | The Source opens a file path | Only the operator's own command line chooses the file; no path is ever sent over the network; invalid files are rejected before connecting; logs never contain file system paths | In scope |
| Unauthorized access / unauthenticated clients | Anyone who reaches the address could watch or feed the stream | Authentication is an advanced extension, so out of scope. Default mitigation: the Proxy listens on `127.0.0.1` only; using another machine is an explicit setting | Deferred, with default mitigation |
| Unencrypted communication | WebRTC media is always encrypted (DTLS/SRTP). The signaling WebSocket (`ws://`) and the Source → Proxy TCP link are not | Accepted for a local demo and documented. For real deployment: `wss://` for signaling, and TLS around the TCP link as an extension | Accepted risk, documented |

---

## 17. Extensibility

The chapter: the first version may serve one Source and a few clients, but the architecture should make extension possible. What already makes it possible, and what each extension would change:

| Extension | What already helps | What would change |
|---|---|---|
| More browsers at once | One Client session per browser (section 8), one WebRTC connection each | The Stream Manager hands the same frames to every Client session. Cost grows with clients (compression per browser): this is what the performance table measures. **Design point:** with several browsers, a slow browser must not stall the others, so each Client session needs its own bounded queue, and the rule "producer waits when full" becomes "drop frames for the slow client". |
| More Sources / channels | The Source Manager already owns sessions | A stream ID in `HELLO`/`STREAM_START`, and a signaling message that lets the browser choose a stream |
| A live camera instead of a file | `IVideoSource` is an interface | A new `CameraVideoSource`; the queue rule changes from "wait" to "drop" (section 7) |
| A different transport (for example UDP) | `IStreamTransport` is an interface, and the Sequence No. exists | A new transport class; the protocol stays valid |
| Compressed video | The pixel-format field in `STREAM_START` (D7) | A new format value and a passthrough path in the Proxy |
| Several Proxies, load balancing | none | Out of scope |

---

## 18. Configuration and default addresses

Names and values below are proposals; the final ones go in the README.

| Program | Setting | Default |
|---|---|---|
| Proxy | Host to listen on (`--host`) | `127.0.0.1` |
| Proxy | TCP port for Sources (`--source-port`) | `5000` (the chapter's log example uses port 5000) |
| Proxy | Port for the page and the signaling WebSocket (`--web-port`) | `8080` |
| Proxy | Frame queue size (`--queue-size`) | `30` |
| Source | Video file | required, first argument |
| Source | Proxy address (`--proxy-host`, `--proxy-port`) | `127.0.0.1`, `5000` |
| Source | Frame size (`--width`, `--height`) | `640`, `360` |
| Both | Log level (`--log-level`) | `info` |
| Browser | Signaling address | the same address the page was loaded from (`ws://<that host>/ws`) |

Exit codes for both programs: `0` clean shutdown, `1` runtime error, `2` configuration or input error (for example an invalid video file).

### Default deployment

All three programs run on one machine. For a demo on a network, the Proxy listens on the machine's address and the Source is given that address.

```mermaid
flowchart LR
  subgraph M["One machine (default: localhost)"]
    S["Video Source<br/>input.mp4"]
    P["Video Proxy (Python)<br/>TCP :5000<br/>HTTP + WebSocket :8080"]
    B["Browser<br/>http://localhost:8080"]
    S -- "TCP :5000" --> P
    B -- "HTTP + WebSocket :8080" --> P
    P ==>|"WebRTC (UDP)"| B
  end
```

---

## 19. Deliverables checklist (from the chapter)

- [ ] Requirements specification
- [ ] System architecture document (this file)
- [ ] UML: use-case, component, class, sequence, state, deployment
- [ ] Communication protocol specification (`protocol.md`)
- [ ] Source code
- [ ] Build configuration (CMake)
- [ ] Unit tests
- [ ] Integration tests
- [ ] Performance evaluation (measured, with bottleneck analysis)
- [ ] User and developer documentation
- [ ] Final presentation
- [ ] Working system demonstration
