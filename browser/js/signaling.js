/* Signaling client: JSON messages over a WebSocket to the Video Proxy.
   It only sets up the WebRTC connection and never carries video.
   Messages: browser -> proxy {type:"offer", sdp}; proxy -> browser {type:"answer", sdp}
   and {type:"stream-ended", reason}. */

class SignalingClient {
  /* WebSocketImpl can be replaced in tests with a mock. */
  constructor(url, WebSocketImpl) {
    this.url = url;
    this.WebSocketImpl = WebSocketImpl || WebSocket;
    this.ws = null;
    this.onMessage = () => { };   // (message object)
    this.onClose = () => { };     // (code, reason), when the socket closes by itself
  }

  /* Resolves when the socket is open, rejects if the proxy cannot be reached. */
  connect() {
    return new Promise((resolve, reject) => {
      let opened = false;
      const ws = new this.WebSocketImpl(this.url);
      this.ws = ws;
      ws.onopen = () => { opened = true; resolve(); };
      ws.onerror = () => { if (!opened) reject(new Error('Could not reach the streaming server.')); };
      ws.onclose = (event) => {
        if (!opened) reject(new Error('Could not reach the streaming server.'));
        else this.onClose(event.code, event.reason);
      };
      ws.onmessage = (event) => {
        try {
          this.onMessage(JSON.parse(event.data));
        } catch (err) {
          console.warn('Ignored invalid signaling message', err);
        }
      };
    });
  }

  send(message) {
    if (!this.ws || this.ws.readyState !== 1) return false;   // 1 = OPEN
    this.ws.send(JSON.stringify(message));
    return true;
  }

  /* Closing on purpose: onClose is not called. */
  close() {
    this.onClose = () => { };
    if (this.ws) this.ws.close();
    this.ws = null;
  }
}

if (typeof module !== 'undefined' && module.exports) module.exports = SignalingClient;
