'use strict';

(() => {
  const maxClipSeconds = 86400;
  const imagePath = /\.(jpe?g|png|webp|bmp|tiff?)$/i;
  const timeTolerance = 1e-8;

  // Frame snapping matches the project validator, including ties to even.
  function frames(seconds, fps) {
    const value = Number(seconds) * fps;
    const floor = Math.floor(value);
    return value - floor === 0.5 ? floor + floor % 2 : Math.round(value);
  }

  function clipFrames(clip, fps) {
    return Math.max(1, frames(clip.duration ?? 3, fps));
  }

  function outgoingFrames(clips, index, fps) {
    const transition = clips[index]?.transition;
    if (index < 0 || index >= clips.length - 1 || transition?.type === 'cut') return 0;
    return frames(transition?.duration ?? Math.max(1 / fps, 0.5), fps);
  }

  function checkTransitionFit(clips, fps) {
    for (const [index, clip] of clips.entries()) {
      const overlaps = outgoingFrames(clips, index - 1, fps) + outgoingFrames(clips, index, fps);
      if (overlaps >= clipFrames(clip, fps)) {
        throw new Error('The nearby transitions need more frames. Shorten a transition or choose a smaller edit.');
      }
    }
  }

  function editProject(raw, index) {
    const fps = Number(raw?.canvas?.fps ?? 30);
    if (!Array.isArray(raw?.clips) || !Number.isInteger(index) || !raw.clips[index]) {
      throw new Error('Select a clip in the timeline.');
    }
    if (!Number.isFinite(fps) || fps < 1 || fps > 60) throw new Error('Set a valid project frame rate first.');
    const project = structuredClone(raw);
    return {project, fps, clip: project.clips[index]};
  }

  function checkLength(length, fps) {
    const minimum = Math.max(1, frames(0.1, fps));
    if (length > Math.floor(maxClipSeconds * fps)) throw new Error('A clip can be at most 24 hours long.');
    if (length < minimum) {
      throw new Error('Leave at least ' + minimum + (minimum === 1 ? ' frame' : ' frames') + ' in the clip.');
    }
  }

  function stillPicture(clip) {
    return clip.freeze_at != null || imagePath.test(clip.path);
  }

  function cameraChangesWithLength(clip) {
    return stillPicture(clip) && clip.motion && clip.motion !== 'none';
  }

  function effectWindow(effects, fps, first, last, partition) {
    if (!effects) return effects;
    const result = {...effects};
    // Keep h(t) continuous when the origin moves to an interior source frame.
    if (Number(effects.hue_speed) && first) {
      const hue = Number(effects.hue ?? 0) + Number(effects.hue_speed) * first / fps;
      result.hue = ((hue + 180) % 360 + 360) % 360 - 180;
    }
    if (!effects.accents?.length) return result;
    result.accents = [];
    for (const accent of effects.accents) {
      const start = frames(accent.start, fps);
      const duration = Math.max(1, frames(accent.duration, fps));
      if (!Number.isFinite(start) || !Number.isFinite(duration)) {
        throw new Error('Set an explicit start and duration for each clip effect before this edit.');
      }
      const end = start + duration;
      if (partition && (end <= first || start >= last)) continue;
      if (start < first || end > last) {
        throw new Error('This edit crosses a timed clip effect. Move the edit point or adjust the effect.');
      }
      if (first > 0 && accent.type === 'ghost-trail' && start - first < 3) {
        throw new Error('Leave three frames before the Frame echoes effect to keep its motion history.');
      }
      result.accents.push(first ? {...accent, start: (start - first) / fps} : accent);
    }
    return result;
  }

  function split(raw, index, offsetFrames) {
    const {project, fps, clip} = editProject(raw, index);
    if (!Number.isSafeInteger(offsetFrames)) throw new Error('Place the playhead on a frame inside the selected clip.');
    if (project.clips.length >= 128) throw new Error('A project can have up to 128 clips.');
    const oldLength = clipFrames(clip, fps);
    const rightLength = oldLength - offsetFrames;
    checkLength(offsetFrames, fps);
    checkLength(rightLength, fps);
    if (offsetFrames <= outgoingFrames(project.clips, index - 1, fps) ||
        rightLength <= outgoingFrames(project.clips, index, fps)) {
      throw new Error('Move the playhead clear of the transition before splitting.');
    }
    if (clip.keyframes?.length || cameraChangesWithLength(clip)) {
      throw new Error('This clip has camera motion. Split a clip without camera motion, or adjust its motion first.');
    }
    const originalAudio = clip.audio;
    const leftFade = Number(originalAudio?.fade_in ?? 0);
    const rightFade = Number(originalAudio?.fade_out ?? 0);
    if (leftFade > offsetFrames / fps + timeTolerance || rightFade > rightLength / fps + timeTolerance) {
      throw new Error('Move the playhead out of the clip’s audio fade before splitting.');
    }

    const left = {...clip, duration: offsetFrames / fps, transition: {type: 'cut', duration: 0}};
    const right = {...clip, duration: rightLength / fps};
    // A manifest key belongs to one clip. The first piece keeps its existing key.
    delete right.key;
    if (!stillPicture(clip)) right.start = Number(clip.start ?? 0) + offsetFrames / fps * Number(clip.speed ?? 1);
    if (clip.effects) {
      left.effects = effectWindow(clip.effects, fps, 0, offsetFrames, true);
      right.effects = effectWindow(clip.effects, fps, offsetFrames, oldLength, true);
    }
    if (originalAudio) {
      left.audio = {...originalAudio, fade_out: 0};
      right.audio = {...originalAudio, fade_in: 0};
    }
    project.clips.splice(index, 1, left, right);
    checkTransitionFit(project.clips, fps);
    return project;
  }

  function trim(raw, index, edge, deltaFrames, sourceDuration) {
    const {project, fps, clip} = editProject(raw, index);
    if (!['left', 'right'].includes(edge) || !Number.isSafeInteger(deltaFrames)) {
      throw new Error('Choose a clip edge and a whole-frame trim.');
    }
    if (!deltaFrames) return project;
    const trimLeft = edge === 'left';
    const oldLength = clipFrames(clip, fps);
    const first = trimLeft ? deltaFrames : 0;
    const last = trimLeft ? oldLength : oldLength + deltaFrames;
    const length = last - first;
    checkLength(length, fps);
    const newSeconds = length / fps;
    const moving = !stillPicture(clip);
    const speed = Number(clip.speed ?? 1);
    let sourceStart = Number(clip.start ?? 0);
    if (moving && trimLeft) sourceStart += first / fps * speed;
    if (sourceStart < -timeTolerance) {
      throw new Error('The clip is at the start of its source. Move the In point forward.');
    }
    const available = Number(sourceDuration);
    if (moving && !trimLeft && deltaFrames > 0 && !(available > 0 && Number.isFinite(available))) {
      throw new Error('Source duration is unavailable. Reopen this clip before extending its Out point.');
    }
    if (moving && available > 0 && Number.isFinite(available)) {
      // The untouched source endpoint can retain the renderer's existing frame tolerance.
      const tolerance = !trimLeft && deltaFrames > 0 ? timeTolerance : 1 / fps + 0.02;
      if (Math.max(0, sourceStart) + newSeconds * speed > available + tolerance) {
        throw new Error('The clip is at the end of its source. Move the Out point back.');
      }
    }
    const keyframes = clip.keyframes ?? [];
    if (cameraChangesWithLength(clip) || (trimLeft && keyframes.length) ||
        keyframes.some(point => Number(point.time) > newSeconds + timeTolerance)) {
      throw new Error('This trim would change the clip’s camera motion. Adjust its motion or choose a different trim.');
    }
    const fadeIn = Number(clip.audio?.fade_in ?? 0);
    const fadeOut = Number(clip.audio?.fade_out ?? 0);
    if ((trimLeft ? fadeIn : fadeOut) || Math.max(fadeIn, fadeOut) > newSeconds + timeTolerance) {
      throw new Error('This edit would move or cut an audio fade. Adjust the fade or trim the other edge.');
    }
    clip.duration = newSeconds;
    if (moving && trimLeft) clip.start = Math.max(0, sourceStart);
    if (clip.effects) clip.effects = effectWindow(clip.effects, fps, first, last, false);
    checkTransitionFit(project.clips, fps);
    return project;
  }

  function move(raw, from, to) {
    const {project, fps} = editProject(raw, from);
    const clips = project.clips;
    if (!Number.isInteger(to) || !clips[to]) throw new Error('Choose a destination in the timeline.');
    if (from === to) return project;
    const originalTail = clips.at(-1);
    const [clip] = clips.splice(from, 1);
    clips.splice(to, 0, clip);
    if (clips.at(-1) !== originalTail && originalTail.transition?.type !== 'cut') {
      // A last clip has no active transition. Moving it before another clip should not add one.
      originalTail.transition = {...originalTail.transition, type: 'cut', duration: 0};
    }
    checkTransitionFit(clips, fps);
    return project;
  }

  globalThis.CutgrainTimelineEdits = Object.freeze({split, trim, move});
})();
