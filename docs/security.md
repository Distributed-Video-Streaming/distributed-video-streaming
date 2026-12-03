# DVS Security Considerations

**Project:** Distributed Video Streaming (DVS)
**Document:** `docs/security.md`
**Version:** 1.0 (draft for team review; replaces the HTTP-design version)
**Owner:** Architecture team
**Read first:** `docs/architecture.md` (§16), `docs/protocol.md` (§3.8, §3.12)

> Security is not the main goal of this project. We identify the risks and say what we do about each one.

## 1. What is protected

- The **Proxy** must not crash or run out of memory because of bad input.
- The **Source** must only open the file the operator chose.
- The **stream** should only be reachable by the people meant to see it.

## 2. Risks and mitigations

| # | Risk | Where | Mitigation | Test | Status |
|---|---|---|---|---|---|
| R1 | Malformed network packets | Source → Proxy parser | Strict validation in the order of protocol §3.8: complete header, known type, size ≤ 10 MB (checked **before** reading the payload), expected sequence, allowed in current state, size fits type, valid content. Bad input → `ERROR`, close session, Proxy stays alive | 35 shared vectors; integration "Bad messages" | In scope |
| R2 | Memory exhaustion by a huge size field | Proxy | 10,485,760-byte payload limit; bounded queues (30 frames) | Vectors `size_over_limit`; performance memory test | In scope |
| R3 | Excessive connection attempts | Proxy ports | One Source session at a time (`SOURCE_BUSY`); cap browser sessions (proposal: 20); handshake timeout 10 s; read timeout 5 s while Streaming | Integration tests | In scope (basic), limits are proposals |
| R4 | Unsafe file handling | Source | The operator's command line is the only way to choose the file; no path travels over the network; invalid files rejected before connecting; logs never contain file system paths | Unit tests, system "Missing file" | In scope |
| R5 | Unauthorized access (anyone can watch or feed) | Both ports | Authentication is an advanced extension (out of scope). Default mitigation: Proxy listens on `127.0.0.1` only; another address is an explicit setting | Manual check of defaults | Deferred, default mitigation |
| R6 | Unencrypted communication | Signaling `ws://`, Source → Proxy TCP | WebRTC media is always encrypted (DTLS/SRTP). Signaling and TCP link are not: accepted for a local demo. For real deployment: `wss://` and TLS around the TCP link | none | Accepted risk, documented |
| R7 | Malformed signaling input | Signaling Server | Invalid JSON or empty `sdp` → close with code 1003; unknown `type` or wrong order → close; Proxy survives | pytest Signaling tests | In scope |
| R8 | Sensitive data in logs | Both | No file system paths or other sensitive details are logged | Review | In scope |

## 3. Residual risks

- Anyone on the same network can reach the Proxy if the operator changes `--host` from `127.0.0.1`.
- `ws://` signaling and plain TCP can be read or changed by someone on the path.
- Both are acceptable for the project scope and must be mentioned in the final presentation.
