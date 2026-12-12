/* Settings. The signaling address is the same host and port the page was loaded
   from (the Proxy serves browser/ and the WebSocket on one port): ws://host/ws */

const CONFIG = (() => {
  const loc = typeof location !== 'undefined' ? location : { protocol: 'http:', host: '' };
  const scheme = loc.protocol === 'https:' ? 'wss://' : 'ws://';
  return {
    SIGNALING_URL: scheme + (loc.host || 'localhost:8080') + '/ws',
    CONNECT_TIMEOUT_MS: 15000,     // give up if WebRTC is not connected after this long
    ICE_GATHER_TIMEOUT_MS: 3000    // send the offer anyway if ICE gathering takes longer
  };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = CONFIG;
