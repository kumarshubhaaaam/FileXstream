import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BRIDGE, playerOrigin, readEmbedEvent, sendEmbedCommand } from '../src/lib/embedBridge.ts';
const origin = 'https://player.example.com';
const source = {};
const event = data => ({ origin, source, data: { protocol: BRIDGE, ...data } });
test('HTTPS origin only', () => {
  assert.equal(playerOrigin(`${origin}/movie`), origin);
  assert.equal(playerOrigin('http://player.example.com/movie'), null);
  assert.equal(playerOrigin('https://u:p@player.example.com'), null);
  assert.equal(playerOrigin('bad'), null);
});
test('readiness from exact frame', () => {
  assert.deepEqual(readEmbedEvent(event({type:'ready'}), origin, source), {type:'ready'});
  assert.equal(readEmbedEvent(event({type:'ready'}), origin, {}), null);
  assert.equal(readEmbedEvent(event({type:'ready'}), 'https://other.example.com', source), null);
  assert.equal(readEmbedEvent(event({type:'ready', protocol:'other'}), origin, source), null);
});
test('finite bounded progress', () => {
  assert.deepEqual(readEmbedEvent(event({type:'progress',position:25,duration:100}),origin,source), {type:'progress',position:25,duration:100});
  for (const position of [NaN, Infinity, -1, 102, '25']) assert.equal(readEmbedEvent(event({type:'progress',position,duration:100}),origin,source),null);
  for (const duration of [0, -1, Infinity, 700000]) assert.equal(readEmbedEvent(event({type:'progress',position:1,duration}),origin,source),null);
});
test('ended requires near end', () => {
  assert.equal(readEmbedEvent(event({type:'ended',position:20,duration:100}),origin,source),null);
  assert.equal(readEmbedEvent(event({type:'ended',position:100,duration:100}),origin,source).type,'ended');
});
test('command targets exact origin, never wildcard', () => {
  let sent; const target = {postMessage:(...args)=>sent=args};
  sendEmbedCommand(target,origin,{action:'seek',time:15});
  assert.deepEqual(sent,[{protocol:BRIDGE,action:'seek',time:15},origin]);
  sent = null; sendEmbedCommand(target,null,{action:'play'}); assert.equal(sent,null);
});
