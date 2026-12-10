/**
 * Unit tests for browser/js/webrtc.js
 */
const WebRTCClient = require('../../browser/js/webrtc');

if (typeof WebRTCClient !== 'function') {
    throw new Error(
        'webrtc.js does not export WebRTCClient. Add module.exports = WebRTCClient at the bottom of browser/js/webrtc.js'
    );
}

/* Fake RTCPeerConnection so tests run without a browser. */
class MockPeerConnection {
    static instances = [];
    static offerError = null;

    constructor() {
        this.connectionState = 'new';
        this.addTransceiver = jest.fn();
        this.createOffer = jest.fn(async () => {
            if (MockPeerConnection.offerError) throw MockPeerConnection.offerError;
            return { type: 'offer', sdp: 'v=0 fake-offer' };
        });
        this.setLocalDescription = jest.fn(async () => { });
        this.setRemoteDescription = jest.fn(async () => { });
        this.addIceCandidate = jest.fn(async () => { });
        this.close = jest.fn();
        this.ontrack = null;
        this.onconnectionstatechange = null;
        this.onicecandidate = null;
        MockPeerConnection.instances.push(this);
    }
}

const lastPc = () => MockPeerConnection.instances[MockPeerConnection.instances.length - 1];

function makeSignaling() {
    return { send: jest.fn(), onMessage: () => { } };
}

function makeHandlers() {
    return { onStream: jest.fn(), onState: jest.fn(), onError: jest.fn() };
}

async function startClient() {
    const signaling = makeSignaling();
    const handlers = makeHandlers();
    const client = new WebRTCClient(signaling, handlers);
    await client.start();
    return { client, signaling, handlers, pc: lastPc() };
}

beforeEach(() => {
    MockPeerConnection.instances = [];
    MockPeerConnection.offerError = null;
    global.RTCPeerConnection = MockPeerConnection;
});

afterEach(() => {
    delete global.RTCPeerConnection;
});

describe('constructor', () => {
    test('stores signaling and handlers', () => {
        const signaling = makeSignaling();
        const handlers = makeHandlers();
        const client = new WebRTCClient(signaling, handlers);
        expect(client.signaling).toBe(signaling);
        expect(client.handlers).toBe(handlers);
    });

    test('starts with no peer connection', () => {
        const client = new WebRTCClient(makeSignaling(), makeHandlers());
        expect(client.pc).toBeNull();
    });
});

describe('start()', () => {
    test('creates and stores a peer connection', async () => {
        const { client, pc } = await startClient();
        expect(MockPeerConnection.instances).toHaveLength(1);
        expect(client.pc).toBe(pc);
    });

    test('adds a receive-only video transceiver', async () => {
        const { pc } = await startClient();
        expect(pc.addTransceiver).toHaveBeenCalledWith('video', { direction: 'recvonly' });
    });

    test('creates an offer, sets it locally, then sends it', async () => {
        const { pc, signaling } = await startClient();
        expect(pc.createOffer).toHaveBeenCalledTimes(1);
        expect(pc.setLocalDescription).toHaveBeenCalledWith({ type: 'offer', sdp: 'v=0 fake-offer' });
        expect(signaling.send).toHaveBeenCalledWith({ type: 'offer', sdp: 'v=0 fake-offer' });
        expect(pc.setLocalDescription.mock.invocationCallOrder[0]).toBeLessThan(
            signaling.send.mock.invocationCallOrder[0]
        );
    });

    test('replaces signaling.onMessage with its own handler', async () => {
        const signaling = makeSignaling();
        const original = signaling.onMessage;
        const client = new WebRTCClient(signaling, makeHandlers());
        await client.start();
        expect(signaling.onMessage).not.toBe(original);
        expect(typeof signaling.onMessage).toBe('function');
    });

    test('rejects and sends nothing if the offer cannot be created', async () => {
        MockPeerConnection.offerError = new Error('offer failed');
        const signaling = makeSignaling();
        const client = new WebRTCClient(signaling, makeHandlers());
        await expect(client.start()).rejects.toThrow('offer failed');
        expect(signaling.send).not.toHaveBeenCalled();
    });
});

describe('peer connection events', () => {
    test('ontrack passes the first stream to onStream', async () => {
        const { pc, handlers } = await startClient();
        const stream = { id: 'stream-1' };
        pc.ontrack({ streams: [stream, { id: 'stream-2' }] });
        expect(handlers.onStream).toHaveBeenCalledWith(stream);
    });

    test('connection state changes are reported to onState', async () => {
        const { pc, handlers } = await startClient();
        pc.connectionState = 'connected';
        pc.onconnectionstatechange();
        expect(handlers.onState).toHaveBeenCalledWith('connected');
    });

    test('a local ICE candidate is sent through signaling', async () => {
        const { pc, signaling } = await startClient();
        const candidate = { candidate: 'candidate:1 1 UDP 1 192.168.1.5 5000 typ host' };
        pc.onicecandidate({ candidate });
        expect(signaling.send).toHaveBeenCalledWith({ type: 'candidate', candidate });
    });

    test('the end-of-candidates event (null) sends nothing', async () => {
        const { pc, signaling } = await startClient();
        signaling.send.mockClear(); // ignore the offer
        pc.onicecandidate({ candidate: null });
        expect(signaling.send).not.toHaveBeenCalled();
    });
});

describe('incoming signaling messages', () => {
    test('answer sets the remote description', async () => {
        const { pc, signaling } = await startClient();
        await signaling.onMessage({ type: 'answer', sdp: 'v=0 fake-answer' });
        expect(pc.setRemoteDescription).toHaveBeenCalledWith({ type: 'answer', sdp: 'v=0 fake-answer' });
    });

    test('candidate is added to the peer connection', async () => {
        const { pc, signaling } = await startClient();
        const candidate = { candidate: 'candidate:2 1 UDP 1 10.0.0.2 6000 typ host' };
        await signaling.onMessage({ type: 'candidate', candidate });
        expect(pc.addIceCandidate).toHaveBeenCalledWith(candidate);
    });

    test('error with a message is passed to onError', async () => {
        const { signaling, handlers } = await startClient();
        await signaling.onMessage({ type: 'error', message: 'Video not found.' });
        expect(handlers.onError).toHaveBeenCalledWith('Video not found.');
    });

    test('error without a message uses the default text', async () => {
        const { signaling, handlers } = await startClient();
        await signaling.onMessage({ type: 'error' });
        expect(handlers.onError).toHaveBeenCalledWith('The server reported an error.');
    });

    test('unknown message types are ignored', async () => {
        const { pc, signaling, handlers } = await startClient();
        await signaling.onMessage({ type: 'something-else' });
        expect(pc.setRemoteDescription).not.toHaveBeenCalled();
        expect(pc.addIceCandidate).not.toHaveBeenCalled();
        expect(handlers.onError).not.toHaveBeenCalled();
    });

    test('a failed setRemoteDescription reports a setup error', async () => {
        const { pc, signaling, handlers } = await startClient();
        pc.setRemoteDescription.mockRejectedValueOnce(new Error('bad sdp'));
        await signaling.onMessage({ type: 'answer', sdp: 'garbage' });
        expect(handlers.onError).toHaveBeenCalledWith('Could not set up the video connection.');
    });

    test('a failed addIceCandidate reports a setup error', async () => {
        const { pc, signaling, handlers } = await startClient();
        pc.addIceCandidate.mockRejectedValueOnce(new Error('bad candidate'));
        await signaling.onMessage({ type: 'candidate', candidate: {} });
        expect(handlers.onError).toHaveBeenCalledWith('Could not set up the video connection.');
    });

    test('a null message is caught and reported', async () => {
        const { signaling, handlers } = await startClient();
        await expect(signaling.onMessage(null)).resolves.toBeUndefined();
        expect(handlers.onError).toHaveBeenCalledWith('Could not set up the video connection.');
    });
});

describe('close()', () => {
    test('closes the peer connection and clears it', async () => {
        const { client, pc } = await startClient();
        client.close();
        expect(pc.close).toHaveBeenCalledTimes(1);
        expect(client.pc).toBeNull();
    });

    test('is safe before start()', () => {
        const client = new WebRTCClient(makeSignaling(), makeHandlers());
        expect(() => client.close()).not.toThrow();
        expect(client.pc).toBeNull();
    });

    test('is safe to call twice', async () => {
        const { client, pc } = await startClient();
        client.close();
        client.close();
        expect(pc.close).toHaveBeenCalledTimes(1);
    });
});