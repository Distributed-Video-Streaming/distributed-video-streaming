/* WebRTC client: receive-only video + audio.
   The protocol has no separate ICE messages, so the offer is sent only after
   ICE gathering has finished (the candidates are inside the SDP). */

class WebRTCClient {
  /* handlers: { onStream(stream), onState(state) }
     options (for tests): { RTCPeerConnection, MediaStream, iceTimeoutMs } */
  constructor(signaling, handlers, options = {}) {
    this.signaling = signaling;
    this.handlers = handlers;
    this.PC = options.RTCPeerConnection || RTCPeerConnection;
    this.MS = options.MediaStream || MediaStream;
    this.iceTimeoutMs = options.iceTimeoutMs === undefined ? 3000 : options.iceTimeoutMs;
    this.pc = null;
  }

  async start() {
    const pc = new this.PC();   // no STUN/TURN: fine on a local network
    this.pc = pc;
    const stream = new this.MS();   // one stream for the video and the audio track

    pc.addTransceiver('video', { direction: 'recvonly' });
    pc.addTransceiver('audio', { direction: 'recvonly' });
    pc.ontrack = (event) => {
      stream.addTrack(event.track);
      this.handlers.onStream(stream);
    };
    pc.onconnectionstatechange = () => this.handlers.onState(pc.connectionState);

    await pc.setLocalDescription(await pc.createOffer());
    await this._iceGatheringDone(pc);
    if (this.pc !== pc) return;   // closed while gathering
    this.signaling.send({ type: 'offer', sdp: pc.localDescription.sdp });
  }

  async handleAnswer(sdp) {
    if (this.pc) await this.pc.setRemoteDescription({ type: 'answer', sdp });
  }

  _iceGatheringDone(pc) {
    return new Promise((resolve) => {
      if (pc.iceGatheringState === 'complete') return resolve();
      const timer = setTimeout(resolve, this.iceTimeoutMs);
      pc.onicegatheringstatechange = () => {
        if (pc.iceGatheringState === 'complete') { clearTimeout(timer); resolve(); }
      };
    });
  }

  close() {
    if (this.pc) this.pc.close();
    this.pc = null;
  }
}

if (typeof module !== 'undefined' && module.exports) module.exports = WebRTCClient;
