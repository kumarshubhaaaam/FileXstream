import { test } from 'node:test';
import assert from 'node:assert/strict';
import { tg } from '../src/lib/tg.ts';

function setup() {
  const events = new Map();
  const calls = [];
  const back = { onClick: f => calls.push(['on', f]), offClick: f => calls.push(['off', f]), show: () => calls.push(['show']), hide: () => calls.push(['hide']) };
  const w = { BackButton: back, isFullscreen: false, isVersionAtLeast: () => true,
    onEvent: (n, f) => events.set(n, f), offEvent: (n, f) => { if (events.get(n) === f) events.delete(n); },
    requestFullscreen: () => { calls.push(['tg-full']); w.isFullscreen = true; },
    exitFullscreen: () => { calls.push(['tg-exit']); w.isFullscreen = false; } };
  globalThis.window = { Telegram: { WebApp: w } };
  globalThis.document = Object.assign(new EventTarget(), { fullscreenElement: null, exitFullscreen: async () => { document.fullscreenElement = null; calls.push(['dom-exit']); } });
  return { w, events, calls };
}

test('Back hides without an existing handler and restores navigation', () => {
  const { calls } = setup(); const fn = () => {};
  tg.onBack(null); tg.onBack(fn); tg.onBack(null); tg.onBack(fn);
  assert.deepEqual(calls, [['hide'], ['on',fn], ['show'], ['off',fn], ['hide'], ['on',fn], ['show']]);
});
test('browser fullscreen preferred without simultaneous Telegram request', async () => {
  const { calls } = setup(); const el = { requestFullscreen: async () => { document.fullscreenElement = el; calls.push(['dom-full']); } };
  await tg.enterFullscreen(el); assert.equal(tg.isFullscreen, true); await tg.exitFullscreen(); assert.equal(tg.isFullscreen, false);
  assert.deepEqual(calls, [['dom-full'], ['dom-exit']]);
});
test('Telegram fullscreen fallback and exit', async () => {
  const { calls } = setup(); await tg.enterFullscreen({ requestFullscreen: async () => { throw Error('unsupported'); } });
  assert.equal(tg.isFullscreen, true); await tg.exitFullscreen(); assert.equal(tg.isFullscreen, false);
  assert.deepEqual(calls, [['tg-full'], ['tg-exit']]);
});
test('native and browser fullscreen events subscribe and clean up', () => {
  const { events } = setup(); let count = 0; const off = tg.onFullscreenChange(() => count++);
  events.get('fullscreenChanged')(); events.get('fullscreenFailed')(); document.dispatchEvent(new Event('fullscreenchange')); document.dispatchEvent(new Event('webkitfullscreenchange'));
  assert.equal(count, 4); off(); assert.equal(events.size, 0); document.dispatchEvent(new Event('fullscreenchange')); assert.equal(count, 4);
});
