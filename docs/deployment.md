# DVS Deployment and How to Run

**Project:** Distributed Video Streaming (DVS)
**Document:** `docs/deployment.md`
**Version:** 1.0 (draft for team review)
**Owner:** Architecture team
**Read first:** `docs/architecture.md` (§18), `docs/testing.md` (§6)

## 1. Default deployment

All three programs run on one machine.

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

For a demo on a network: start the Proxy with `--host <machine address>` and give the Source `--proxy-host <that address>`. See `docs/security.md` (R5, R6) before doing this.

## 2. Configuration

| Program | Setting | Default |
|---|---|---|
| Proxy | `--host` | `127.0.0.1` |
| Proxy | `--source-port` | `5000` |
| Proxy | `--web-port` | `8080` |
| Proxy | `--queue-size` | `30` |
| Source | video file | required, first argument |
| Source | `--proxy-host`, `--proxy-port` | `127.0.0.1`, `5000` |
| Source | `--width`, `--height` | `640`, `360` |
| Both | `--log-level` | `info` |
| Browser | signaling address | `ws://<host the page came from>/ws` |

Exit codes for both programs: `0` clean shutdown, `1` runtime error, `2` configuration or input error.

## 3. Prerequisites

| Part | Needs |
|---|---|
| Source | C++ compiler, CMake, FFmpeg libraries (`avformat`, `avcodec`, `avutil`, `swscale`, `swresample`), GoogleTest for tests |
| Proxy | Python 3 and `pip install -r proxy/requirements.txt` (`aiohttp`, `aiortc`, `pytest`, `psutil`) |
| Browser | A recent Chromium-based browser; Node.js and npm for the Jest tests |
| Test data | `tests/data/sample.mp4` (create with the `ffmpeg` command in `docs/testing.md` §3) |

## 4. Build and run (target commands)

```
# 1. Build the Source
cmake -B build && cmake --build build

# 2. Start the Proxy (it serves the page too)
cd proxy && python -m dvs_proxy --host 127.0.0.1 --source-port 5000 --web-port 8080

# 3. Start the Source (it waits for a browser)
./build/source tests/data/sample.mp4 --proxy-host 127.0.0.1 --proxy-port 5000

# 4. Open http://localhost:8080 and press Play
```

Names of the binary and the Python module are proposals; the final ones go in each component README.

## 5. Run the tests

See `docs/testing.md` §6 for the full command table (ctest, pytest, performance, Jest unit, Jest system).

## 6. Stopping

Press Ctrl+C in each program. The Proxy cancels its tasks, drains queues, closes sockets, and exits with code 0.
