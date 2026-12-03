# DVS Performance Evaluation

**Project:** Distributed Video Streaming (DVS)
**Document:** `docs/performance.md`
**Version:** 0.1 (template: numbers are filled in sprint 3, M5)
**Owner:** Python team (measurements), Architecture team (review)
**Read first:** `docs/testing.md` (§4.7), `docs/architecture.md` (D6, D7, §7)

> Every cell marked `TBD` is filled with a **measured** number. No guessed numbers. The chapter asks for bottleneck analysis, so each section ends with an explanation.

## 1. Test setup

| Item | Value |
|---|---|
| Machine (CPU, cores, RAM, OS) | TBD |
| Python / `aiortc` / C++ compiler versions | TBD |
| Media | `tests/data/sample.mp4`, 640×360, 30 fps, 48 kHz stereo |
| Queue size | 30 frames (default) |
| Tool | `tests/performance` script: `aiortc` fake clients + `psutil` |
| Date and commit | TBD |

## 2. Results

| Measure | Method | Target | Result | Pass? |
|---|---|---|---|---|
| Throughput Source → Proxy | `fake_source.py` as fast as allowed | 30 fps at 640×360 (about 21 MB/s) | TBD | TBD |
| CPU, 1 browser | `psutil` for 60 s | under one core, no growth | TBD | TBD |
| Memory | `psutil` for 5 minutes | flat (queue ≈ 21 MB) | TBD | TBD |
| Latency | frame timestamp vs time received | documented | TBD | n/a |
| A/V sync | audio vs video timestamps at client | drift under 100 ms | TBD | TBD |

### Many clients (needs PY-14; report what the Proxy supports)

| Clients | CPU | Memory | Latency | Frames dropped | Notes |
|---:|---|---|---|---|---|
| 1 | TBD | TBD | TBD | TBD | |
| 2 | TBD | TBD | TBD | TBD | |
| 5 | TBD | TBD | TBD | TBD | |
| 10 | TBD | TBD | TBD | TBD | |
| 20 | TBD | TBD | TBD | TBD | |

## 3. Bottleneck analysis

TBD. Expected places to look (architecture D6, D7): Python compressing raw frames per client; the ~20 MB/s TCP link carrying raw RGB24; a single event-loop thread. State where the first limit appears and why.

## 4. Optimization decision

Compressed packets (D7) are added **only if** the numbers above show they are needed, and only after discussion with Architecture. Decision and reason: TBD.

## 5. Full test run (M6)

| Suite | Command | Result | Date |
|---|---|---|---|
| C++ unit + protocol | `ctest --test-dir build` | TBD | TBD |
| Python unit + integration | `cd proxy && pytest tests/` | TBD | TBD |
| Browser unit | `cd browser && npm test` | TBD | TBD |
| System | `cd tests/system && npm test` | TBD | TBD |
| Performance | `pytest tests/performance -m performance` | TBD | TBD |
