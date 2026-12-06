'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
require('../desktop_web/layer-edits.js');
const {edit} = globalThis.CutgrainLayerEdits;

function fixture() {
  const first = {path:'Graphic.PNG', key:'graphic', start:0.135, end:2.814, source_start:0.5,
    opacity:0.65, imported:{style:'Location card'}};
  const second = {path:'Action.mp4', key:'action', start:0.657, end:3.214, source_start:0.2};
  return {
    canvas: {fps: 30, width: 640, height: 360},
    clips: [
      {path:'Main.mp4', duration:3, transition:{type:'fade', duration:0.5}},
      {path:'Tail.mp4', duration:3, transition:{type:'fade', duration:0.5}},
    ],
    overlays:[first, second],
    audio_tracks:[{path:'Voice.wav', start:0.239, duration:2.781, source_start:0.325,
      role:'voice', imported:{speaker:'Actor'}, audio:{fade_in:0, fade_out:0}}],
    markers:[{time:1.55,label:'Beat'}],
  };
}

function checkClose(value, expected) {
  assert.ok(Math.abs(value - expected) < 1e-8, String(value) + ' differs from ' + String(expected));
}

function timing(project, collection, index, action, delta, options) {
  return edit(project, {collection,index,action,delta}, options);
}

test('moves an overlay without snapping its fractional start or end or resetting animation', () => {
  const original = fixture();
  const layer = original.overlays[0];
  layer.fade_in = 0.15;
  layer.keyframes = [{time:0,width:0.22},{time:0.7,width:0.4,ease:'ease-out'}];
  const result = timing(original,'overlays',0,'move',18);
  const changed = result.project.overlays[0];
  checkClose(changed.start, 0.735);
  checkClose(changed.end, 3.414);
  assert.equal(changed.source_start, 0.5);
  assert.equal(changed.keyframes, layer.keyframes);
  assert.equal(changed.imported, layer.imported);
  assert.equal(result.project.audio_tracks, original.audio_tracks);
  assert.equal(result.project.markers, original.markers);
  assert.equal(result.project.overlays[1], original.overlays[1]);
  assert.equal(result.index, 0);
  assert.equal(layer.start, 0.135);
});

test('In trim preserves overlay Out and only advances video source time', () => {
  const original = fixture();
  const trimmedVideo = timing(original,'overlays',1,'trim-in',7,{sourceDuration:1,isImage:false});
  assert.equal(trimmedVideo.project.overlays[1].end, 3.214);
  checkClose(trimmedVideo.project.overlays[1].start, 0.657 + 7/30);
  checkClose(trimmedVideo.project.overlays[1].source_start, 0.2 + 7/30);
  const trimmedStill = timing(original,'overlays',0,'trim-in',2,{isImage:true}).project.overlays[0];
  assert.equal(trimmedStill.source_start, 0.5);
  assert.equal(trimmedStill.end, 2.814);
});

test('loops unmasked video overlays but rejects seeking into unavailable source', () => {
  const original = fixture();
  const extended = timing(original,'overlays',1,'trim-out',20,{sourceDuration:1,isImage:false});
  checkClose(extended.project.overlays[1].end, 3.214 + 20/30);
  assert.equal(extended.project.overlays[1].source_start, 0.2);
  assert.throws(() => timing(original,'overlays',1,'trim-in',24,{sourceDuration:1,isImage:false}), /end of its video/);
  assert.throws(() => timing(original,'overlays',1,'trim-in',-7,{sourceDuration:1,isImage:false}), /In point must stay/);
});

test('moves an independent video mask In with the picture and safeguards its availability', () => {
  const original = fixture();
  original.overlays[1].mask = 'Mask.mov';
  original.overlays[1].mask_start = 0.03;
  const clipped = timing(original,'overlays',1,'trim-in',6,{sourceDuration:2});
  checkClose(clipped.project.overlays[1].mask_start, 0.23);
  checkClose(clipped.project.overlays[1].source_start, 0.4);
  assert.equal(clipped.project.overlays[1].end, 3.214);
  assert.throws(() => timing(original,'overlays',1,'trim-in',-2,{sourceDuration:2}), /video mask In point/);
  assert.throws(() => timing(original,'overlays',1,'trim-out',3,{sourceDuration:2}), /video mask with its own source limits/);
  assert.equal(timing(original,'overlays',1,'trim-out',-3).project.overlays[1].mask_start, 0.03);
  original.overlays[1].mask = 'Mask.PNG';
  assert.doesNotThrow(() => timing(original,'overlays',1,'trim-out',3));
  assert.equal(timing(original,'overlays',1,'trim-in',2).project.overlays[1].mask_start, 0.03);
});

test('protects the moved fade or motion edge while allowing a compatible opposite trim', () => {
  const original = fixture();
  const first = original.overlays[0];
  first.fade_in = 0.2;
  first.entrance = {type:'left',duration:0.3};
  assert.throws(() => timing(original,'overlays',0,'trim-in',6), /fade/);
  const trimmed = timing(original,'overlays',0,'trim-out',-6).project.overlays[0];
  assert.equal(trimmed.fade_in, 0.2);
  assert.equal(trimmed.entrance, first.entrance);
  first.fade_in = 0;
  assert.throws(() => timing(original,'overlays',0,'trim-in',6), /motion/);
  first.entrance = {type:'none'};
  first.keyframes = [{time:2.61,width:0.45}];
  assert.throws(() => timing(original,'overlays',0,'trim-out',-6), /motion/);
  assert.throws(() => timing(original,'overlays',0,'trim-in',1), /motion/);
});

test('timed audio moves intact and trims at the source without disturbing its opposite fade', () => {
  const original = fixture();
  const track = original.audio_tracks[0];
  track.audio.fade_out = 0.12;
  const pushed = timing(original,'audio_tracks',0,'move',21).project.audio_tracks[0];
  checkClose(pushed.start, 0.939);
  assert.equal(pushed.duration, 2.781);
  assert.equal(pushed.audio, track.audio);
  assert.equal(pushed.imported, track.imported);
  const shortened = timing(original,'audio_tracks',0,'trim-in',6,{sourceDuration:4}).project.audio_tracks[0];
  checkClose(shortened.start, 0.439);
  checkClose(shortened.duration, 2.581);
  checkClose(shortened.source_start, 0.525);
  assert.throws(() => timing(original,'audio_tracks',0,'trim-out',-3,{sourceDuration:4}), /fade/);
  track.audio.fade_out = 0;
  assert.throws(() => timing(original,'audio_tracks',0,'trim-out',12,{sourceDuration:3.2}), /exceed its source/);
  assert.equal(timing(original,'audio_tracks',0,'trim-out',-3).project.audio_tracks[0].source_start, 0.325);
});

test('materializes legacy layer lengths explicitly when moving', () => {
  const original = fixture();
  const first = original.overlays[0];
  delete first.end;
  const track = original.audio_tracks[0];
  delete track.duration;
  const movedOverlay = timing(original,'overlays',0,'move',-3).project.overlays[0];
  checkClose(movedOverlay.end, 5.4);
  const trimIn = timing(original,'overlays',0,'trim-in',3).project.overlays[0];
  assert.equal(Object.hasOwn(trimIn,'end'),false);
  const movedAudio = timing(original,'audio_tracks',0,'move',-3).project.audio_tracks[0];
  checkClose(movedAudio.duration, 5.5 - track.start);
  assert.equal(timing(original,'audio_tracks',0,'move',0).project, original);
});

test('honors frame-aware picture visibility and the six-decimal movie end', () => {
  const original = {
    canvas:{fps:29.97},
    clips:[{path:'Still.PNG',duration:4/29.97,transition:{type:'cut'}}],
    overlays:[{path:'Caption.PNG',start:0.034,end:0.1001003}],
    audio_tracks:[{path:'Pop.wav',start:0.0333667,duration:0.0667337}],
  };
  const last = timing(original,'overlays',0,'move',1).project.overlays[0];
  assert.equal(last.end,0.133467);
  assert.throws(() => timing(original,'overlays',0,'move',2), /inside the movie/);
  assert.throws(() => timing(original,'overlays',0,'trim-out',-2), /0.01 seconds/);
  const audio = timing(original,'audio_tracks',0,'move',1).project.audio_tracks[0];
  assert.equal(audio.start + audio.duration,0.133467);
  assert.ok(Math.abs(audio.duration - 0.0667334) < 1e-6);
  original.overlays[0] = {path:'Caption.PNG',start:0.034,end:0.081};
  assert.throws(() => timing(original,'overlays',0,'trim-out',-1), /one visible frame/);
});

test('reorders the picture stack and clears selection when removing a layer', () => {
  const original = fixture();
  const forward = timing(original,'overlays',0,'forward');
  assert.equal(forward.index,1);
  assert.deepEqual(forward.project.overlays.map(layer=>layer.key),['action','graphic']);
  assert.ok(forward.project.overlays[0] === original.overlays[1]);
  assert.ok(forward.project.overlays[1] === original.overlays[0]);
  assert.equal(timing(forward.project,'overlays',1,'forward').project,forward.project);
  assert.equal(timing(forward.project,'overlays',1,'back').index,0);
  assert.throws(()=>timing(original,'audio_tracks',0,'forward'),/Only picture overlays/);
  const removedAudio = timing(original,'audio_tracks',0,'remove');
  assert.equal(removedAudio.index,-1);
  assert.deepEqual(removedAudio.project.audio_tracks,[]);
  assert.equal(original.audio_tracks.length,1);
  assert.deepEqual(timing(original,'overlays',1,'remove').project.overlays,[original.overlays[0]]);
});
