'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
require('../desktop_web/timeline-edits.js');
const {move, split, trim} = globalThis.CutgrainTimelineEdits;

function fixture() {
  return {
    canvas: {fps: 30, width: 640, height: 360},
    provenance: {study: 'Synthetic edit'},
    clips: [
      {path: 'Harbor.mp4', key: 'harbor', start: 0.5, duration: 3, speed: 1.5,
        transition: {type: 'fade', duration: 0.2}, catalog_tag: 'preserve'},
      {path: 'Headland.mp4', key: 'headland', start: 0.2, duration: 2, speed: 1,
        transition: {type: 'fade', duration: 0.5}},
    ],
    overlays: [{path: 'mark.png', start: 0.3, end: 4.2}],
    markers: [{time: 1.1, label: 'Beat'}],
    texts: [{text: 'Example', start: 0.5, end: 2.8}],
    audio_tracks: [{path: 'Voice.wav', start: 0.8, duration: 1}],
    annotations: [{start: 1.3, end: 1.5, label: 'Follow'}],
  };
}

function checkClose(actual, expected) {
  assert.ok(Math.abs(actual - expected) < 1e-8, String(actual) + ' differs from ' + String(expected));
}

test('split preserves source ranges, transition, metadata, absolute layers and edge fades', () => {
  const original = fixture();
  original.clips[0].effects = {preset: 'mono', hue: 90, hue_speed: 90, accents: [
    {type: 'rgb-pulse', start: 0.2, duration: 0.1},
    {type: 'exposure-pulse', start: 1.7, duration: 0.2},
  ]};
  original.clips[0].audio = {preset: 'voice', fade_in: 0.2, fade_out: 0.4};
  const snapshot = structuredClone(original);
  const revised = split(original, 0, 45);
  const [left, right, headland] = revised.clips;
  assert.equal(left.duration, 1.5);
  assert.equal(right.duration, 1.5);
  assert.equal(left.start, 0.5);
  assert.equal(right.start, 2.75);
  assert.equal(left.key, 'harbor');
  assert.equal(Object.hasOwn(right, 'key'), false);
  assert.equal(left.catalog_tag, right.catalog_tag);
  assert.equal(right.catalog_tag, 'preserve');
  assert.deepEqual(left.transition, {type: 'cut', duration: 0});
  assert.deepEqual(right.transition, original.clips[0].transition);
  assert.equal(left.effects.accents[0].start, 0.2);
  assert.equal(right.effects.accents[0].start, 0.2);
  assert.equal(right.effects.hue, -135);
  assert.deepEqual(left.audio, {preset: 'voice', fade_in: 0.2, fade_out: 0});
  assert.deepEqual(right.audio, {preset: 'voice', fade_in: 0, fade_out: 0.4});
  assert.deepEqual(headland, original.clips[1]);
  for (const field of ['overlays', 'markers', 'texts', 'audio_tracks', 'annotations', 'provenance']) {
    assert.deepEqual(revised[field], original[field]);
  }
  assert.deepEqual(original, snapshot);
});

test('split keeps the same source frame for images and freezes', () => {
  const original = fixture();
  original.clips[0].path = 'Harbor.JPG';
  const image = split(original, 0, 30);
  assert.equal(image.clips[1].start, 0.5);
  original.clips[0].path = 'Harbor.mp4';
  original.clips[0].speed = 1;
  original.clips[0].freeze_at = 0.73;
  const still = split(original, 0, 30);
  assert.equal(still.clips[1].start, 0.5);
  assert.equal(still.clips[1].freeze_at, 0.73);
});

test('rejects split through overlap, timed effect, audio fade, camera motion or echo history', () => {
  const original = fixture();
  assert.throws(() => split(original, 0, 86), /transition/);
  assert.throws(() => split(original, 1, 5), /transition/);
  assert.throws(() => split(original, 0, 2), /at least 3 frames/);
  original.clips[0].effects = {accents: [{type: 'film-burn', start: 0.8, duration: 0.4}]};
  assert.throws(() => split(original, 0, 30), /timed clip effect/);
  original.clips[0].effects = {accents: [{type: 'ghost-trail', start: 1.05, duration: 0.4}]};
  assert.throws(() => split(original, 0, 30), /Frame echoes/);
  original.clips[0].effects = {};
  original.clips[0].audio = {fade_out: 2.2};
  assert.throws(() => split(original, 0, 30), /audio fade/);
  original.clips[0].audio = {};
  original.clips[0].keyframes = [{time: 1, zoom: 2}];
  assert.throws(() => split(original, 0, 30), /camera motion/);
});

test('trim moves an In point by its playback rate and shifts local effects with the source', () => {
  const original = fixture();
  original.clips[0].effects = {hue: 10, hue_speed: 30, accents: [{type: 'rgb-pulse', start: 1, duration: 0.3}]};
  original.clips[0].audio = {fade_out: 0.2};
  const trimmed = trim(original, 0, 'left', 6, 8);
  checkClose(trimmed.clips[0].duration, 2.8);
  checkClose(trimmed.clips[0].start, 0.8);
  assert.equal(trimmed.clips[0].effects.accents[0].start, 0.8);
  assert.equal(trimmed.clips[0].effects.hue, 16);
  assert.equal(trimmed.clips[0].audio.fade_out, 0.2);
  assert.deepEqual(trimmed.overlays, original.overlays);
  const restored = trim(trimmed, 0, 'left', -6, 8);
  checkClose(restored.clips[0].start, 0.5);
  assert.equal(restored.clips[0].duration, 3);
  assert.equal(restored.clips[0].effects.accents[0].start, 1);
});

test('trim preserves edge duration and rejects unavailable source footage', () => {
  const original = fixture();
  assert.throws(() => trim(original, 0, 'left', -12, 8), /start of its source/);
  assert.throws(() => trim(original, 0, 'right', 5), /duration is unavailable/);
  assert.throws(() => trim(original, 0, 'right', 5, 5.2), /end of its source/);
  assert.equal(trim(original, 0, 'right', 4, 5.2).clips[0].duration, 94 / 30);
  original.clips[0].path = 'Harbor.webp';
  const still = trim(original, 0, 'left', -6);
  assert.equal(still.clips[0].start, 0.5);
  assert.equal(still.clips[0].duration, 3.2);
});

test('trim protects authored camera motion, fades and effects', () => {
  const original = fixture();
  original.clips[0].keyframes = [{time: 0, zoom: 1}, {time: 2.7, zoom: 1.2}];
  assert.deepEqual(trim(original, 0, 'right', -3, 8).clips[0].keyframes, original.clips[0].keyframes);
  assert.throws(() => trim(original, 0, 'right', -10, 8), /camera motion/);
  assert.throws(() => trim(original, 0, 'left', 3, 8), /camera motion/);
  original.clips[0].keyframes = [];
  original.clips[0].audio = {fade_out: 0.5};
  assert.throws(() => trim(original, 0, 'right', -3, 8), /audio fade/);
  original.clips[0].audio = {};
  original.clips[0].effects = {accents: [{type: 'film-burn', start: 2.7, duration: 0.3}]};
  assert.throws(() => trim(original, 0, 'right', -3, 8), /timed clip effect/);
  original.clips[0].effects = {};
  assert.throws(() => trim(original, 0, 'right', -84, 8), /transitions need more frames/);
});

test('move takes a clip to the final visual index without activating the old tail transition', () => {
  const original = fixture();
  original.clips.splice(1, 0, {key: 'bridge', path: 'Bridge.mp4', duration: 2,
    transition: {type: 'wipeleft', duration: 0.3}});
  const revised = move(original, 0, 2);
  assert.deepEqual(revised.clips.map(clip => clip.key), ['bridge', 'headland', 'harbor']);
  assert.deepEqual(revised.clips[0].transition, original.clips[1].transition);
  assert.deepEqual(revised.clips[1].transition, {type: 'cut', duration: 0});
  assert.deepEqual(revised.clips[2], original.clips[0]);
  assert.deepEqual(original.clips.map(clip => clip.key), ['harbor', 'bridge', 'headland']);
});

test('move rejects an impossible adjacent overlap and leaves the input intact', () => {
  const original = fixture();
  original.clips[1].duration = 0.3;
  original.clips.splice(1, 0, {key: 'bridge', path: 'Bridge.mp4', duration: 1, transition: {type: 'cut'}});
  original.clips[0].transition.duration = 0.5;
  const snapshot = structuredClone(original);
  assert.throws(() => move(original, 2, 1), /transitions need more frames/);
  assert.deepEqual(original, snapshot);
});

test('uses ties-to-even snapping for the shortest clips and supports fractional FPS', () => {
  const original = {
    canvas: {fps: 25},
    clips: [{path: 'Harbor.mp4', start: 0.2, duration: 0.18, speed: 1.5, transition: {type: 'cut'}}],
  };
  const splitAtTie = split(original, 0, 2);
  assert.deepEqual(splitAtTie.clips.map(clip => clip.duration), [0.08, 0.08]);
  original.canvas.fps = 29.97;
  original.clips[0].duration = 1;
  const [left, right] = split(original, 0, 17).clips;
  checkClose(left.duration + right.duration, 30 / 29.97);
  checkClose(right.start, 0.2 + 17 / 29.97 * 1.5);
});
