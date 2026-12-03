# DVS Protocol Specification

**Project:** Distributed Video Streaming (DVS)
**Document:** `docs/protocol.md`
**Version:** 0.2 (draft for team review; freeze as 1.0 in sprint 1) · Protocol version on the wire: **1**
**Owner:** Architecture team
**Read first:** `docs/architecture.md` (sections 4, 5, 6, 7, 8, 9, 12)

> This file is the single source of truth for every byte that travels between the **Video Source (C++)** and the **Video Proxy (Python)**, and for the small JSON messages between the **Proxy** and the **Browser** (signaling). If code and this file disagree, this file wins, or this file is fixed first.

---

## Contents

1. Scope: which links are covered
2. Conventions
3. Part A: the DVS protocol (Source ⇄ Proxy over TCP)
   - 3.1 Transport
   - 3.2 Frame format (header + payload)
   - 3.3 Message catalogue
   - 3.4 Message details
   - 3.5 Conversation flow
   - 3.6 Allowed messages per state
   - 3.7 Sequence numbers
   - 3.8 Validation rules
   - 3.9 Errors
   - 3.10 Timeouts, keepalive, shutdown
   - 3.11 Reading from TCP (`readExact`)
   - 3.12 Sizes and limits
4. Part B: Signaling (Browser ⇄ Proxy over WebSocket)
5. Byte-level examples
6. Shared test vectors (`tests/protocol/vectors.json`)
7. Versioning and extensibility
8. Decisions and defaults used in this file
9. Implementation checklist per team

---

## 1. Scope: which links are covered

```
Video Source (C++) ──TCP: DVS protocol──► Video Proxy (Python) ──WebRTC──► Browser
                                                 ▲                          │
                                                 └──── WebSocket (JSON) ────┘
                                                        signaling
```

| Link | Carries | Defined here? |
|---|---|---|
| Source ⇄ Proxy | Video frames, audio chunks, control messages over **TCP** | **Yes, Part A** |
| Browser ⇄ Proxy (signaling) | `offer`, `answer`, `stream-ended` as JSON over **WebSocket** | **Yes, Part B** |
| Proxy → Browser (media) | Video + audio over **WebRTC** (UDP, DTLS/SRTP) | No. WebRTC defines its own wire format. We only use it through `aiortc` and the browser API |

---

## 2. Conventions

- **MUST / SHOULD / MAY** have their usual meaning (MUST = required for correctness).
- **Byte order:** all integer fields in headers and control payloads are **big-endian** (network byte order).
- **Exception:** the *contents* of a pixel frame (RGB24) and of audio samples (PCM S16LE) are raw bytes exactly as FFmpeg produces them. They are **not** reordered. Audio samples are **little-endian** 16-bit.
- **Types:** `u8`, `u16`, `u32`, `u64` are unsigned integers of 8/16/32/64 bits.
- **Timestamps:** microseconds (µs) since the start of the stream, as `u64`. The first frame has timestamp `0`.
- **Text:** UTF-8.
- **Message vs packet:** a *message* is one DVS unit (header + payload). TCP is a byte stream and may split or join messages arbitrarily; "packet" in this file never means a TCP/IP packet.

---

# Part A: DVS protocol (Source ⇄ Proxy)

## 3.1 Transport

- **TCP**, one connection per Source. The **Proxy listens**, the **Source connects**.
- Default Proxy listening address: `127.0.0.1:5000` (configurable, architecture §18).
- One Source at a time in the first version (a second connection gets `ERROR SOURCE_BUSY` and is closed).
- The connection is full duplex. Both sides send and receive on it, each with its own sequence counter (§3.7).

## 3.2 Frame format

Every message is a **16-byte header** followed by **Payload Size** bytes of payload.

```
 0                   4                   8                                   16
 ┌───────────────────┬───────────────────┬───────────────────────────────────┐
 │  Message Type     │  Payload Size     │  Sequence Number                  │
 │  u32              │  u32              │  u64                              │
 └───────────────────┴───────────────────┴───────────────────────────────────┘
 │◄───────────────────────────── 16 bytes header ───────────────────────────►│
 │  Payload (Payload Size bytes, may be 0)                                   │
```

| Offset | Size | Field | Meaning |
|---|---|---|---|
| 0 | 4 | **Message Type** | Which message this is (table in §3.3) |
| 4 | 4 | **Payload Size** | Number of payload bytes after the header. `0` is valid |
| 8 | 8 | **Sequence Number** | Counter of the **sender**, starts at 1, +1 for every message it sends (§3.7) |

The receiver always reads **exactly 16 bytes** (header), then **exactly Payload Size bytes** (§3.11).

## 3.3 Message catalogue

| Type | Name | Direction | Payload | Purpose |
|---:|---|---|---|---|
| 1 | `HELLO` | both (Source first, Proxy replies) | 4 bytes | Handshake and protocol version |
| 2 | `STREAM_START` | Source → Proxy | 28 bytes | Describes the media that will follow |
| 3 | `VIDEO_DATA` | Source → Proxy | 8 + frame bytes | One decoded video frame |
| 4 | `STREAM_END` | Source → Proxy | empty | The file finished normally |
| 5 | `ERROR` | both | 4 + text | Something is wrong; connection will be closed |
| 6 | `GOODBYE` | both | empty | Graceful close, no problem |
| 7 | `START_SENDING` | Proxy → Source | empty | Permission to send media (a browser is ready) |
| 8 | `AUDIO_DATA` | Source → Proxy | 8 + PCM bytes | One chunk of decoded audio |

Types 7 and 8 are additions to the book's list (architecture §12.4). Type numbers are fixed. New messages get new numbers, never reuse one.

## 3.4 Message details

### 3.4.1 `HELLO` (type 1)

| Offset | Size | Field | Value |
|---:|---:|---|---|
| 0 | 4 | `version` (u32) | `1` for this document |

- The **Source sends `HELLO` first**, right after TCP connects.
- The **Proxy replies with its own `HELLO`** (same `version`) if it supports that version.
- If the Proxy does not support the version → it sends `ERROR UNSUPPORTED_VERSION` and closes.

### 3.4.2 `STREAM_START` (type 2)

Sent once by the Source, right after the handshake. Payload is **fixed size, 28 bytes**, always present even when there is no audio (audio fields are then zero).

| Offset | Size | Field | Notes |
|---:|---:|---|---|
| 0 | 4 | `width` (u32) | Pixels. Default 640 |
| 4 | 4 | `height` (u32) | Pixels. Default 360 |
| 8 | 4 | `pixel_format` (u32) | `1` = RGB24 (3 bytes/pixel, row by row, no padding). Only value allowed in v1 |
| 12 | 4 | `fps_num` (u32) | Frame rate numerator. Default 30 |
| 16 | 4 | `fps_den` (u32) | Frame rate denominator. Default 1 (so 30/1 = 30 fps; 30000/1001 = 29.97) |
| 20 | 1 | `audio_present` (u8) | `0` = video only, `1` = audio follows |
| 21 | 1 | `audio_channels` (u8) | Default 2. `0` if no audio |
| 22 | 1 | `audio_format` (u8) | `1` = PCM signed 16-bit little-endian, interleaved. `0` if no audio |
| 23 | 1 | `reserved` (u8) | MUST be `0`. Receiver ignores it |
| 24 | 4 | `audio_sample_rate` (u32) | Samples per second per channel. Default 48000. `0` if no audio |

Rules: `width`, `height`, `fps_num`, `fps_den` MUST be > 0. `pixel_format` MUST be 1. If `audio_present = 1`: channels in 1..2, `audio_format = 1`, `audio_sample_rate` > 0. Anything else → `ERROR UNSUPPORTED_MEDIA`.

From these fields both sides compute:
- **Expected `VIDEO_DATA` payload size** = `8 + width × height × 3`
- **Expected `AUDIO_DATA` payload size** = `8 + k × audio_channels × 2` for some integer `k ≥ 1` (k = number of samples per channel in the chunk)

### 3.4.3 `VIDEO_DATA` (type 3)

| Offset | Size | Field | Notes |
|---:|---:|---|---|
| 0 | 8 | `timestamp_us` (u64) | When this frame should be shown, from stream start |
| 8 | `width×height×3` | `pixels` | RGB24, raw, top row first |

- Frames are sent in **increasing timestamp order**.
- Size MUST equal exactly the expected size from `STREAM_START`.

### 3.4.4 `AUDIO_DATA` (type 8)

| Offset | Size | Field | Notes |
|---:|---:|---|---|
| 0 | 8 | `timestamp_us` (u64) | Timestamp of the first sample in the chunk |
| 8 | n | `samples` | PCM S16LE interleaved (L R L R …) |

- Only allowed if `STREAM_START.audio_present = 1`.
- Chunk size is chosen by the Source. **Default 1,024 samples per channel** (about 21 ms at 48 kHz), i.e. `8 + 1024 × 2 × 2` = 4,104 bytes for stereo.
- `(payload size − 8)` MUST be a multiple of `audio_channels × 2`.

### 3.4.5 `STREAM_END` (type 4)

Empty payload. The Source has sent the last frame/chunk. The Proxy lets the buffered frames play out, tells the browser `stream-ended` (Part B), and closes the session.

### 3.4.6 `START_SENDING` (type 7)

Empty payload, **Proxy → Source**. Means: "a browser finished the signaling and the WebRTC link is ready, you may send media now". The Source MUST NOT send `VIDEO_DATA`/`AUDIO_DATA` before receiving it (decision D2/D3).

### 3.4.7 `ERROR` (type 5)

| Offset | Size | Field | Notes |
|---:|---:|---|---|
| 0 | 4 | `error_code` (u32) | See §3.9 |
| 4 | 0..1024 | `message` | UTF-8 text for humans, not parsed by code. Max 1,024 bytes |

After sending or receiving `ERROR`, both sides go to **Stopping** and close the TCP connection.

### 3.4.8 `GOODBYE` (type 6)

Empty payload. "I am closing normally." The sender closes TCP right after. The receiver does **not** reply, it just stops and closes its side.

## 3.5 Conversation flow

```mermaid
sequenceDiagram
    participant S as Video Source (C++)
    participant P as Video Proxy (Python)
    participant B as Browser

    S->>P: TCP connect
    S->>P: HELLO (seq 1, version 1)
    P->>S: HELLO (seq 1, version 1)
    S->>P: STREAM_START (seq 2, 640x360, 30 fps, audio 48k stereo)
    Note over S: waits (sends nothing)
    B->>P: WebSocket + offer
    P->>B: answer
    Note over B,P: WebRTC connects
    P->>S: START_SENDING (seq 2)
    S->>P: VIDEO_DATA (seq 3, ts 0)
    S->>P: AUDIO_DATA (seq 4, ts 0)
    S->>P: VIDEO_DATA (seq 5, ts 33333)
    Note over S,P: ... frames and audio, interleaved by timestamp ...
    S->>P: STREAM_END (seq n)
    P->>B: stream-ended (WebSocket JSON)
    S->>P: GOODBYE (seq n+1)
    Note over S,P: TCP closed
```

Notes:
- If the browser is already ready **before** the Source connects, `START_SENDING` is sent as soon as `STREAM_START` is validated.
- The Source's loop interleaves video and audio **by timestamp** (single thread, architecture §4.1).
- Normal ending: `STREAM_END` then `GOODBYE`. Browser closing: the Proxy sends `GOODBYE` to the Source and stops everything (default P13).

## 3.6 Allowed messages per state

States are the per-session states of architecture §8: **Connecting → Connected → Streaming → Stopping**. Here, "Connecting" = TCP open but handshake not finished; "Connected" = handshake done, waiting for media permission; "Streaming" = media flowing.

**What the Proxy accepts from the Source**

| State | Allowed from Source | Anything else |
|---|---|---|
| Connecting | `HELLO` | `ERROR UNEXPECTED_MESSAGE` |
| Connected | `STREAM_START` (once only), `GOODBYE`, `ERROR` | `ERROR UNEXPECTED_MESSAGE` |
| Streaming | `VIDEO_DATA`, `AUDIO_DATA` (if audio announced), `STREAM_END`, `GOODBYE`, `ERROR` | `ERROR UNEXPECTED_MESSAGE` |
| Stopping | nothing (ignore and close) | n/a |

**What the Source accepts from the Proxy**

| State | Allowed from Proxy | Anything else |
|---|---|---|
| Connecting | `HELLO`, `ERROR` | `ERROR UNEXPECTED_MESSAGE` |
| Connected | `START_SENDING` (once only), `GOODBYE`, `ERROR` | `ERROR UNEXPECTED_MESSAGE` |
| Streaming | `GOODBYE`, `ERROR` | `ERROR UNEXPECTED_MESSAGE` |
| Stopping | nothing | n/a |

State changes:
- Source: `Connecting → Connected` when the Proxy's `HELLO` arrives (after the Source sent `HELLO` and `STREAM_START`). `Connected → Streaming` when `START_SENDING` arrives.
- Proxy: `Connecting → Connected` after it validated `HELLO` and replied. It stays `Connected` through `STREAM_START` and until a browser is ready and it sends `START_SENDING`; then → `Streaming`.
- Any state → `Stopping` on `ERROR`, `GOODBYE`, `STREAM_END` (Proxy side), a TCP close, or a timeout.

## 3.7 Sequence numbers

- **Each side keeps its own counter.** The first message a side sends has `seq = 1`, the next `2`, and so on. So both directions start at 1 (see the two `HELLO`s in §3.5).
- The receiver keeps `expected = last_received + 1` for the **peer's** messages. On mismatch → `ERROR SEQUENCE_ERROR` and stop.
- Purpose: TCP already guarantees order and no loss, so the sequence number is **not for recovery**. It is for **detecting bugs** (a message skipped or sent twice by our own code) and for logs ("failed at seq 4,120").
- The counter never wraps in practice (u64).

## 3.8 Validation rules

The receiver checks, **in this order**, for every incoming message. The first failure decides the error.

1. **Header complete:** 16 bytes were read (else the peer closed mid-message → treat as disconnect).
2. **Known type:** `Message Type` is in 1..8, otherwise `INVALID_MESSAGE_TYPE`.
3. **Size limit:** `Payload Size ≤ 10,485,760` (10 MB), otherwise `INVALID_SIZE`. This is checked **before** allocating or reading the payload.
4. **Sequence:** equals `expected`, otherwise `SEQUENCE_ERROR`.
5. **State:** the type is allowed in the current state (§3.6), otherwise `UNEXPECTED_MESSAGE`.
6. **Payload size fits the type:** `HELLO` = 4; `STREAM_START` = 28; `STREAM_END`/`GOODBYE`/`START_SENDING` = 0; `ERROR` = 4..1028; `VIDEO_DATA` = exactly expected video size; `AUDIO_DATA` = per §3.4.4. Otherwise `INVALID_SIZE`.
7. **Payload content:** field rules (version supported, media supported). Otherwise `UNSUPPORTED_VERSION` / `UNSUPPORTED_MEDIA`.

On any failure: send `ERROR` (best effort), log at `ERROR` level with the sequence number, go to **Stopping**, close TCP, and notify the browser with `stream-ended` (reason `error`) if one is connected.

## 3.9 Errors

| Code | Name | When |
|---:|---|---|
| 1 | `UNSUPPORTED_VERSION` | `HELLO.version` not supported |
| 2 | `INVALID_MESSAGE_TYPE` | Type not in 1..8 |
| 3 | `INVALID_SIZE` | Payload too large, or wrong size for this message |
| 4 | `SEQUENCE_ERROR` | Sequence number is not the expected one |
| 5 | `UNEXPECTED_MESSAGE` | Valid message but not allowed in this state or direction |
| 6 | `UNSUPPORTED_MEDIA` | Pixel format, codec/format, channels, or zero values we cannot handle |
| 7 | `INTERNAL_ERROR` | The sender hit a problem of its own (e.g. cannot read the file) |
| 8 | `SOURCE_BUSY` | A Source is already connected |

Error handling is always the same: **report → stop → close**. There is no recovery or retry inside a session (default P5). Starting again means a new TCP connection.

Source-side problems that happen **before** connecting (file missing, unsupported media, architecture default P12) are not protocol errors: the Source prints the reason and exits with code 2 (configuration or input error, architecture §18) without ever connecting.

## 3.10 Timeouts, keepalive, shutdown

| Item | Default | Configurable |
|---|---|---|
| Handshake timeout (TCP open → `HELLO` complete) | 10 s | yes |
| Read timeout while **Streaming** (no message received at all) | 5 s | yes |
| Wait for `START_SENDING` (Source in Connected) | **no timeout**, waits for a browser (D2) | n/a |

**Read-timeout rule:** the streaming read timeout wraps **only** the wait for bytes from the socket (the `readexactly` call). Time the Proxy spends paused because its frame queue is full (backpressure, D4) does NOT count, otherwise a healthy Source would be cut off.
| TCP keepalive | enabled on both sockets | OS defaults |

- **No application heartbeat** (architecture P11). While waiting in `Connected` the TCP keepalive notices a dead peer. While `Streaming`, the constant flow of frames is itself the heartbeat, so the read timeout is enough.
- **Backpressure:** if the Proxy reads slowly, the TCP buffers fill and the Source's blocking `send` waits. This is intended (D4), it is not an error.
- **Graceful shutdown:** the closer sends `GOODBYE` (or `ERROR`), then closes the socket. Both sides MUST release the socket and stop their loops (cancel asyncio tasks on the Proxy side).
- **Abrupt close** (peer closes TCP without `GOODBYE`): treat as disconnect → Stopping; Proxy notifies the browser (`source-disconnected`).

## 3.11 Reading from TCP (`readExact`)

TCP is a **byte stream**. One `recv()` may return half a header, or one header plus half a payload, or three messages. Therefore both sides MUST use a helper that loops until it has exactly N bytes:

```
readExact(n):
    buffer = empty
    while buffer.length < n:
        chunk = socket.read(n - buffer.length)
        if chunk is empty:            # peer closed
            raise Disconnected
        buffer += chunk
    return buffer

readMessage():
    header  = readExact(16)
    type, size, seq = unpack_big_endian("IIQ", header)
    validate type, size, seq          # before reading payload
    payload = readExact(size)         # size may be 0
    return (type, seq, payload)
```

- **C++:** loop on `recv()` handling partial reads; also loop on `send()` for partial writes (`writeAll`).
- **Python:** `await reader.readexactly(n)` (asyncio) does exactly this. `struct.unpack(">IIQ", header)`.
- Never assume one `recv()` equals one message.

## 3.12 Sizes and limits

| Item | Value |
|---|---|
| Header | 16 bytes |
| Max payload (default) | 10 MB = 10,485,760 bytes |
| `VIDEO_DATA` at 640×360 | 8 + 691,200 = **691,208 bytes** (`0x000A8C08`) |
| `VIDEO_DATA` at 1280×720 | 8 + 2,764,800 = 2,764,808 bytes |
| `VIDEO_DATA` at 1920×1080 | 8 + 6,220,800 = 6,220,808 bytes (still under 10 MB) |
| `VIDEO_DATA` at 3840×2160 | 24,883,208 bytes. **Exceeds 10 MB**; would need a higher limit (agreed by both sides) |
| `AUDIO_DATA` default | 4,104 bytes |
| Bandwidth at 640×360 @ 30 fps | about 20.7 MB/s video + 0.19 MB/s audio |

The 10 MB limit protects the Proxy from a buggy or hostile sender asking it to allocate gigabytes (security, architecture §16).

---

# Part B: Signaling (Browser ⇄ Proxy)

Channel: **WebSocket** (text frames, UTF-8 JSON) on the Proxy's HTTP server, default `ws://127.0.0.1:8080/ws` (architecture §18). The browser opens it when the user presses **Play**.

Every message is one JSON object with a `type` field.

### B.1 `offer` (Browser → Proxy)

```json
{ "type": "offer", "sdp": "v=0\r\no=- 46117 2 IN IP4 127.0.0.1\r\n..." }
```

- `sdp`: the SDP text from `RTCPeerConnection.createOffer()` after `setLocalDescription`. It MUST ask to **receive** one video and one audio track (`recvonly`).
- The **browser creates the offer** (P3).

### B.2 `answer` (Proxy → Browser)

```json
{ "type": "answer", "sdp": "v=0\r\no=- 3873 3873 IN IP4 127.0.0.1\r\n..." }
```

- Created by `aiortc` from the offer. Contains the Proxy's video and audio tracks, the codecs chosen, the DTLS fingerprint and the network candidates (assumed to be inside the SDP, confirmed by **Spike S1**).

### B.3 `stream-ended` (Proxy → Browser)

```json
{ "type": "stream-ended", "reason": "finished" }
```

| `reason` | Meaning | Triggered by |
|---|---|---|
| `finished` | The video ended normally | Source sent `STREAM_END` |
| `source-disconnected` | The Source vanished | TCP closed without `GOODBYE`, or `GOODBYE` mid-stream |
| `error` | A protocol or internal error | Any Part A failure (§3.8) |

The browser shows the matching message and closes the WebRTC connection.

### B.4 Signaling rules

- Order: `offer` first, then `answer`. Any other order or an unknown `type` → the Proxy closes the WebSocket (and logs it).
- Invalid JSON, or missing/empty `sdp` → close the WebSocket with code 1003 (unsupported data), log a warning, nothing else is affected.
- One browser at a time in the first version (extra WebSocket connections are refused). Several viewers are an M5 extension (architecture §17, one bounded queue per viewer, frames dropped for a slow viewer); the signaling messages do not change.
- If the browser closes the WebSocket or the WebRTC connection → the Proxy stops everything (default P13) and sends `GOODBYE` to the Source.
- Signaling is plain `ws://` on localhost (not encrypted). Acceptable for the project scope; production would use `wss://` (architecture §16).

---

# 5. Byte-level examples

All numbers are hexadecimal bytes. Header shown as `Type | Size | Sequence`.

**`HELLO`, Source → Proxy (first message, version 1)**
```
00 00 00 01 | 00 00 00 04 | 00 00 00 00 00 00 00 01
payload: 00 00 00 01
```

**`STREAM_START`, Source → Proxy (640×360, 30 fps, stereo 48 kHz audio)**
```
header: 00 00 00 02 | 00 00 00 1C | 00 00 00 00 00 00 00 02
payload (28 bytes):
00 00 02 80   width = 640
00 00 01 68   height = 360
00 00 00 01   pixel_format = 1 (RGB24)
00 00 00 1E   fps_num = 30
00 00 00 01   fps_den = 1
01            audio_present = 1
02            audio_channels = 2
01            audio_format = 1 (S16LE)
00            reserved = 0
00 00 BB 80   audio_sample_rate = 48000
```

**`START_SENDING`, Proxy → Source (second message the Proxy sent)**
```
00 00 00 07 | 00 00 00 00 | 00 00 00 00 00 00 00 02
```

**`VIDEO_DATA`, first frame (size = 691,208 = `0x000A8C08`)**
```
00 00 00 03 | 00 0A 8C 08 | 00 00 00 00 00 00 00 03
timestamp: 00 00 00 00 00 00 00 00   (then 691,200 bytes of RGB24 pixels)
```

**`AUDIO_DATA`, first chunk**
```
00 00 00 08 | 00 00 10 08 | 00 00 00 00 00 00 00 04
timestamp: 00 00 00 00 00 00 00 00   (then 4,096 bytes of PCM = 1,024 samples × 2 ch × 2 bytes)
```

**`VIDEO_DATA`, second frame (note: sequence jumped over the audio message)**
```
00 00 00 03 | 00 0A 8C 08 | 00 00 00 00 00 00 00 05
timestamp: 00 00 00 00 00 00 82 35   (33,333 µs = 2nd frame at 30 fps)
```

**`STREAM_END`**
```
00 00 00 04 | 00 00 00 00 | 00 00 00 00 00 00 00 5A
```

**`GOODBYE`**
```
00 00 00 06 | 00 00 00 00 | 00 00 00 00 00 00 00 5B
```

**`ERROR`**
```
00 00 00 05 | 00 00 00 15 | 00 00 00 00 00 00 00 03
payload: 00 00 00 03 | 70 61 79 6C 6F 61 64 20 74 6F 6F 20 6C 61 72 67 65   (code 3, "payload too large")
```

---

# 6. Shared test vectors (`tests/protocol/vectors.json`)

The C++ and Python sides do **not** share code (no `common/` folder, architecture §12.4). They stay compatible because **both are tested against the same file of byte examples**. The Architecture team owns this file; every team's unit tests load it.

**Format (proposed):**

```json
{
  "protocol_version": 1,
  "valid": [
    { "name": "hello_v1", "direction": "source_to_proxy", "state": "connecting",
      "hex": "00000001 00000004 0000000000000001 00000001",
      "decoded": { "type": "HELLO", "seq": 1, "version": 1 } }
  ],
  "invalid": [
    { "name": "unknown_type", "state": "connecting",
      "hex": "00000063 00000000 0000000000000003",
      "expect_error": "INVALID_MESSAGE_TYPE" }
  ]
}
```

**Vectors to include (minimum):**

| Group | Cases |
|---|---|
| Valid, one per message type | `HELLO`, `STREAM_START` (with audio / without audio), `START_SENDING`, `VIDEO_DATA` (small 2×2 frame to keep the file short), `AUDIO_DATA`, `STREAM_END`, `ERROR`, `GOODBYE` |
| Invalid header | Unknown type (e.g. 99), size of 10,485,761 bytes (one over the limit), wrong sequence (skipped, repeated, starting at 0) |
| Invalid payload | `HELLO` with wrong size, `STREAM_START` with width 0, `pixel_format` 2, `audio_present = 1` with `audio_format = 0`, `VIDEO_DATA` one byte short, `AUDIO_DATA` size not a multiple of 4 |
| Invalid state | `VIDEO_DATA` before `STREAM_START`, second `STREAM_START`, `AUDIO_DATA` when audio was not announced, `START_SENDING` twice |
| Stream splitting | The same valid byte sequence delivered in 1-byte pieces, and three messages glued together, must decode identically (tests `readExact`) |
| Truncation | Connection closed after 10 bytes of a header, and after half a payload → "disconnected", not a crash |

**Example of a vector the 'invalid' group uses** (unknown type 99):
```
00 00 00 63 | 00 00 00 00 | 00 00 00 00 00 00 00 03
```

Rules for use: C++ unit tests (GoogleTest) and Python unit tests (pytest) each parse the file and must give the same decoded result or the same error code for every vector. When the protocol changes, **vectors change first**, then the code.

---

# 7. Versioning and extensibility

- `HELLO.version` is a single integer. This document = **version 1**.
- **Adding a message type** (e.g., a future `PAUSE`): use a new number, bump the version, and make older peers reject it with `UNEXPECTED_MESSAGE`/`INVALID_MESSAGE_TYPE`.
- **Adding fields** to an existing payload: only allowed with a version bump (payload sizes are checked exactly).
- Reserved: `STREAM_START.reserved` (byte 23) and the unused part of `pixel_format` / `audio_format` values.
- **Compressed passthrough (later optimization):** a new `pixel_format` value (for example "H.264 packets") plus a rule that `VIDEO_DATA` then carries one compressed packet. The header and framing do not change. Not part of version 1.
- **Multi-client / multi-source:** the protocol is per TCP connection, so more Sources are more connections. A source identifier would be added to `HELLO` in a later version.

---

# 8. Decisions and defaults used in this file

Ones from `architecture.md` §12:

| ID | Decision / default | Where used |
|---|---|---|
| D2, D3 | Source waits for a ready browser; explicit `START_SENDING` | §3.4.6, §3.5, §3.10 |
| D4 | Bounded queue, producer waits (backpressure) | §3.10 |
| D7 | Decoded RGB24 frames, 640×360 default | §3.4.2, §3.4.3 |
| D11 | Audio included: PCM, 48 kHz, 2 ch, 16-bit | §3.4.2, §3.4.4 |
| P1 | Big-endian | §2 |
| P2 | Type numbers 1..8 | §3.3 |
| P3 | Browser creates the Offer | Part B |
| P5 | Any error → Stopping | §3.8, §3.9 |
| P8 | Timestamp inside the payload | §3.4.3, §3.4.4 |
| P9 | `START_SENDING` name | §3.3 |
| P10 | Max payload 10 MB | §3.8, §3.12 |
| P11 | No heartbeat, TCP keepalive, read timeout only while Streaming | §3.10 |
| P12 | Unsupported media → exit before connecting | §3.9 |
| P13 | Browser closes → stop everything | §3.5, Part B |

New small defaults introduced by **this** file (please confirm or change):

| ID | Default | Why |
|---|---|---|
| P15 | Frame rate sent as `fps_num / fps_den` (two u32) | Real files have 29.97 fps. A single integer cannot express it |
| P16 | `STREAM_START` has a fixed 28-byte payload, audio fields zeroed when no audio | Simple parsing, no variable-length cases |
| P17 | Source sends `HELLO` first, Proxy replies with `HELLO` | The Proxy can refuse a version before anything else happens |
| P18 | `GOODBYE` needs no reply | One less state to test |
| P19 | Timeouts: handshake 10 s, streaming read 5 s, both configurable | At 30 fps, 5 s of silence is certainly a dead peer |
| P20 | `ERROR` payload = `u32 code` + UTF-8 text (max 1,024 bytes) | Machine-readable code plus a human message |
| P21 | Error codes 1..8 as in §3.9 | Small closed list; tests check the code, not the text |
| P22 | `stream-ended` reasons: `finished`, `source-disconnected`, `error` | The browser needs to show a different message for each |
| P23 | Audio chunk = 1,024 samples per channel by default | About 21 ms: small enough for sync, large enough to keep overhead low |

---

# 9. Implementation checklist per team

**C++ team (Source)**
- [ ] `ProtocolMessage` encode/decode (header + payloads), big-endian helpers.
- [ ] `readExact` / `writeAll` over a TCP socket (loops for partial reads/writes).
- [ ] `TcpStreamTransport` implementing `IStreamTransport`: connect, handshake, wait for `START_SENDING`, send media, `STREAM_END`, `GOODBYE`.
- [ ] Sequence counter (own, starts at 1) and expected counter for the Proxy's messages.
- [ ] Load `tests/protocol/vectors.json` in GoogleTest.

**Python team (Proxy)**
- [ ] `protocol.py`: `encode`/`decode`, `struct.unpack(">IIQ")`, message classes, error codes.
- [ ] Source Manager using `reader.readexactly`, validation in the order of §3.8, state checks of §3.6.
- [ ] Signaling Server with the JSON of Part B.
- [ ] Sends `START_SENDING` only when `STREAM_START` is valid **and** a browser is ready.
- [ ] pytest against `vectors.json`; `scripts/fake_source.py` that follows this document.

**JS team (Browser)**
- [ ] Signaling Client: open WebSocket on Play, send `offer`, handle `answer` and `stream-ended` (3 reasons → 3 messages).
- [ ] Ignore unknown `type` safely.

**Test team (Jest)**
- [ ] System tests that use the real Proxy and check browser behaviour for `finished`, `source-disconnected`, `error`.

**Architecture team**
- [ ] Own this file and `vectors.json`. Any change to the protocol is made here first, then announced to all teams.
