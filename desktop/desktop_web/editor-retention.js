'use strict';
(() => {
  // Retain imported metadata that has no control in the editor. Known fields
  // are still serialized by the editor so explicit removals remain removals.
  const sourceClips = new WeakMap();
  const sourceLayers = new WeakMap();
  const recentLoads = new Map();
  let openSource = null;
  const get = api;
  api = async (route, body) => {
    const result = await get(route, body);
    if (route === 'load') {
      recentLoads.delete(result.path);
      recentLoads.set(result.path, result.project);
      if (recentLoads.size > 2) recentLoads.delete(recentLoads.keys().next().value);
    }
    return result;
  };

  const sourceLoad = loadProject;
  loadProject = async (path, options) => {
    if (window.VideoToolsRecipe && !window.VideoToolsRecipe.confirmDiscard()) return;
    const oldClips = clips;
    await sourceLoad(path, options);
    if (clips === oldClips || !projectPath) return;
    const loaded = recentLoads.get(projectPath);
    if (!loaded) return;
    window.VideoToolsRecipe?.clearDraft();
    const selectedSize = $('canvas-size').value;
    const customSizes = [...$('canvas-size').querySelectorAll('option[value="custom"]')];
    for (const option of customSizes.slice(0, -1)) option.remove();
    if (selectedSize === 'custom') {
      $('canvas-size').value = 'custom';
    }
    openSource = {path: projectPath, project: loaded};
    wantedSource = null;
    showFrame(0);
    clips.forEach((value, i) => { if (loaded.clips[i]) sourceClips.set(value, loaded.clips[i]); });
    overlays.forEach((value, i) => { if (loaded.overlays[i]) sourceLayers.set(value, loaded.overlays[i]); });
    audioTracks.forEach((value, i) => { if (loaded.audio_tracks[i]) sourceLayers.set(value, loaded.audio_tracks[i]); });
    let textTimingChanged = false;
    texts.forEach((caption, i) => {
      const explicitEnd = loaded.texts[i]?.end;
      // Preserve an end one frame short of the timeline at 60 fps. The
      // inherited editor's .02-second proximity check rounded it away.
      if (caption.end == null && explicitEnd != null && clipFrames(explicitEnd) !== clipFrames(total())) {
        caption.end = explicitEnd;
        textTimingChanged = true;
      }
    });
    if (textTimingChanged) {
      renderTexts();
      renderPreview();
    }
  };

  const saveDraft = project;
  const owned = new Set([
    'version', 'markers', 'annotations', 'effects', 'overlays', 'audio_tracks',
    'export', 'canvas', 'clips', 'texts', 'rhythm_grid', 'music',
  ]);
  const canvasFields = ['width', 'height', 'fps', 'fit'];
  project = () => {
    const draft = saveDraft();
    const loaded = openSource?.path === projectPath ? openSource.project : null;
    const extra = Object.fromEntries(Object.entries(loaded || {}).filter(([key]) => !owned.has(key)));
    const shape = Object.fromEntries(canvasFields.map(key => [key, draft.canvas[key]]));
    const output = {
      ...extra, ...draft,
      canvas: {...loaded?.canvas, ...shape},
      export: {...loaded?.export, ...draft.export},
      clips: draft.clips.map((clip, i) => {
        const source = sourceClips.get(clips[i]);
        const copy = {...source, ...clip};
        if (source && !Object.hasOwn(source, 'fit') && copy.fit === draft.canvas.fit) delete copy.fit;
        return copy;
      }),
      overlays: draft.overlays.map((overlay, i) => {
        const source = sourceLayers.get(overlays[i]);
        if (!source || !Object.hasOwn(source, 'height')) delete overlay.height;
        return overlay;
      }),
      audio_tracks: draft.audio_tracks.map((track, i) => {
        const source = sourceLayers.get(audioTracks[i]);
        for (const field of ['width', 'height']) {
          if (!source || !Object.hasOwn(source, field)) delete track[field];
        }
        return track;
      }),
    };
    if (draft.music && loaded?.music?.path === draft.music.path) {
      output.music = {...loaded.music, ...draft.music};
      if (!Object.hasOwn(loaded.music, 'duck') && !output.music.duck) delete output.music.duck;
    }
    return output;
  };

  // Stable row elements preserve focus and avoid recreating every video in
  // the source list on a selection or timing update.
  const rowViews = new WeakMap();
  const timelineViews = new WeakMap();
  const thumbnailQueues = new WeakMap();
  const onScreen = new IntersectionObserver(records => {
    for (const {target, isIntersecting} of records) {
      if (!isIntersecting) continue;
      const video = thumbnailQueues.get(target);
      if (video && !video.src) video.src = video.dataset.src;
      onScreen.unobserve(target);
    }
  }, {rootMargin: '100px 100px'});

  function node(tag, name, text) {
    const part = document.createElement(tag);
    if (name) part.className = name;
    if (text) part.textContent = text;
    return part;
  }
  function textIfChanged(node, value) {
    if (node.textContent !== value) node.textContent = value;
  }

  const clipCard = node('div', 'desktop-clip-card');
  clipCard.id = 'desktop-clip-card';
  clipCard.hidden = true;
  clipCard.setAttribute('aria-hidden', 'true');
  const clipCardName = node('strong');
  const clipCardDetail = node('span');
  clipCard.append(clipCardName, clipCardDetail);
  document.body.append(clipCard);
  let hoverTimer;
  let hoverOwner;
  function hideCard() {
    clearTimeout(hoverTimer);
    hoverOwner = null;
    clipCard.hidden = true;
  }
  function scheduleCard(button, clip, delay) {
    hideCard();
    hoverOwner = button;
    hoverTimer = setTimeout(() => {
      if (hoverOwner !== button || !button.isConnected || button.closest('[hidden]')) return;
      const bounds = button.getBoundingClientRect();
      textIfChanged(clipCardName, clip.name || 'Clip');
      const info = [clip.image ? 'Still image' : clip.audio ? 'Video with audio' : 'Video'];
      if (clip.width && clip.height) info.push(clip.width + ' × ' + clip.height);
      info.push(clip.duration.toFixed(2) + ' s in edit');
      textIfChanged(clipCardDetail, info.join(' · '));
      clipCard.hidden = false;
      const left = bounds.right + 7 + clipCard.offsetWidth <= window.innerWidth
        ? bounds.right + 7 : Math.max(8, bounds.left - clipCard.offsetWidth - 7);
      const top = Math.min(bounds.top, window.innerHeight - clipCard.offsetHeight - 8);
      clipCard.style.left = left + 'px';
      clipCard.style.top = top + 'px';
    }, delay);
  }
  window.addEventListener('scroll', hideCard, {passive: true, capture: true});
  window.addEventListener('resize', hideCard);
  document.addEventListener('keydown', event => { if (event.key === 'Escape') hideCard(); });

  function selectEvent(event) {
    hideCard();
    selectClip(Number(event.currentTarget.dataset.select));
  }
  function newRow(clip) {
    const button = node('button', 'media-card');
    button.type = 'button';
    const thumbnail = document.createElement(clip.image ? 'img' : 'video');
    if (clip.image) {
      thumbnail.alt = '';
      thumbnail.loading = 'lazy';
      thumbnail.src = mediaURL(clip.id);
    } else {
      thumbnail.preload = 'metadata';
      thumbnail.muted = true;
      thumbnail.dataset.src = mediaURL(clip.id);
      thumbnailQueues.set(button, thumbnail);
      onScreen.observe(button);
    }
    const label = node('span');
    const name = node('strong');
    const meta = node('small');
    label.append(name, meta);
    button.append(thumbnail, label);
    button.addEventListener('click', selectEvent);
    button.addEventListener('pointerenter', event => {
      if (event.pointerType === 'mouse') scheduleCard(button, clip, 430);
    });
    button.addEventListener('pointerleave', hideCard);
    button.addEventListener('focus', () => {
      if (button.matches(':focus-visible')) scheduleCard(button, clip, 330);
    });
    button.addEventListener('blur', hideCard);
    return {button, name, meta};
  }

  function newTimelineRow() {
    const button = node('button', 'timeline-clip');
    button.type = 'button';
    const timestamp = node('span', 'clip-number');
    const name = node('strong');
    const meta = node('small');
    button.append(timestamp, name, meta);
    button.addEventListener('click', selectEvent);
    return {button, timestamp, name, meta};
  }

  function reconcile(container, elements) {
    const keep = new Set(elements);
    for (const child of [...container.children]) {
      if (!keep.has(child)) {
        onScreen.unobserve(child);
        child.remove();
      }
    }
    for (const [index, child] of elements.entries()) {
      if (container.children[index] !== child) container.insertBefore(child, container.children[index] || null);
    }
  }
  function mark(row, index, label) {
    row.button.dataset.select = index;
    row.button.classList.toggle('selected', index === selected);
    row.button.setAttribute('aria-pressed', String(index === selected));
    row.button.setAttribute('aria-label', label);
  }

  const track = $('timeline-track');
  const controls = node('div', 'desktop-transport');
  const seek = node('input', 'desktop-seek');
  seek.id = 'desktop-timeline-seek';
  seek.type = 'range';
  seek.min = '0';
  seek.max = '0';
  seek.step = '1';
  seek.value = '0';
  seek.disabled = true;
  seek.setAttribute('aria-label', 'Timeline playhead');
  const seekClock = node('output', 'mono desktop-timeline-clock', '00:00.00');
  seekClock.htmlFor = seek.id;
  const trackViewport = node('div', 'desktop-timeline-viewport');
  const trackLane = node('div', 'desktop-timeline-lane');
  trackViewport.setAttribute('role', 'group');
  trackViewport.setAttribute('aria-label', 'Timeline ruler and clip sequence');
  track.before(controls);
  trackLane.append(seek, track);
  trackViewport.append(trackLane);
  controls.append(seekClock, trackViewport);
  const player = $('player');
  let starts = [];
  let length = 0;
  let frame = 0;
  let scrubbing = false;
  let wantedSource = null;
  let frameRequest = null;

  function showFrame(value) {
    const previous = frame;
    frame = Math.min(Math.max(0, length - 1), Math.max(0, Math.round(value)));
    seek.value = String(frame);
    seekClock.value = time(frame / canvas.fps);
    seek.setAttribute('aria-valuetext', seekClock.value + ', frame ' + frame);
    if (frame !== previous) document.dispatchEvent(new Event('cutgrain:frame'));
  }

  function flushSourceSeek() {
    if (!wantedSource || player.dataset.source !== wantedSource.id || !player.readyState) return;
    if (!Number.isFinite(player.duration)) return;
    player.currentTime = Math.min(Math.max(0, player.duration - .001), wantedSource.seconds);
    wantedSource = null;
  }
  player.addEventListener('loadedmetadata', () => {
    // Let the source preview finish its ordinary trim-in seek first.
    if (wantedSource) setTimeout(flushSourceSeek, 0);
  });
  player.addEventListener('timeupdate', () => {
    if (scrubbing || frameRequest !== null || !length || player.hidden || window.CutgrainWorkbench?.isPlayingLive()) return;
    if (renderedRevision === revision && player.dataset.rendered) {
      showFrame((renderedSelection?.start || 0) * canvas.fps + player.currentTime * canvas.fps);
    } else if (clips[selected]?.id === player.dataset.source && !player.paused) {
      const current = clips[selected];
      const last = starts[selected] + clipFrames(current.duration) - 1;
      showFrame(Math.min(last, starts[selected] + (player.currentTime - current.start) / current.speed * canvas.fps));
    }
  });

  function seekTo(value) {
    if (!length) return;
    showFrame(value);
    let composed = renderedRevision === revision && player.dataset.rendered;
    const origin = clipFrames(renderedSelection?.start || 0);
    const end = composed && renderedSelection ? clipFrames(renderedSelection.end) : length;
    if (composed && (frame < origin || frame >= end)) {
      // A rendered range has finite coverage. Resume the live sequence beyond it.
      composed = false;
      renderedRevision = -1;
      renderedSelection = null;
      delete player.dataset.rendered;
      delete player.dataset.source;
      player.pause();
      renderPreview();
    }
    let index = starts.findLastIndex(start => start <= frame);
    if (index < 0) index = 0;
    scrubbing = true;
    try {
      if (index !== selected) selectClip(index);
      if (composed) {
        if (player.readyState) player.currentTime = (frame - origin) / canvas.fps;
      } else {
        const clip = clips[index];
        if (!clip.image) {
          player.pause();
          const seconds = clip.freeze_at ?? clip.start + (frame - starts[index]) / canvas.fps * clip.speed;
          wantedSource = {id: clip.id, seconds};
          flushSourceSeek();
        } else {
          wantedSource = null;
        }
        renderPreviewLayers(frame / canvas.fps);
      }
    } finally {
      scrubbing = false;
    }
  }

  seek.addEventListener('input', () => {
    window.CutgrainWorkbench?.pauseProgram();
    const value = Number(seek.value);
    seekClock.value = time(value / canvas.fps);
    if (frameRequest !== null) cancelAnimationFrame(frameRequest);
    frameRequest = requestAnimationFrame(() => { frameRequest = null; seekTo(value); });
  });
  const chooseClip = selectClip;
  selectClip = index => {
    chooseClip(index);
    if (!scrubbing && length) seekTo(starts[index] || 0);
  };

  renderTimeline = () => {
    let cursor = 0;
    starts = [];
    const elements = clips.map((clip, index) => {
      let row = timelineViews.get(clip);
      if (!row) {
        row = newTimelineRow();
        timelineViews.set(clip, row);
      }
      starts.push(cursor);
      const start = cursor / canvas.fps;
      const overlap = outgoing(clip, index);
      const visibleFrames = Math.max(1, clipFrames(clip.duration) - clipFrames(overlap));
      cursor += visibleFrames;
      const number = String(index + 1).padStart(2, '0');
      mark(row, index, 'Clip ' + (index + 1) + ', starts at ' + start.toFixed(2) + ' seconds, ' + clip.name);
      row.button.style.flexGrow = String(visibleFrames);
      textIfChanged(row.timestamp, number + ' · ' + time(start));
      textIfChanged(row.name, clip.name);
      const transition = overlap ? ' / ' + (config.transitions[clip.transition.type] || clip.transition.type) : '';
      textIfChanged(row.meta, clip.duration.toFixed(2) + 's' + transition);
      return row.button;
    });
    reconcile(track, elements);
    length = cursor;
    trackLane.style.setProperty('--lane-min', Math.max(0, clips.length * 82) + 'px');
    seek.max = String(Math.max(0, cursor - 1));
    seek.disabled = !cursor;
    showFrame(frame);
  };

  window.CutgrainEditorState = {
    timelineFrame: () => frame,
    displayFrame: showFrame,
    seek(value) {
      if (frameRequest !== null) cancelAnimationFrame(frameRequest);
      frameRequest = null;
      seekTo(value);
    },
    clipWithRecipe(source, raw) {
      const result = {...source, ...raw, key: raw.key, audio: source.audio, settings: raw.audio,
        id: source.id, image: source.image, video: source.video, sourceDuration: source.sourceDuration};
      sourceClips.set(result, raw);
      return result;
    },
    layerWithRecipe(collection, source, raw) {
      const {audio, ...spec} = raw;
      const result = {...source, ...spec};
      if (collection === 'audio_tracks') {
        result.settings = audio;
        result.sourceDuration = source.sourceDuration ?? source.duration;
      } else if (Object.hasOwn(raw, 'audio')) {
        result.audio = source.audio;
      }
      const original = sourceLayers.get(source);
      if (original) sourceLayers.set(result, original);
      return result;
    }
  };

  const sourceSummary = renderSummary;
  const title = document.querySelector('.heading h1');
  function labelProject() {
    if (!$('converter').hidden) {
      textIfChanged(title, 'Convert media');
      return;
    }
    const parts = (projectPath || '').split(/[\\/]/);
    const filename = parts.at(-1);
    const name = filename === 'project.json' && parts.length > 1 ? parts.at(-2) : filename?.replace(/\.json$/i, '');
    textIfChanged(title, name || 'Untitled edit');
  }
  renderSummary = () => { sourceSummary(); labelProject(); };
  $('edit-tab').addEventListener('click', labelProject);
  $('convert-tab').addEventListener('click', labelProject);

  renderMedia = () => {
    const elements = clips.map((clip, index) => {
      let row = rowViews.get(clip);
      if (!row) {
        row = newRow(clip);
        rowViews.set(clip, row);
      }
      const number = String(index + 1).padStart(2, '0');
      mark(row, index, 'Select clip ' + (index + 1) + ': ' + clip.name);
      textIfChanged(row.name, clip.name);
      textIfChanged(row.meta, number + ' · ' + clip.duration.toFixed(2) + 's · ' + (clip.image ? 'Photo' : 'Video'));
      return row.button;
    });
    reconcile($('media-list'), elements);
    renderTimeline();
    renderSummary();
  };
})();
