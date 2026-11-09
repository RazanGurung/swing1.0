// Bounded CDP requests; disconnects reject pending work instead of hanging a gate.
export class CdpSession {
  constructor(socket, timeoutMs = 30000) {
    this.socket = socket;
    this.timeoutMs = timeoutMs;
    this.sequence = 0;
    this.pending = new Map();
    this.waiters = new Set();
    this.listeners = new Map();
    socket.addEventListener('message', event => {
      const message = JSON.parse(String(event.data));
      if (message.id) {
        const request = this.pending.get(message.id);
        if (!request) return;
        clearTimeout(request.timer); this.pending.delete(message.id);
        if (message.error) request.reject(Object.assign(Error(`${request.method}: ${message.error.message}`), { code: message.error.code }));
        else request.resolve(message.result || {});
      } else {
        for (const listener of this.listeners.get(message.method) || []) listener(message.params || {});
      }
    });
    const disconnect = () => {
      for (const request of this.pending.values()) {
        clearTimeout(request.timer); request.reject(Error(`CDP disconnected during ${request.method}`));
      }
      this.pending.clear();
      for (const waiter of this.waiters) {
        clearTimeout(waiter.timer); waiter.unsubscribe(); waiter.reject(Error('CDP disconnected while waiting for an event'));
      }
      this.waiters.clear();
    };
    socket.addEventListener('close', disconnect);
    socket.addEventListener('error', disconnect);
  }
  on(method, listener) {
    if (!this.listeners.has(method)) this.listeners.set(method, new Set());
    this.listeners.get(method).add(listener);
    return () => this.listeners.get(method)?.delete(listener);
  }
  call(method, params = {}) {
    if (this.socket.readyState !== 1) return Promise.reject(Error(`CDP disconnected before ${method}`));
    const id = ++this.sequence;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { this.pending.delete(id); reject(Error(`CDP ${method} timed out`)); }, this.timeoutMs);
      this.pending.set(id, { method, resolve, reject, timer });
      try { this.socket.send(JSON.stringify({ id, method, params })); }
      catch (error) { clearTimeout(timer); this.pending.delete(id); reject(error); }
    });
  }
  event(method, timeoutMs = this.timeoutMs) {
    return new Promise((resolve, reject) => {
      if (this.socket.readyState !== 1) { reject(Error('CDP disconnected before event wait')); return; }
      const waiter = { reject };
      waiter.unsubscribe = this.on(method, params => { clearTimeout(waiter.timer); waiter.unsubscribe(); this.waiters.delete(waiter); resolve(params); });
      waiter.timer = setTimeout(() => { waiter.unsubscribe(); this.waiters.delete(waiter); reject(Error(`CDP event ${method} timed out`)); }, timeoutMs);
      this.waiters.add(waiter);
    });
  }
  async evaluate(expression) {
    const result = await this.call('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (result.exceptionDetails) throw Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
    return result.result?.value;
  }
  close() { this.socket.close(); }
  static async connect(url, timeoutMs = 30000) {
    const socket = new WebSocket(url);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => { socket.close(); reject(Error('CDP connect timed out')); }, 10000);
      socket.addEventListener('open', () => { clearTimeout(timer); resolve(); }, { once: true });
      socket.addEventListener('error', () => { clearTimeout(timer); reject(Error('CDP connect failed')); }, { once: true });
    });
    return new CdpSession(socket, timeoutMs);
  }
}
