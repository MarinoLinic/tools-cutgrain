'use strict';

const {afterEach, beforeEach, test} = require('node:test');
const assert = require('node:assert/strict');
require('../desktop_web/live-layers.js');
const {render, pause, clear} = CutgrainLiveLayers;

class FakeNode {
  constructor(tagName) {
    this.tagName = tagName;
    this.style = {};
    this._src = '';
    this.srcWrites = 0;
    this.events = new Map();
    this.readyState = 0;
    this.duration = NaN;
    this.paused = true;
    this.times = [];
    this._time = 0;
    this.loads = 0;
    this.plays = 0;
  }
  get src() { return this._src; }
  set src(value) { this._src = value; this.srcWrites++; }
  get currentTime() { return this._time; }
  set currentTime(value) { this._time = value; this.times.push(value); }
  setAttribute() {}
  removeAttribute(name) { if (name === 'src') this._src = ''; }
  remove() { if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this),1); this.parent=null; }
  addEventListener(name, callback) {
    if (!this.events.has(name)) this.events.set(name,[]);
    this.events.get(name).push(callback);
  }
  emit(name) { for (const callback of this.events.get(name) || []) callback(); }
  load() { this.loads++; }
  pause() { this.paused = true; }
  play() {
    this.plays++;
    if (this.rejectPlay) return Promise.reject(new Error('Synthetic blocked playback'));
    this.paused = false;
    return Promise.resolve();
  }
}

let mount;
beforeEach(() => {
  mount = {
    children: [],
    insertBefore(node, before) {
      node.remove();
      const position = before ? this.children.indexOf(before) : this.children.length;
      this.children.splice(position, 0, node);
      node.parent = this;
    },
  };
  globalThis.$ = id => id === 'asset-preview' ? mount : null;
  globalThis.document = {createElement: tag => new FakeNode(tag)};
  globalThis.mediaURL = id => '/media?id=' + id;
  globalThis.canvas = {fps:30};
});
afterEach(() => {
  clear();
  delete globalThis.$;
  delete globalThis.document;
  delete globalThis.mediaURL;
  delete globalThis.canvas;
});

function sample(expected, actual) {
  assert.ok(Math.abs(expected - actual) < 0.003, String(actual) + ' differs from ' + String(expected));
}
function ready(node, duration) {
  node.duration = duration;
  node.readyState = 2;
  node.emit('loadedmetadata');
}
const settle = () => Promise.resolve();

test('keeps mixed layers in composition order, updates geometry, and reuses their resources', () => {
  const photo = {id:'photo', image:true, start:0, end:2, width:0.3, x:0.5, y:0.3, opacity:0.6};
  const video = {id:'video', video:true, start:0, end:2, width:0.2, fit:'cover'};
  render([photo,video],0.2);
  const [first, second] = mount.children;
  assert.equal(first.tagName,'img');
  assert.equal(second.tagName,'video');
  assert.equal(first.style.width,'30%');
  assert.equal(first.style.left,'35%');
  assert.equal(first.style.top,'30%');
  assert.equal(first.style.transform,'translateY(-30%)');
  assert.equal(first.style.opacity,'0.6');
  assert.equal(second.style.height,'100%');
  assert.equal(second.style.objectFit,'cover');
  assert.equal(second.muted,true);
  photo.opacity=0.4;
  render([video,photo],0.3);
  assert.deepEqual(mount.children,[second,first]);
  assert.equal(first.srcWrites,1);
  assert.equal(second.srcWrites,1);
  assert.equal(first.style.opacity,'0.4');
});

test('gates fractional timing on output frames and releases an expired video', () => {
  const video = {id:'source',video:true,start:0.234,end:0.501,source_start:0.4};
  render([video],7/30);
  assert.equal(mount.children.length,0);
  render([video],8/30);
  const first=mount.children[0];
  ready(first,1);
  sample(0.4,first.currentTime);
  render([video],15/30);
  sample(0.4+7/30,first.currentTime);
  render([video],16/30);
  assert.equal(mount.children.length,0);
  assert.equal(first.src,'');
  assert.equal(first.paused,true);
  assert.equal(first.loads,1);
  render([video],8/30);
  assert.notEqual(mount.children[0],first);
  clear();
  assert.equal(mount.children.length,0);
});

test('uses the source offset first and then loops from the start of the source', () => {
  const overlay = {id:'loop',video:true,start:0.5,end:3,source_start:0.75};
  render([overlay],0.5,false);
  const video=mount.children[0];
  ready(video,1);
  sample(0.75,video.currentTime);
  render([overlay],0.8,false);
  sample(0.05,video.currentTime);
  render([overlay],1.9,false);
  sample(0.15,video.currentTime);
  const seeks=video.times.length;
  render([overlay],1.9,false);
  assert.equal(video.times.length,seeks);
  assert.equal(video.srcWrites,1);
});

test('plays an active video silently, tolerates small drift, corrects large drift, and pauses', async () => {
  const overlay = {id:'loop',video:true,start:0,end:3,source_start:0.2};
  render([overlay],0.2,true);
  const video=mount.children[0];
  ready(video,1);
  await settle();
  assert.equal(video.paused,false);
  assert.equal(video.plays,1);
  video._time=0.416;
  const before=video.times.length;
  render([overlay],0.233,true);
  assert.equal(video.times.length,before);
  video._time=0.75;
  render([overlay],0.3,true);
  assert.ok(video.times.length>before);
  sample(0.5,video.currentTime);
  pause();
  assert.equal(video.paused,true);
  assert.equal(mount.children[0],video);
});

test('coalesces scrubbing during a seek and handles a blocked play without promise churn', async () => {
  const overlay = {id:'clip',video:true,start:0,end:2};
  render([overlay],0.2,true);
  const video=mount.children[0];
  video.rejectPlay=true;
  ready(video,1);
  await settle();
  video.seeking=true;
  render([overlay],0.4,true);
  render([overlay],0.8,true);
  sample(0.2,video.currentTime);
  video.seeking=false;
  video.emit('seeked');
  sample(0.8,video.currentTime);
  assert.equal(video.plays,1);
  pause();
  video.rejectPlay=false;
  render([overlay],0.8,true);
  await settle();
  assert.equal(video.paused,false);
  assert.equal(video.plays,2);
});
