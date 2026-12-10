/**
 * Performance tests for browser/js/webrtc.js
 * Loosen limits on a slow machine: PERF_MULTIPLIER=3 npx jest tests/performance
 */
const { performance } = require('perf_hooks');
const WebRTCClient = require('../../browser/js/webrtc');

if (typeof WebRTCClient !== 'function') {
    throw new Error(
        'webrtc.js does not export WebRTCClient. Add module.exports = WebRTCClient at the bottom of browser/js/webrtc.js'
    );
}

const MULT = Number(process.env.PERF_MULTIPLIER || 1);
const limit = (ms) => ms * MULT;

/* Lightweight fake peer connection (plain counters, no jest.fn). */
class FastPeerConnection {
    static last = null;

    constructor() {
        this.connectionState = 'new';
        this.remoteSet = 0;
        this.candidatesAdded = 0;
        this.closed = 0;
        FastPeerConnection.last = this;
    }
    addTransceiver() { }
    async createOffer() {
        return { type: 'offer', sdp: 'v=0 fake-offer' };
    }
    async setLocalDescription() { }
    async setRemoteDescription() {
        this.remoteSet++;
    }
    async addIceCandidate() {
        this.candidatesAdded++;
    }
    close() {
        this.closed++;
    }
}

function makeSignaling() {
    return {
        sent: 0,
        send() {
            this.sent++;
        },
        onMessage: () => { },
    };
}

function makeHandlers() {
    const counts = { stream: 0, state: 0, error: 0 };
    return {
        counts,
        onStream: () => counts.stream++,
        onState: () => counts.state++,
        onError: () => counts.error++,
    };
}

async function startClient() {
    const signaling = makeSignaling();
    const handlers = makeHandlers();
    const client = new WebRTCClient(signaling, handlers);
    await client.start();
    return { client, signaling, handlers, pc: FastPeerConnection.last };
}

async function measure(fn) {
    await fn(); // warm-up run so JIT compilation isn't counted
    const start = performance.now();
    await fn();
    return performance.now() - start;
}

beforeEach(() => {
    global.RTCPeerConnection = FastPeerConnection;
});

afterEach(() => {
    delete global.RTCPeerConnection;
});

describe('WebRTCClient performance', () => {
    test('1,000 start/close cycles', async () => {
        const ms = await measure(async () => {
            for (let i = 0; i < 1000; i++) {
                const { client } = await startClient();
                client.close();
                expect(client.pc).toBeNull();
            }
        });

        expect(ms).toBeLessThan(limit(500));
    });

    test('sends 10,000 local ICE candidates quickly', async () => {
        const { pc, signaling } = await startClient();
        const event = { candidate: { candidate: 'candidate:1 1 UDP 1 192.168.1.5 5000 typ host' } };

        const ms = await measure(() => {
            for (let i = 0; i < 10000; i++) pc.onicecandidate(event);
        });

        expect(signaling.sent).toBe(1 + 20000); // offer + warm-up + measured run
        expect(ms).toBeLessThan(limit(200));
    });

    test('processes 10,000 incoming candidate messages quickly', async () => {
        const { pc, signaling } = await startClient();
        const msg = { type: 'candidate', candidate: { candidate: 'candidate:2 1 UDP 1 10.0.0.2 6000 typ host' } };

        const ms = await measure(async () => {
            for (let i = 0; i < 10000; i++) await signaling.onMessage(msg);
        });

        expect(pc.candidatesAdded).toBe(20000);
        expect(ms).toBeLessThan(limit(300));
    });

    test('handles 10,000 mixed messages (answer, candidate, error, unknown)', async () => {
        const { pc, signaling, handlers } = await startClient();
        const messages = [
            { type: 'answer', sdp: 'v=0 fake-answer' },
            { type: 'candidate', candidate: {} },
            { type: 'error', message: 'oops' },
            { type: 'unknown' },
        ];

        const ms = await measure(async () => {
            for (let i = 0; i < 10000; i++) await signaling.onMessage(messages[i % 4]);
        });

        expect(pc.remoteSet).toBe(5000);
        expect(pc.candidatesAdded).toBe(5000);
        expect(handlers.counts.error).toBe(5000);
        expect(ms).toBeLessThan(limit(300));
    });

    test('reports 10,000 connection state changes quickly', async () => {
        const { pc, handlers } = await startClient();
        pc.connectionState = 'connected';

        const ms = await measure(() => {
            for (let i = 0; i < 10000; i++) pc.onconnectionstatechange();
        });

        expect(handlers.counts.state).toBe(20000);
        expect(ms).toBeLessThan(limit(100));
    });

    test('close() on a closed client is a cheap no-op (100,000 calls)', async () => {
        const { client, pc } = await startClient();
        client.close();

        const ms = await measure(() => {
            for (let i = 0; i < 100000; i++) client.close();
        });

        expect(pc.closed).toBe(1);
        expect(ms).toBeLessThan(limit(100));
    });
});