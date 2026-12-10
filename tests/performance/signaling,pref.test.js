/**
 * Performance tests for browser/js/signaling.js
 * Loosen limits on a slow machine: PERF_MULTIPLIER=3 npx jest tests/performance
 */
const { performance } = require('perf_hooks');
const SignalingClient = require('../../browser/js/signaling');

if (typeof SignalingClient !== 'function') {
  throw new Error(
    'signaling.js does not export SignalingClient. Add module.exports = SignalingClient at the bottom of browser/js/signaling.js'
  );
}

const MULT = Number(process.env.PERF_MULTIPLIER || 1);
const limit = (ms) => ms * MULT;

/* Lightweight fake socket (no jest.fn, so call tracking doesn't skew timings). */
class FastSocket {
  static OPEN = 1;
  static CLOSED = 3;
  static last = null;

  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sentCount = 0;
    this.sentBytes = 0;
    FastSocket.last = this;
  }
  send(data) {
    this.sentCount++;
    this.sentBytes += data.length;
  }
  close() {
    this.readyState = FastSocket.CLOSED;
  }
}

async function openClient() {
  const client = new SignalingClient('ws://localhost:8080');
  const pending = client.connect();
  const socket = FastSocket.last;
  socket.readyState = FastSocket.OPEN;
  socket.onopen();
  await pending;
  return { client, socket };
}

async function measure(fn) {
  await fn(); // warm-up run so JIT compilation isn't counted
  const start = performance.now();
  await fn();
  return performance.now() - start;
}

beforeEach(() => {
  global.WebSocket = FastSocket;
});

afterEach(() => {
  delete global.WebSocket;
});

describe('SignalingClient performance', () => {
  test('sends 10,000 messages quickly', async () => {
    const { client, socket } = await openClient();
    const msg = { type: 'ice-candidate', candidate: 'candidate:1 1 UDP 2122252543 192.168.1.5 54321 typ host' };

    const ms = await measure(() => {
      for (let i = 0; i < 10000; i++) client.send(msg);
    });

    expect(socket.sentCount).toBe(20000); // warm-up + measured run
    expect(ms).toBeLessThan(limit(200));
  });

  test('handles 10,000 incoming messages quickly', async () => {
    const { client, socket } = await openClient();
    let received = 0;
    client.onMessage = () => received++;
    const data = JSON.stringify({ type: 'answer', sdp: 'v=0\r\no=- 1 1 IN IP4 0.0.0.0\r\n' });

    const ms = await measure(() => {
      for (let i = 0; i < 10000; i++) socket.onmessage({ data });
    });

    expect(received).toBe(20000);
    expect(ms).toBeLessThan(limit(200));
  });

  test('ignores 10,000 invalid messages without slowing down', async () => {
    const { client, socket } = await openClient();
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => { });
    client.onMessage = () => { };

    const ms = await measure(() => {
      for (let i = 0; i < 10000; i++) socket.onmessage({ data: 'not json {' });
    });

    expect(warn).toHaveBeenCalledTimes(20000);
    expect(ms).toBeLessThan(limit(500));
    warn.mockRestore();
  });

  test('1,000 connect/close cycles', async () => {
    const ms = await measure(async () => {
      for (let i = 0; i < 1000; i++) {
        const { client } = await openClient();
        client.close();
        expect(client.ws).toBeNull();
      }
    });

    expect(ms).toBeLessThan(limit(500));
  });

  test('sends and receives a large (~500 KB) message', async () => {
    const { client, socket } = await openClient();
    const big = { type: 'offer', sdp: 'a=candidate:'.repeat(42000) }; // ~500 KB
    let got = null;
    client.onMessage = (m) => (got = m);

    const sendMs = await measure(() => client.send(big));
    const json = JSON.stringify(big);
    const recvMs = await measure(() => socket.onmessage({ data: json }));

    expect(socket.sentBytes).toBeGreaterThan(500000);
    expect(got.sdp.length).toBe(big.sdp.length);
    expect(sendMs).toBeLessThan(limit(50));
    expect(recvMs).toBeLessThan(limit(50));
  });

  test('send() on a closed client is a cheap no-op (100,000 calls)', async () => {
    const { client } = await openClient();
    client.close();

    const ms = await measure(() => {
      for (let i = 0; i < 100000; i++) client.send({ type: 'ping' });
    });

    expect(ms).toBeLessThan(limit(100));
  });
});