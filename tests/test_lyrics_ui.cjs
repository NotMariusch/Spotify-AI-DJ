const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const html = fs.readFileSync(require('node:path').join(__dirname, '../src/dj_dashboard.html'), 'utf8');
const model = html.match(/\/\/ Lyrics model:[\s\S]*?\/\/ End lyrics model\./)[0];
const api = vm.createContext({});
vm.runInContext(model, api);
const lines = [{time_ms: 10000, text: 'First test line'}, {time_ms: 20000, text: ''},
  {time_ms: 30000, text: 'Next test line'}, {time_ms: 40000, text: 'Final test line'}];

test('three lyric lines follow timestamp boundaries and instrumental gaps', () => {
  assert.equal(api.lyricWindow(lines, 9999).current, '♪');
  assert.equal(api.lyricWindow(lines, 9999).next, 'First test line');
  assert.equal(api.lyricWindow(lines, 10000).current, 'First test line');
  const gap = api.lyricWindow(lines, 20000);
  assert.equal(gap.previous, 'First test line');
  assert.equal(gap.current, '♪');
  assert.equal(gap.next, 'Next test line');
  assert.equal(api.lyricWindow(lines, 40000).next, '');
});

function browser() {
  const nodes = new Map(), pending = [], handlers = {}, timers = [];
  let now = 0;
  const node = id => {
    if (!nodes.has(id)) nodes.set(id, {style: {}, textContent: '', attributes: {},
      classList: {toggle() {}, add() {}, remove() {}}, addEventListener() {},
      setAttribute(k,v) {this.attributes[k] = v;}, removeAttribute(k) {delete this.attributes[k];}});
    return nodes.get(id);
  };
  const context = vm.createContext({
    DJBrowserVoice: require('../src/browser_voice.js'), window: {addEventListener() {}},
    document: {getElementById: node, addEventListener() {}, querySelectorAll: () => []},
    io: () => ({on: (name, fn) => handlers[name] = fn, emit() {}}),
    performance: {now: () => now}, setInterval: fn => timers.push(fn), AbortSignal,
    fetch: url => new Promise(resolve => pending.push({url, resolve})),
  });
  vm.runInContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], context);
  const sample = (uri, position, playing = false, sample_id = position) => ({
    playback_progress: {uri, track_name: 'Test Song', artist_name: 'Test Artist', album_name: 'Test Album',
      duration_ms: 120000, progress_ms: position, is_playing: playing, sample_id, age_ms: 0}});
  const answer = (request, uri) => request.resolve({ok: true, json: async () => ({uri, status: 'synced', lines})});
  return {node, pending, handlers, timers, sample, answer, setNow: value => now = value};
}
const flush = () => new Promise(resolve => setImmediate(resolve));

test('song changes ignore late replies; seeks, pauses and disconnects update highlights', async () => {
  const b = browser();
  b.handlers.state(b.sample('one', 10000));
  b.handlers.state(b.sample('two', 30000));
  b.answer(b.pending[0], 'one'); await flush();
  assert.equal(b.node('lyrics-lines').hidden, true);
  b.answer(b.pending[1], 'two'); await flush();
  assert.equal(b.node('lyric-current').textContent, 'Next test line');
  assert.equal(b.node('lyric-current').attributes['aria-current'], 'true');
  b.handlers.state(b.sample('two', 10000));
  assert.equal(b.node('lyric-current').textContent, 'First test line');
  b.setNow(100000); b.timers[0]();
  assert.equal(b.node('lyric-current').textContent, 'First test line'); // paused
  assert.equal(b.pending.length, 2); // repeated broadcasts do not refetch
  b.handlers.disconnect();
  assert.equal(b.node('lyrics-lines').hidden, true);
  assert.equal(b.node('lyric-current').attributes['aria-current'], undefined);
});

test('stale playback hides lyrics instead of singing through an outage', async () => {
  const b = browser();
  b.handlers.state(b.sample('one', 10000, true));
  b.answer(b.pending[0], 'one'); await flush();
  b.setNow(1000); b.timers[0]();
  assert.equal(b.node('lyrics-lines').hidden, false);
  b.setNow(20000); b.timers[0]();
  assert.equal(b.node('lyrics-lines').hidden, true);
});
