import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isIOSDevice } from '../src/lib/device.ts';
for (const [name, platform, ua, touch, expected] of [
  ['Telegram iOS', 'ios', '', 0, true],
  ['iPhone', '', 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)', 5, true],
  ['iPad', '', 'Mozilla/5.0 (iPad; CPU OS 18_0)', 5, true],
  ['iPad desktop mode', 'weba', 'Mozilla/5.0 (Macintosh; Intel Mac OS X)', 5, true],
  ['Android', 'android', 'Mozilla/5.0 (Linux; Android 16)', 5, false],
  ['Mac desktop', 'macos', 'Mozilla/5.0 (Macintosh; Intel Mac OS X)', 0, false],
  ['Windows desktop', 'tdesktop', 'Mozilla/5.0 (Windows NT 10.0)', 0, false],
  ['Windows touchscreen', 'weba', 'Mozilla/5.0 (Windows NT 10.0)', 5, false],
]) test(name, () => assert.equal(isIOSDevice(platform, ua, touch), expected));
