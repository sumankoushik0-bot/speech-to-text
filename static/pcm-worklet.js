// AudioWorklet: converts microphone audio to 16 kHz mono 16-bit PCM
// and posts ~100 ms chunks (1600 samples) to the main thread.
class PCMWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000; // sampleRate is a global inside AudioWorkletGlobalScope
    this.carry = 0;
    this.chunk = new Int16Array(1600);
    this.pos = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;

    // Simple decimation with averaging (good enough for speech)
    let i = this.carry;
    for (; i < channel.length; i += this.ratio) {
      const start = Math.floor(i);
      const end = Math.min(channel.length, Math.floor(i + this.ratio));
      let sum = 0, n = 0;
      for (let j = start; j < Math.max(end, start + 1); j++) { sum += channel[j]; n++; }
      const s = Math.max(-1, Math.min(1, sum / n));
      this.chunk[this.pos++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (this.pos === this.chunk.length) {
        this.port.postMessage(this.chunk.buffer.slice(0));
        this.pos = 0;
      }
    }
    this.carry = i - channel.length;
    return true;
  }
}

registerProcessor("pcm-worklet", PCMWorklet);
