'use strict';

(() => {
  const tolerance = 1e-6;
  const minDuration = 0.01;
  const maxSourceStart = 864000;
  const imagePath = /\.(jpe?g|png|webp|bmp|tiff?)$/i;

  function frameCount(seconds, fps) {
    const value = Number(seconds) * fps;
    const floor = Math.floor(value);
    return value - floor === 0.5 ? floor + floor % 2 : Math.round(value);
  }

  function movieDuration(project, fps) {
    const frames = (project.clips || []).reduce((total, clip, index, clips) => {
      const transition = clip.transition;
      const overlap = index === clips.length - 1 || transition?.type === 'cut'
        ? 0
        : frameCount(transition?.duration ?? Math.max(1 / fps, 0.5), fps);
      return total + Math.max(1, frameCount(clip.duration ?? 3, fps)) - overlap;
    }, 0);
    return Number((frames / fps).toFixed(6));
  }

  function suppliedDuration(value) {
    const seconds = Number(value);
    return Number.isFinite(seconds) && seconds > 0 ? seconds : null;
  }

  function sourceSeconds(seconds, source) {
    if (!Number.isFinite(seconds) || seconds < -tolerance || seconds > maxSourceStart + tolerance) {
      throw new Error('The ' + source + ' In point must stay inside its source.');
    }
    return Math.min(maxSourceStart, Math.max(0, seconds));
  }

  function editWindow(start, end, shift, action, total, audio, fps) {
    const move = action === 'move';
    const inPoint = action === 'trim-in';
    let nextStart = start + (move || inPoint ? shift : 0);
    let nextEnd = end + (move || !inPoint ? shift : 0);
    if (nextStart < -tolerance || nextEnd > total + tolerance) {
      throw new Error('Keep the layer inside the movie.');
    }

    // Match the validator's six-decimal movie end without rounding an authored layer clock.
    if (nextStart < 0 && move) nextEnd -= nextStart;
    nextStart = Math.max(0, nextStart);
    if (nextEnd > total && move) nextStart -= nextEnd - total;
    nextEnd = Math.min(total, nextEnd);

    if (nextEnd < nextStart + minDuration - tolerance) {
      throw new Error('Leave at least 0.01 seconds in the layer.');
    }
    if (!audio && !move &&
        Math.ceil(nextEnd * fps - 1e-8) <= Math.ceil(nextStart * fps - 1e-8)) {
      throw new Error('Leave at least one visible frame in the overlay.');
    }
    if (nextEnd < nextStart + minDuration && !inPoint) {
      nextEnd = Math.min(total, nextStart + minDuration);
    }
    if (nextEnd < nextStart + minDuration) nextStart = nextEnd - minDuration;
    return {start: Math.max(0, nextStart), end: nextEnd};
  }

  function movementSeconds(motion, fps) {
    if (!motion?.type || motion.type === 'none') return 0;
    return frameCount(motion.duration ?? 0.48, fps) / fps;
  }

  function checkAuthoredTrim(layer, audio, trimIn, length, fps) {
    const fades = audio ? layer.audio : layer;
    const fadeIn = Number(fades?.fade_in ?? 0);
    const fadeOut = Number(fades?.fade_out ?? 0);
    if ((trimIn ? fadeIn : fadeOut) > 0 || Math.max(fadeIn, fadeOut) > length + tolerance) {
      throw new Error('This trim would move or cut an audio or picture fade. Adjust the fade or use the other edge.');
    }
    if (audio) return;
    const entrance = movementSeconds(layer.entrance, fps);
    const exit = movementSeconds(layer.exit, fps);
    const keys = layer.keyframes || [];
    if ((trimIn ? entrance || keys.length : exit) || entrance + exit > length + tolerance ||
        keys.some(point => Number(point.time) > length + tolerance)) {
      throw new Error('This trim would change the overlay motion. Adjust its animation or use the other edge.');
    }
  }

  function overlayTrim(layer, trimIn, shift, sourceDuration, isImage) {
    const fields = {};
    const dynamicMask = layer.mask && !imagePath.test(layer.mask);
    if (dynamicMask && !trimIn && shift > 0) {
      throw new Error('The overlay has a video mask with its own source limits. Extend the mask before extending the Out point.');
    }
    if (!trimIn) return fields;

    const currentSource = Number(layer.source_start ?? 0);
    if (!isImage) {
      const start = sourceSeconds(currentSource + shift, 'overlay');
      if (sourceDuration !== null && start >= sourceDuration - tolerance) {
        throw new Error('The overlay In point would be at or beyond the end of its video.');
      }
      fields.source_start = start;
    }
    if (dynamicMask) {
      fields.mask_start = sourceSeconds(Number(layer.mask_start ?? currentSource) + shift, 'video mask');
    }
    return fields;
  }

  function audioTrim(layer, trimIn, shift, length, sourceDuration) {
    const sourceStart = Number(layer.source_start ?? 0);
    const start = trimIn ? sourceSeconds(sourceStart + shift, 'audio') : sourceStart;
    if (sourceDuration !== null && start + length > sourceDuration + tolerance) {
      throw new Error('The trimmed audio would exceed its source. Use a smaller trim.');
    }
    return trimIn ? {source_start: start} : {};
  }

  function edit(project, {collection, index, action, delta} = {}, {sourceDuration, isImage} = {}) {
    const audio = collection === 'audio_tracks';
    if (!audio && collection !== 'overlays') throw new Error('Choose a picture overlay or timed sound.');
    const rows = project?.[collection];
    if (!Array.isArray(rows) || !Number.isInteger(index) || !rows[index]) {
      throw new Error('Select a layer in the timeline.');
    }
    const layer = rows[index];
    const replace = (next, selected) => ({project: {...project, [collection]: next}, index: selected});

    if (action === 'remove') {
      const next = rows.slice();
      next.splice(index, 1);
      return replace(next, -1);
    }
    if (action === 'forward' || action === 'back') {
      if (audio) throw new Error('Only picture overlays have a front and back order.');
      const nextIndex = index + (action === 'forward' ? 1 : -1);
      if (!rows[nextIndex]) return {project, index};
      const next = rows.slice();
      [next[index], next[nextIndex]] = [next[nextIndex], next[index]];
      return replace(next, nextIndex);
    }

    if (!['move', 'trim-in', 'trim-out'].includes(action) || !Number.isSafeInteger(delta)) {
      throw new Error('Move or trim the layer by a whole number of frames.');
    }
    if (!delta) return {project, index};
    const fps = Number(project.canvas?.fps ?? 30);
    if (!Number.isFinite(fps) || fps < 1 || fps > 60) throw new Error('Set a valid project frame rate first.');
    const total = movieDuration(project, fps);
    if (!Number.isFinite(total) || total < minDuration) throw new Error('Add a clip to the timeline before timing a layer.');

    const oldStart = Number(layer.start ?? 0);
    const oldLength = audio ? Number(layer.duration ?? total - oldStart) : Number(layer.end ?? total) - oldStart;
    const oldEnd = audio ? oldStart + oldLength : Number(layer.end ?? total);
    if (![oldStart, oldEnd, oldLength].every(Number.isFinite)) {
      throw new Error('Set valid start and end times for the layer.');
    }
    const {start, end} = editWindow(oldStart, oldEnd, delta / fps, action, total, audio, fps);
    const moved = action === 'move';
    const trimIn = action === 'trim-in';
    const length = audio && moved ? Math.min(oldLength, total - start) : end - start;
    const nextLayer = {...layer, start};
    if (audio) {
      nextLayer.duration = length;
    } else if (trimIn && layer.end == null) {
      // An omitted Out point follows the movie end. A new In point keeps it linked.
      delete nextLayer.end;
    } else {
      nextLayer.end = end;
    }
    if (!moved) {
      checkAuthoredTrim(layer, audio, trimIn, length, fps);
      const shift = trimIn ? start - oldStart : end - oldEnd;
      const available = suppliedDuration(sourceDuration);
      const fields = audio
        ? audioTrim(layer, trimIn, shift, length, available)
        : overlayTrim(layer, trimIn, shift, available, isImage ?? imagePath.test(layer.path));
      Object.assign(nextLayer, fields);
    }

    const next = rows.slice();
    next[index] = nextLayer;
    return replace(next, index);
  }

  globalThis.CutgrainLayerEdits = Object.freeze({edit});
})();
