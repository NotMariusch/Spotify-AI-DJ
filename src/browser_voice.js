/* Browser capture only. No audio storage; uploads contain at most 30 seconds. */
class DJBrowserVoice {
  constructor({state, message, result}) {
    this.onState = state;
    this.message = message;
    this.result = result;
    this.run = null;
  }
  supported() {
    return window.isSecureContext && navigator.mediaDevices?.getUserMedia && window.MediaRecorder
      && (window.AudioContext || window.webkitAudioContext) && (window.OfflineAudioContext || window.webkitOfflineAudioContext);
  }
  cleanup(run) {
    clearTimeout(run.timer);
    run.stream?.getTracks().forEach(track => track.stop());
    if (run.recorder?.state === 'recording') run.recorder.stop();
    run.controller?.abort();
    if (run.context) run.context.close().catch(() => {});
  }
  cancel(message = 'Recording cancelled.') {
    const run = this.run;
    this.run = null;
    if (run) this.cleanup(run);
    this.onState('idle');
    this.message(message);
  }
  async toggle(language) {
    if (this.run?.phase === 'recording') {
      clearTimeout(this.run.timer);
      this.run.phase = 'processing';
      this.onState('processing');
      this.message('Transcribing…');
      this.run.recorder.stop();
      return;
    }
    if (this.run) { this.cancel(); return; }
    if (!this.supported()) {
      this.message('Microphone unavailable. Open the HTTPS dashboard in Safari, or use keyboard dictation.');
      return;
    }
    const run = {phase: 'permission', chunks: [], language};
    this.run = run;
    this.onState('permission');
    this.message('Allow microphone access. Tap Cancel to stop.');
    try {
      const Audio = window.AudioContext || window.webkitAudioContext;
      run.context = new Audio();
      run.context.resume().catch(() => {});
      run.timer = setTimeout(() => { if (this.run === run) this.cancel('Microphone request timed out. Try again.'); }, 20000);
      const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: true}, video: false});
      if (this.run !== run) { stream.getTracks().forEach(track => track.stop()); return; }
      clearTimeout(run.timer);
      run.stream = stream;
      const mimeType = ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm']
        .find(type => MediaRecorder.isTypeSupported(type));
      run.recorder = new MediaRecorder(stream, mimeType ? {mimeType} : {});
      run.recorder.ondataavailable = event => { if (event.data.size) run.chunks.push(event.data); };
      run.recorder.onerror = () => { if (this.run === run) this.cancel('Recording failed. Please try again.'); };
      run.recorder.onstop = () => { if (this.run === run) this.finish(run); };
      run.recorder.start();
      run.phase = 'recording';
      this.onState('recording');
      this.message('Listening · tap Stop when finished · maximum 30 seconds');
      run.timer = setTimeout(() => { if (this.run === run) this.toggle(language); }, 30000);
    } catch (error) {
      if (this.run === run) this.cancel(error.name === 'NotAllowedError'
        ? 'Microphone access denied. Allow it in your browser settings.'
        : 'Microphone unavailable. Check permissions and try Safari.');
    }
  }
  async finish(run) {
    run.stream?.getTracks().forEach(track => track.stop());
    run.phase = 'processing';
    this.onState('processing');
    this.message('Transcribing…');
    clearTimeout(run.timer);
    run.timer = setTimeout(() => { if (this.run === run) this.cancel('Speech recognition timed out. Please try again.'); }, 25000);
    try {
      const blob = new Blob(run.chunks, {type: run.recorder.mimeType});
      run.chunks = [];
      if (!blob.size || blob.size > 8 * 1024 * 1024) throw new Error('Invalid recording. Please try again.');
      const decoded = await run.context.decodeAudioData(await blob.arrayBuffer());
      if (this.run !== run) return;
      const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      const offline = new Offline(1, Math.min(480000, Math.floor(decoded.duration * 16000)), 16000);
      const source = offline.createBufferSource();
      source.buffer = decoded;
      source.connect(offline.destination);
      source.start();
      const mono = await offline.startRendering();
      if (this.run !== run) return;
      run.controller = new AbortController();
      const response = await fetch('/voice_transcribe?lang=' + encodeURIComponent(run.language), {
        method: 'POST', headers: {'Content-Type': 'audio/wav'},
        body: DJBrowserVoice.wav(mono.getChannelData(0)), signal: run.controller.signal});
      const data = await response.json();
      if (this.run !== run) return;
      if (!response.ok) throw new Error(data.error || 'Speech recognition failed.');
      if (typeof data.text !== 'string' || !data.text.trim()) throw new Error('No speech understood. Please try again.');
      this.result(data.text);
      this.cancel('Text ready · review it and tap Send.');
    } catch (error) {
      if (this.run === run) this.cancel(error.message || 'Speech recognition failed. Please try again.');
    }
  }
  static wav(samples) {
    const length = Math.min(samples.length, 480000);
    const buffer = new ArrayBuffer(44 + length * 2), view = new DataView(buffer);
    const text = (offset, value) => [...value].forEach((char, i) => view.setUint8(offset + i, char.charCodeAt(0)));
    text(0, 'RIFF'); view.setUint32(4, 36 + length * 2, true); text(8, 'WAVE');
    text(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
    view.setUint16(22, 1, true); view.setUint32(24, 16000, true); view.setUint32(28, 32000, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true); text(36, 'data');
    view.setUint32(40, length * 2, true);
    for (let i = 0; i < length; i++) {
      const value = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(44 + i * 2, value * (value < 0 ? 32768 : 32767), true);
    }
    return buffer;
  }
}
if (typeof module !== 'undefined') module.exports = DJBrowserVoice;
