const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('src/dj_dashboard.html', 'utf8');
const source = html.slice(html.indexOf('  function setupMobileLayout()'), html.indexOf('  let browserRecording'));
function fixture() {
  const nodes = new Map(), events = {}, timers = [];
  const get = key => {
    if (!nodes.has(key)) nodes.set(key, {
      key, handlers: {}, parent: 'desktop',
      before(slot) { slot.home = this.key; },
      after(node) { node.parent = this.home; },
      append(node) { node.parent = this.key; },
      addEventListener(name, fn) { this.handlers[name] = fn; },
      blur() { this.blurred = true; }, close() { this.closed = true; },
    });
    return nodes.get(key);
  };
  const media = {matches: true, addEventListener(_, fn) { this.change = fn; }};
  const classes = new Set();
  const doc = {querySelector: get, getElementById: get, createComment: () => get('slot'+nodes.size),
    querySelectorAll: selector => selector === 'footer .ban' ? [get('ban1'), get('ban2')] : [get('dialog')],
    addEventListener: (name, fn) => events[name] = fn,
    body: {classList: {add: name => classes.add(name), remove: name => classes.delete(name)}}};
  vm.runInNewContext(source, {window: {matchMedia: () => media}, document: doc, setTimeout: fn => timers.push(fn)});
  return {get, media, doc, events, timers, classes};
}
test('mobile menus preserve the same controls and restore desktop positions', () => {
  const {get,media} = fixture();
  assert.equal(get('footer .quit').parent, 'mobile-action-buttons');
  assert.equal(get('.ai-costs').parent, 'mobile-costs');
  assert.equal(get('#voice-language').parent, 'mobile-voice');
  assert.equal(get('#btn-playback').parent, 'mobile-playback');
  assert.equal(get('footer .mode-group').parent, 'desktop');
  media.matches = false; media.change();
  assert.equal(get('footer .quit').parent, 'footer .quit');
  assert.equal(get('.ai-costs').parent, '.ai-costs');
  assert.equal(get('#btn-playback').parent, '#btn-playback');
  assert.equal(get('dialog').closed, true);
  media.matches = true; media.change();
  assert.equal(get('footer .quit').parent, 'mobile-action-buttons');
});
test('touch clears only the tapped button focus, without clearing keyboard or text focus', () => {
  const {get,doc,events,timers} = fixture();
  const button = get('skip'); doc.activeElement = button;
  events.pointerup({pointerType:'mouse', target:{closest: () => button}});
  assert.equal(timers.length, 0);
  events.pointerup({pointerType:'touch', target:{closest: () => button}});
  timers.shift()(); assert.equal(button.blurred, true);
  button.blurred = false;
  events.pointerup({pointerType:'touch', target:{closest: () => button}});
  doc.activeElement = get('input'); timers.shift()();
  assert.equal(button.blurred, false);
});
test('chat editing collapses secondary chrome only on mobile', () => {
  const {get,media,classes,timers} = fixture();
  get('ai-input').handlers.focus(); assert.ok(classes.has('chat-editing'));
  get('ai-input').handlers.blur(); timers.shift()(); assert.ok(!classes.has('chat-editing'));
  media.matches = false; get('ai-input').handlers.focus(); assert.ok(!classes.has('chat-editing'));
});
