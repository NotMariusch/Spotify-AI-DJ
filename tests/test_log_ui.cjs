const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(require('node:path').join(__dirname, '../src/dj_dashboard.html'), 'utf8');
const code = html.slice(html.indexOf('  function appendLines('), html.indexOf('  function classifyVoice('));

test('history renders titles as text, validates links and sends only the entry ID', () => {
  const node = () => ({children: [], append(...items) {this.children.push(...items);},
    replaceChildren() {this.children = [];}, close() {this.closed = true;}});
  const list = node(), dialog = node(), sent = [];
  const context = vm.createContext({document: {getElementById: id => id === 'history-list' ? list : dialog,
    createElement: node}, djRunning: true, socket: {connected: true}, sendCmd: cmd => sent.push(cmd)});
  vm.runInContext(html.slice(html.indexOf('  function renderHistory('), html.indexOf('  let discoverySaving')), context);
  const track = {id: 'a'.repeat(32), track_id: 'b'.repeat(22), artist: '<script>', title: '<img>', time: '2026-12-02T12:00:00Z'};
  context.renderHistory([track, {...track, track_id: 'javascript:alert(1)'}]);
  assert.equal(list.children.length, 1);
  const [title, time, actions] = list.children[0].children;
  assert.equal(title.textContent, '<script> — <img>');
  assert.equal(actions.children[1].href, 'https://open.spotify.com/track/' + 'b'.repeat(22));
  actions.children[0].onclick();
  assert.deepEqual(sent, ['history-play:' + 'a'.repeat(32)]);
  assert.equal(dialog.closed, true);
  context.djRunning = false;
  context.renderHistory([track]);
  assert.equal(list.children[0].children[2].children[0].disabled, true);
});

test('discovery slider saves once on change and reports failure without a DJ command', async () => {
  const elements = Object.fromEntries(['discovery-slider', 'discovery-status', 'discovery-label'].map(id =>
    [id, {disabled: false, textContent: '', setAttribute(name, value) { this[name] = value; }, blur() { this.blurred = true; }}]));
  const calls = [];
  const context = vm.createContext({document: {getElementById: id => elements[id]},
    fetch: async (url, options) => { calls.push([url, JSON.parse(options.body)]); return {ok: true, json: async () => ({discovery_level: 2})}; }});
  vm.runInContext(html.slice(html.indexOf('  let discoverySaving'), html.indexOf('  function sendCmd(')), context);
  context.previewDiscovery('2');
  assert.equal(elements['discovery-label'].textContent, 'Adventurous');
  assert.equal(elements['discovery-slider']['aria-valuetext'], 'Adventurous');
  await context.saveDiscovery('2');
  assert.deepEqual(calls, [['/discovery_level', {level: 2}]]);
  assert.match(elements['discovery-status'].textContent, /Saved/);
  context.fetch = async () => { throw new Error('Offline'); };
  await context.saveDiscovery('0');
  assert.equal(elements['discovery-status'].textContent, 'Offline');
  assert.equal(elements['discovery-slider'].disabled, false);
  assert.equal(elements['discovery-slider'].blurred, true);
});

test('English UI status and local SVG icon preserve German log content', () => {
  const context = vm.createContext({});
  vm.runInContext(html.slice(html.indexOf('  function dashboardStatus('), html.indexOf('  function renderProgress(')), context);
  assert.equal(context.dashboardStatus('DJ aktiv'), 'DJ active');
  assert.equal(context.dashboardStatus('Pausiert; auf Fortsetzen in Spotify warten'), 'Paused · resume in Spotify');
  assert.match(context.dashboardStatus('AI wartet auf deine Antwort: Welchen Song?'), /Your input is needed/);
  assert.match(context.dashboardStatus('Spotify Rate-Limit (HTTP 429): 30s warten'), /wait 30s/);
  assert.ok(html.includes('<html lang="en">'));
  const icon = html.match(/rel="icon" type="image\/svg\+xml" href="data:image\/svg\+xml,([^"]+)"/);
  assert.ok(icon);
  assert.match(decodeURIComponent(icon[1]), /viewBox="0 0 64 64"/);
  const { context: c, entries } = setup();
  c.appendLines('dj-log', ['Wir hören jetzt deine Favoriten.'], c.classifyDJ);
  assert.equal(entries[0].textContent, 'Wir hören jetzt deine Favoriten.');
});

function setup() {
  const entries = [];
  const classes = new Set();
  const log = { children: entries, scrollHeight: 100, clientHeight: 100, scrollTop: 0,
    appendChild: item => entries.push(item), removeChild: item => entries.splice(entries.indexOf(item), 1),
    get firstChild() { return entries[0]; },
    classList: { toggle: (name, enabled) => enabled ? classes.add(name) : classes.delete(name) } };
  const context = { MAX_LINES: 300, document: { getElementById: () => log, createElement: () => ({}) } };
  vm.createContext(context);
  vm.runInContext(code, context);
  return { context, entries, classes };
}

test('new Standard messages have distinct semantic colors', () => {
  const { context: c } = setup();
  for (const [line, expected] of [
    ['NF — HOPE', 'dj-pick'],
    ['--- Standard: Deine Favoriten ---', 'section block'],
    ['Standard: nächster Abschnitt vorbereitet — Entdeckungen: KSI (1 Titel).', 'ready'],
    ['Pausiert; auf Fortsetzen in Spotify warten', 'detail'],
    ['Spotify Wiedergabe pausiert', 'detail'],
    ['Pause nicht bestätigt, bitte Spotify prüfen', 'error'],
    ['AI-Katalogvorbereitung durch Rate-Limit pausiert; nach Wartezeit erneut starten', 'warning'],
    ['Spotify Rate-Limit (HTTP 429): 30s warten', 'warning'],
    ['Playback-Daten vorübergehend unbekannt', 'detail'],
    ['Playback-Daten fehlen; keine Bewertung und kein Neustart', 'detail'],
    ['Spotify Rate-Limit: Playback-Daten fehlen', 'warning'],
    ['Manueller oder unklarer Wechsel; DJ freigegeben bis zum nächsten DJ-Befehl', 'warning'],
    ['Standard: Blockplanung Kein passender Titel; vorhandener Mix läuft weiter.', 'warning'],
    ['Start nicht bestätigt nach 4 Prüfungen', 'error'],
    ['Startdiagnose: angefordert=Ado — 新時代; Spotify=Ado — New Genesis', 'error'],
  ]) assert.equal(c.classifyDJ(line), expected, line);
});

test('routine detail remains available and does not obscure songs', () => {
  const { context: c } = setup();
  for (const line of ['--- Neuer Song ---', 'Standard DJ -> NF', 'Track near end -- prepared DJ transition',
    'AI artist (found on Spotify): KSI', 'AI artist: no unambiguous matching profile — skipping',
    'Standard: KI plant den nächsten Musikabschnitt im Hintergrund.',
    'AI: Persönlicher DJ: nächster Musikblock angefragt; Netzwerk-Zeitlimit 60s.',
    'Your application has reached a rate/request limit. Retry will occur after: 0 s', 'Max Retries reached']) {
    assert.equal(c.classifyDJ(line), 'detail', line);
  }
});

test('details toggle preserves raw lines and section formatting; text remains inert', () => {
  const { context: c, entries, classes } = setup();
  const raw = 'AI artist (known): <img src=x onerror=alert(1)>';
  c.appendLines('dj-log', ['--- Standard: Deine Favoriten ---', raw, 'NF — HOPE'], c.classifyDJ);
  assert.equal(entries[0].textContent, 'Standard: Deine Favoriten');
  assert.equal(entries[1].textContent, raw);
  assert.equal(entries[1].innerHTML, undefined);
  assert.equal(entries[2].className, 'log-line dj-pick');
  c.toggleLogDetails(true);
  assert.ok(classes.has('show-details'));
  c.toggleLogDetails(false);
  assert.equal(classes.size, 0);
  assert.equal(entries.length, 3);
  assert.ok(html.includes('#dj-log:not(.show-details) .detail { display: none; }'));
});

test('cost display shows USD and flags unknown charges instead of pretending zero', () => {
  const elements = {};
  const context = { document: { getElementById: id => elements[id] ||= {} } };
  vm.createContext(context);
  vm.runInContext(code, context);
  context.renderCosts({ available: true, active: true, session_usd: .0105, total_usd: .1234, unknown: 0 });
  assert.equal(elements['cost-session'].textContent, '0.01 USD');
  assert.equal(elements['cost-total'].textContent, '0.12 USD');
  context.renderCosts({ available: true, active: true, session_usd: .001, total_usd: .001, remaining_usd: 23.4999, unknown: 0 });
  assert.equal(elements['cost-session'].textContent, '0.00 USD');
  assert.equal(elements['cost-remaining'].textContent, '23.50 USD');
  context.renderCosts({ available: true, active: true, remaining_usd: -.014, unknown: 0 });
  assert.equal(elements['cost-remaining'].textContent, '-0.01 USD');
  context.renderCosts({ available: true, active: true, session_usd: .01, total_usd: .12, unknown: 2 });
  assert.match(elements['cost-note'].textContent, /Incomplete.*2/);
  context.renderCosts({ available: false });
  assert.equal(elements['cost-total'].textContent, '—');
  context.renderCosts({ available: true, active: false });
  assert.match(elements['cost-note'].textContent, /DJ restart/);
});
