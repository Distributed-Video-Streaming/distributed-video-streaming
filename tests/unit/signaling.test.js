/**
 * Unit tests for browser/js/signaling.js
 */
const SignalingClient = require('../../browser/js/signaling');

if (typeof SignalingClient !== 'function') {
  throw new Error(
    'signaling.js does not export SignalingClient. Add module.exports = SignalingClient at the bottom of browser/js/signaling.js'
  );
}

/* Fake WebSocket so tests never need a real server. */
class MockWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static instances = [];

  constructor(url) {
    this.url = url;
    this.readyState = MockWebSocket.CONNECTING;
    this.send = jest.fn();
    this.close = jest.fn(() => {
      this.readyState = MockWebSocket.CLOSED;
    });
    this.onopen = null;
    this.onerror = null;
    this.onclose = null;
    this.onmessage = null;
    MockWebSocket.instances.push(this);
  }

  simulateOpen() {
    this.readyState = MockWebSocket.OPEN;
    this.onopen();
  }
  simulateError() {
    this.onerror({});
  }
  simulateClose() {
    this.readyState = MockWebSocket.CLOSED;
    this.onclose();
  }
  simulateMessage(data) {
    this.onmessage({ data });
  }
}

const lastSocket = () => MockWebSocket.instances[MockWebSocket.instances.length - 1];

async function openClient(url = 'ws://localhost:8080') {
  const client = new SignalingClient(url);
  const pending = client.connect();
  const socket = lastSocket();
  socket.simulateOpen();
  await pending;
  return { client, socket };
}

beforeEach(() => {
  MockWebSocket.instances = [];
  global.WebSocket = MockWebSocket;
});

afterEach(() => {
  jest.restoreAllMocks();
  delete global.WebSocket;
});

describe('constructor', () => {
  test('stores the url and starts with no socket', () => {
    const client = new SignalingClient('ws://example.com');
    expect(client.url).toBe('ws://example.com');
    expect(client.ws).toBeNull();
  });

  test('default callbacks are safe no-ops', () => {
    const client = new SignalingClient('ws://example.com');
    expect(typeof client.onMessage).toBe('function');
    expect(typeof client.onClose).toBe('function');
    expect(() => client.onMessage({})).not.toThrow();
    expect(() => client.onClose()).not.toThrow();
  });
});

describe('connect()', () => {
  test('opens a WebSocket to the given url', () => {
    const client = new SignalingClient('ws://proxy:9000');
    client.connect();
    expect(MockWebSocket.instances).toHaveLength(1);
    expect(lastSocket().url).toBe('ws://proxy:9000');
    expect(client.ws).toBe(lastSocket());
  });

  test('resolves when the socket opens', async () => {
    const client = new SignalingClient('ws://proxy');
    const pending = client.connect();
    lastSocket().simulateOpen();
    await expect(pending).resolves.toBeUndefined();
  });

  test('rejects with a friendly error when the proxy is unreachable', async () => {
    const client = new SignalingClient('ws://proxy');
    const pending = client.connect();
    lastSocket().simulateError();
    await expect(pending).rejects.toThrow('Could not reach the streaming server.');
  });

  test('calls onClose when the socket closes', async () => {
    const { client, socket } = await openClient();
    client.onClose = jest.fn();
    socket.simulateClose();
    expect(client.onClose).toHaveBeenCalledTimes(1);
  });

  test('default onClose does not throw', async () => {
    const { socket } = await openClient();
    expect(() => socket.simulateClose()).not.toThrow();
  });
});

describe('incoming messages', () => {
  test('parses JSON and passes the object to onMessage', async () => {
    const { client, socket } = await openClient();
    client.onMessage = jest.fn();
    socket.simulateMessage(JSON.stringify({ type: 'offer', sdp: 'v=0' }));
    expect(client.onMessage).toHaveBeenCalledWith({ type: 'offer', sdp: 'v=0' });
  });

  test('uses a handler assigned after connect()', async () => {
    const { client, socket } = await openClient();
    const late = jest.fn();
    client.onMessage = late;
    socket.simulateMessage('{"type":"answer"}');
    expect(late).toHaveBeenCalledWith({ type: 'answer' });
  });

  test('default onMessage does not throw', async () => {
    const { socket } = await openClient();
    expect(() => socket.simulateMessage('{"type":"ping"}')).not.toThrow();
  });

  test('invalid JSON is ignored and logged', async () => {
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => { });
    const { client, socket } = await openClient();
    client.onMessage = jest.fn();

    socket.simulateMessage('not json {');

    expect(client.onMessage).not.toHaveBeenCalled();
    expect(warn).toHaveBeenCalledWith('Ignored invalid signaling message', expect.any(SyntaxError));
  });

  test('an error thrown by onMessage is caught and logged', async () => {
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => { });
    const { client, socket } = await openClient();
    client.onMessage = () => {
      throw new Error('boom');
    };

    expect(() => socket.simulateMessage('{"type":"x"}')).not.toThrow();
    expect(warn).toHaveBeenCalledWith('Ignored invalid signaling message', expect.any(Error));
  });
});

describe('send()', () => {
  test('sends the message as JSON when the socket is open', async () => {
    const { client, socket } = await openClient();
    client.send({ type: 'join', room: 'abc' });
    expect(socket.send).toHaveBeenCalledWith('{"type":"join","room":"abc"}');
  });

  test('does nothing before connect() (no socket)', () => {
    const client = new SignalingClient('ws://proxy');
    expect(() => client.send({ type: 'join' })).not.toThrow();
  });

  test('does nothing while the socket is still connecting', () => {
    const client = new SignalingClient('ws://proxy');
    client.connect();
    client.send({ type: 'join' });
    expect(lastSocket().send).not.toHaveBeenCalled();
  });

  test('does nothing after the socket has closed', async () => {
    const { client, socket } = await openClient();
    socket.simulateClose();
    client.send({ type: 'join' });
    expect(socket.send).not.toHaveBeenCalled();
  });
});

describe('close()', () => {
  test('closes the socket and clears it', async () => {
    const { client, socket } = await openClient();
    client.close();
    expect(socket.close).toHaveBeenCalledTimes(1);
    expect(client.ws).toBeNull();
  });

  test('is safe before connect()', () => {
    const client = new SignalingClient('ws://proxy');
    expect(() => client.close()).not.toThrow();
    expect(client.ws).toBeNull();
  });

  test('is safe to call twice', async () => {
    const { client, socket } = await openClient();
    client.close();
    client.close();
    expect(socket.close).toHaveBeenCalledTimes(1);
  });

  test('send() is a no-op after close()', async () => {
    const { client, socket } = await openClient();
    client.close();
    client.send({ type: 'join' });
    expect(socket.send).not.toHaveBeenCalled();
  });
});