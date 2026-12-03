const test = require('node:test');
const assert = require('node:assert/strict');
const Voice = require('../src/browser_voice.js');

function client() {
  const states = [], messages = [], results = [];
  const voice = new Voice({state: x => states.push(x), message: x => messages.push(x), result: x => results.push(x)});
  return {voice, states, messages, results};
}
function setup(getUserMedia) {
  global.window = {isSecureContext: true, MediaRecorder: function(){}, AudioContext: class {
    resume() {return Promise.resolve();} close() {return Promise.resolve();}
  }, OfflineAudioContext: function(){}};
  Object.defineProperty(global, 'navigator', {configurable: true, value: {mediaDevices: {getUserMedia}}});
}
test('WAV has the server format, clamps samples and limits duration', () => {
  const view = new DataView(Voice.wav(new Float32Array([-2, 0, 2])));
  assert.equal(view.getUint32(24, true), 16000);
  assert.equal(view.getUint16(22, true), 1);
  assert.equal(view.getUint16(34, true), 16);
  assert.equal(view.getInt16(44, true), -32768);
  assert.equal(view.getInt16(48, true), 32767);
  assert.equal(Voice.wav(new Float32Array(500000)).byteLength, 960044);
});
test('cancellation while permission pending stops a late microphone stream', async () => {
  let resolve, stopped = 0;
  setup(() => new Promise(r => {resolve = r;}));
  const {voice, results} = client();
  const pending = voice.toggle('de-DE');
  voice.cancel();
  resolve({getTracks: () => [{stop: () => stopped++}]});
  await pending;
  assert.equal(stopped, 1);
  assert.equal(voice.run, null);
  assert.deepEqual(results, []);
});
test('permission denial returns to idle without sending a request', async () => {
  setup(async () => {throw Object.assign(new Error(), {name: 'NotAllowedError'});});
  const {voice, states, messages, results} = client();
  await voice.toggle('de-DE');
  assert.equal(states.at(-1), 'idle');
  assert.match(messages.at(-1), /denied/);
  assert.deepEqual(results, []);
});
test('processing cancellation aborts upload and releases microphone', () => {
  const {voice} = client();
  let stops = 0, aborts = 0;
  voice.run = {stream: {getTracks: () => [{stop: () => stops++}]}, controller: {abort: () => aborts++}};
  voice.cancel();
  assert.equal(stops, 1);
  assert.equal(aborts, 1);
  assert.equal(voice.run, null);
});
test('recorded audio becomes a transcript draft and releases resources', async () => {
  setup(async () => {});
  window.OfflineAudioContext = class {
    createBufferSource() {return {connect() {}, start() {}};}
    startRendering() {return Promise.resolve({getChannelData: () => new Float32Array(16000)});}
  };
  let uploaded, closed = 0, stopped = 0;
  global.fetch = async (url, options) => {
    uploaded = {url, options};
    return {ok: true, json: async () => ({text: 'play Fairy'})};
  };
  const {voice, results, states} = client();
  const run = {chunks: [new Blob(['audio'])], recorder: {mimeType: 'audio/mp4'}, language: 'en-US',
    stream: {getTracks: () => [{stop: () => stopped++}]}, context: {
      decodeAudioData: async () => ({duration: 1}), close: async () => {closed++;}
    }};
  voice.run = run;
  await voice.finish(run);
  assert.equal(uploaded.url, '/voice_transcribe?lang=en-US');
  assert.equal(uploaded.options.headers['Content-Type'], 'audio/wav');
  assert.equal(uploaded.options.body.byteLength, 32044);
  assert.deepEqual(results, ['play Fairy']);
  assert.equal(voice.run, null);
  assert.equal(states.at(-1), 'idle');
  assert.equal(closed, 1);
  assert.ok(stopped > 0);
});
test('a late transcription response cannot restore a cancelled draft', async () => {
  let resolve;
  global.fetch = () => new Promise(r => {resolve = r;});
  const {voice, results} = client();
  const run = {chunks: [new Blob(['audio'])], recorder: {mimeType: 'audio/mp4'}, language: 'de-DE',
    context: {decodeAudioData: async () => ({duration: 1}), close: async () => {}}};
  voice.run = run;
  const pending = voice.finish(run);
  while (!resolve) await new Promise(r => setImmediate(r));
  voice.cancel();
  resolve({ok: true, json: async () => ({text: 'stale request'})});
  await pending;
  assert.deepEqual(results, []);
});
