'use strict';
(() => {
  const ui = window.CutgrainWorkbench;
  const {library, source} = ui;
  const imported = new Map();
  const assets = new Map();
  const marks = new Map();
  const dragType = 'application/x-cutgrain-source';
  const rows = new Map();
  const thumbnails = new Map();
  const capturing = new Set();
  let active = null;
  let activePath = null;
  let pendingSeek = null;
  let loading = false;
  let libraryCount = 0;
  let binRevision = 0;
  let stillRestoring = null;

  const bins = document.createElement('div');
  bins.className = 'cg-bin-content';
  bins.innerHTML = [
    '<div class="cg-bin-actions"><button type="button" class="primary" id="cg-import">Import media</button>',
    '<button type="button" class="quiet" id="cg-paste-media" title="Import using local file paths">Paste paths</button></div>',
    '<input type="search" id="cg-media-filter" aria-label="Filter project media" placeholder="Find media" hidden>',
    '<div class="cg-bin-list" id="cg-bin-list" aria-label="Project media"></div>',
    '<p class="hint cg-bin-empty" id="cg-bin-empty">Import video or stills to preview and select what goes into the edit.</p>'
  ].join('');
  ui.recentClips.before(bins);

  source.innerHTML = [
    '<div class="panel-heading"><h2>Source</h2><span class="cg-monitor-mode" id="cg-source-name">No media selected</span></div>',
    '<div class="cg-source-stage"><img id="cg-source-image" alt="Source still" hidden>',
    '<video playsinline preload="metadata" id="cg-source-video" hidden></video>',
    '<div class="cg-source-empty" id="cg-source-empty"><p>Select a file in Project media.</p>',
    '<button type="button" class="quiet" id="cg-source-project">Show project media</button></div></div>',
    '<div class="cg-source-controls">',
    '<div class="cg-source-scrub"><button id="cg-source-play" type="button" title="Play or pause source playback">Play</button>',
    '<input id="cg-source-seek" type="range" min="0" max="0" step="1" value="0" aria-label="Source playhead">',
    '<output id="cg-source-clock" class="mono" for="cg-source-seek">00:00.00</output></div>',
    '<div class="cg-source-range" id="cg-source-range" aria-label="Source range"><span></span></div>',
    '<div class="cg-source-fields">',
    '<div class="cg-source-mark" id="cg-source-in"><button type="button" id="cg-mark-in" title="Mark in (I)">Mark in</button>',
    '<input type="number" step="any" min="0" aria-label="Source in seconds" id="cg-source-in-value" value="0"></div>',
    '<div class="cg-source-mark" id="cg-source-out"><button type="button" id="cg-mark-out" title="Mark out (O)">Mark out</button>',
    '<input type="number" step="any" min="0" aria-label="Source out seconds" id="cg-source-out-value"></div>',
    '<button type="button" class="quiet" id="cg-reset-source">Use full source</button>',
    '<label id="cg-source-still" hidden>Length (s)<input type="number" id="cg-still-length" min="0.1" max="86400" step="any" value="3"></label>',
    '</div>',
    '<div class="cg-source-append"><output id="cg-source-span" class="hint"></output>',
    '<button type="button" id="cg-append" class="primary">Add to timeline</button></div>',
    '<p id="cg-source-status" class="hint" role="status" hidden></p></div>'
  ].join('');

  const list = $('cg-bin-list');
  const video = $('cg-source-video');
  const image = $('cg-source-image');
  const scrub = $('cg-source-seek');
  const clock = $('cg-source-clock');
  const appendButton = $('cg-append');
  const sourceControls = source.querySelector('.cg-source-controls');

  function status(message = '', error = false) {
    const target = $('cg-source-status');
    target.hidden = !message;
    target.textContent = message;
    target.classList.toggle('error', error);
  }
  function lengthOf(media) {
    return Math.max(0, Number(media?.sourceDuration ?? media?.duration) || 0);
  }
  function completeFrames(media) {
    return Math.min(Math.floor(86400 * canvas.fps),
      Math.floor((lengthOf(media) + 1e-8) * canvas.fps));
  }
  function emptyMarks(media) {
    return {start: 0, end: media.image ? null : Math.min(86400, lengthOf(media)), still: 3};
  }
  function mediaMarks() { return active && (marks.get(active.path) || emptyMarks(active)); }
  function clamp(seconds, media) {
    return Math.min(completeFrames(media), Math.max(0, clipFrames(seconds)));
  }
  function span() {
    const setting = mediaMarks();
    if (!setting) return null;
    if (active.image) return {start: 0, end: clipFrames(setting.still)};
    return {start: clamp(setting.start, active), end: clamp(setting.end, active)};
  }
  function inputValue(id, value) {
    const input = $(id);
    if (document.activeElement !== input) input.value = String(Number(value.toFixed(6)));
  }
  function refresh() {
    const picture = active?.image;
    const motion = !!active && !picture;
    const range = span();
    const length = motion ? completeFrames(active) : 0;
    sourceControls.hidden = !active;
    $('cg-source-empty').hidden = !!active;
    $('cg-source-name').textContent = active?.name || 'No media selected';
    $('cg-source-name').title = active?.name || '';
    $('cg-source-in').hidden = $('cg-source-out').hidden = $('cg-reset-source').hidden = !motion;
    $('cg-source-still').hidden = !picture;
    source.querySelector('.cg-source-scrub').hidden = !motion;
    $('cg-source-range').hidden = !motion;
    $('cg-source-play').disabled = scrub.disabled = !motion || !length;
    $('cg-source-play').textContent = video.paused ? 'Play' : 'Pause';
    $('cg-source-play').setAttribute('aria-pressed', String(!video.paused));
    if (motion) {
      scrub.max = String(Math.max(0, length - 1));
      const frame = Math.min(Number(scrub.max), Math.max(0, pendingSeek ?? clipFrames(video.currentTime)));
      scrub.value = String(frame);
      clock.value = time(frame / canvas.fps);
      scrub.setAttribute('aria-valuetext', clock.value + ', frame ' + frame);
      inputValue('cg-source-in-value', range.start / canvas.fps);
      inputValue('cg-source-out-value', range.end / canvas.fps);
      const marked = $('cg-source-range');
      marked.style.setProperty('--range-in', (100 * range.start / Math.max(1, length)) + '%');
      marked.style.setProperty('--range-out', (100 * range.end / Math.max(1, length)) + '%');
    } else if (picture) {
      inputValue('cg-still-length', range.end / canvas.fps);
    }
    const count = range ? range.end - range.start : 0;
    const valid = !!active && count >= minimumClipFrames() && !loading;
    appendButton.disabled = !valid;
    $('cg-source-span').textContent = range ? (count / canvas.fps).toFixed(2) + ' s to add' : '';
    ui.emptyImport.hidden = !!active;
    ui.emptyAdd.hidden = !active;
    ui.emptyAdd.disabled = !valid;
  }

  function flush() {
    if (pendingSeek === null || !video.readyState || !Number.isFinite(video.duration)) return;
    video.currentTime = Math.min(Math.max(0, video.duration - .001), (pendingSeek + .08) / canvas.fps);
    pendingSeek = null;
  }
  function seek(frame) {
    pendingSeek = Math.max(0, Math.min(Number(scrub.max), frame));
    flush();
    refresh();
  }

  function selectMedia(path, activate = true) {
    const previous = active;
    active = assets.get(path) || null;
    activePath = active?.path || null;
    if (previous?.id !== active?.id) {
      pendingSeek = null;
      video.pause();
      video.hidden = !active || active.image;
      image.hidden = !active || !active.image;
      if (active?.image) {
        image.src = mediaURL(active.id);
        video.removeAttribute('src');
        video.load();
      } else if (active) {
        image.removeAttribute('src');
        video.src = mediaURL(active.id);
      } else {
        image.removeAttribute('src');
        video.removeAttribute('src');
        video.load();
      }
    }
    for (const [key, row] of rows) row.setAttribute('aria-pressed', String(key === activePath));
    if (activate) {
      ui.selectMonitor('source');
      ui.showBin(false);
      requestAnimationFrame(() => {
        if (!document.querySelector('dialog[open]')) source.focus({preventScroll: true});
      });
    }
    status();
    refresh();
  }

  function rowFor(media) {
    const row = document.createElement('button');
    row.className = 'cg-bin-row';
    row.type = 'button';
    const icon = document.createElement('span');
    icon.className = 'cg-media-icon';
    icon.setAttribute('aria-hidden', 'true');
    icon.textContent = media.image ? 'STILL' : 'VIDEO';
    const url = media.image ? mediaURL(media.id) : thumbnails.get(media.path);
    if (url) setThumbnail(icon, url);
    const text = document.createElement('span');
    const label = document.createElement('strong');
    label.textContent = media.name;
    const detail = document.createElement('small');
    detail.textContent = media.image ? 'Still image' : time(lengthOf(media));
    text.append(label, detail);
    row.append(icon, text);
    row.title = media.name;
    row.setAttribute('aria-label', 'Open in Source: ' + media.name);
    row.onclick = () => selectMedia(media.path);
    row.draggable = true;
    row.addEventListener('dragstart', event => {
      event.dataTransfer.setData(dragType, media.id);
      event.dataTransfer.effectAllowed = 'copy';
    });
    row.ondblclick = () => (media.image ? appendButton : $('cg-source-play')).focus();
    return row;
  }

  function setThumbnail(icon, url) {
    if (!icon) return;
    const thumbnail = document.createElement('img');
    thumbnail.src = url;
    thumbnail.alt = '';
    thumbnail.loading = 'lazy';
    icon.replaceChildren(thumbnail);
  }

  function captureThumbnail() {
    const media = active;
    if (!media || media.image || thumbnails.has(media.path) || capturing.has(media.path) ||
        !video.videoWidth || !video.videoHeight || thumbnails.size >= 128) return;
    const still = document.createElement('canvas');
    const scale = Math.min(84 / video.videoWidth, 56 / video.videoHeight);
    still.width = Math.max(1, Math.round(video.videoWidth * scale));
    still.height = Math.max(1, Math.round(video.videoHeight * scale));
    try {
      still.getContext('2d').drawImage(video, 0, 0, still.width, still.height);
      capturing.add(media.path);
      still.toBlob(blob => {
        capturing.delete(media.path);
        if (!blob || assets.get(media.path)?.id !== media.id || thumbnails.size >= 128) return;
        const url = URL.createObjectURL(blob);
        thumbnails.set(media.path, url);
        setThumbnail(rows.get(media.path)?.querySelector('.cg-media-icon'), url);
      }, 'image/webp', .78);
    } catch {
      capturing.delete(media.path);
      // The source remains usable if the embedded decoder cannot produce a thumbnail.
    }
  }

  function filterBin() {
    const input = $('cg-media-filter');
    input.hidden = assets.size < 6 && !input.value;
    const phrase = input.value.trim().toLowerCase();
    let matches = 0;
    for (const [path, row] of rows) {
      const match = String(assets.get(path)?.name ?? '').toLowerCase().includes(phrase);
      row.hidden = !match;
      if (match) matches++;
    }
    const empty = $('cg-bin-empty');
    empty.hidden = !!matches;
    empty.textContent = assets.size ? 'No matching media.' :
      'Import video or stills to preview and select what goes into the edit.';
  }

  function syncProject() {
    // The clips use media registrations from the open project. Imported sources stay independent.
    assets.clear();
    for (const [path, media] of imported) assets.set(path, media);
    for (const clip of clips) {
      if (!assets.has(clip.path)) assets.set(clip.path, clip);
    }
    for (const [path, row] of rows) {
      if (!assets.has(path)) {
        row.remove();
        rows.delete(path);
        if (thumbnails.has(path)) {
          URL.revokeObjectURL(thumbnails.get(path));
          thumbnails.delete(path);
        }
      }
    }
    for (const [path, media] of assets) {
      if (!rows.has(path)) {
        const row = rowFor(media);
        rows.set(path, row);
        list.append(row);
      }
    }
    filterBin();
    if (libraryCount !== assets.size) {
      libraryCount = assets.size;
      library.querySelector('.panel-heading h2').title = assets.size + ' sources';
    }
    ui.recentClips.hidden = !clips.length;
    const current = assets.get(activePath);
    if (!current || current.id !== active?.id) selectMedia((current || assets.values().next().value)?.path, false);
    else refresh();
  }

  function reset(preserve, previous = []) {
    ++binRevision;
    if (!preserve) {
      imported.clear();
      marks.clear();
      $('cg-media-filter').value = '';
      activePath = null;
      pendingSeek = null;
    } else {
      for (const [index, original] of previous.entries()) {
        const saved = clips[index];
        if (!saved || original.path === saved.path) continue;
        const settings = marks.get(original.path);
        if (settings) marks.set(saved.path, settings);
        marks.delete(original.path);
        imported.delete(original.path);
        if (original.path === activePath) activePath = saved.path;
      }
    }
    syncProject();
  }

  async function remember(projectPath) {
    const entries = [...assets.keys()].filter(path => imported.has(path) || marks.has(path)).slice(0, 128)
      .map(path => ({path, marks: marks.get(path) || null}));
    try {
      await api('desktop/media-bin', {project: projectPath, entries});
    } catch (error) {
      status('Project media could not be remembered for next time. ' + error.message, true);
    }
  }

  function restore(projectPath) {
    const request = restoreBin(projectPath);
    stillRestoring = request;
    request.finally(() => { if (stillRestoring === request) stillRestoring = null; });
  }

  async function restoreBin(projectPath) {
    const session = binRevision;
    try {
      const {entries} = await api('desktop/media-bin', {project: projectPath});
      if (session !== binRevision) return;
      const mustImport = [];
      for (const entry of entries) {
        if (assets.has(entry.path)) {
          if (entry.marks && !marks.has(entry.path)) marks.set(entry.path, entry.marks);
        } else {
          mustImport.push(entry);
        }
      }
      syncProject();
      for (let i = 0; i < mustImport.length && session === binRevision; i += 4) {
        const batch = mustImport.slice(i, i + 4);
        const candidates = await Promise.allSettled(batch.map(entry => api('import', {paths: [entry.path]})));
        if (session !== binRevision) return;
        for (const [j, result] of candidates.entries()) {
          const media = result.value?.items[0];
          if (!media || (!media.image && !media.video) || imported.has(media.path)) continue;
          imported.set(media.path, media);
          if (batch[j].marks && !marks.has(media.path)) marks.set(media.path, batch[j].marks);
        }
        syncProject();
      }
    } catch {
      // A project opens even when its private media list is missing or unreadable.
    }
  }

  async function importPaths(paths) {
    if (!paths.length) return;
    const result = await api('import', {paths});
    const usable = result.items.filter(item => item.image || item.video);
    if (!usable.length) throw new Error('Choose a video or image. To use an audio file, open Audio in the Inspector.');
    for (const item of usable) imported.set(item.path, item);
    syncProject();
    selectMedia(usable[0].path);
    if (result.items.length !== usable.length) {
      status('Audio-only files can be added from the Audio panel.');
    }
  }

  async function pick() {
    if (loading) return;
    loading = true;
    try {
      const result = await api('pick', {kind: 'media'});
      await importPaths(result.paths);
    } catch (error) {
      notice(error.message, true);
    } finally {
      loading = false;
      refresh();
    }
  }

  function pause() { video.pause(); }
  async function togglePlay() {
    if (video.hidden) return;
    if (!video.paused) { pause(); return; }
    ui.pauseProgram();
    $('rhythm-audio').pause();
    if (video.ended) seek(0);
    try { await video.play(); }
    catch { status('Source playback is unavailable. Enter an in and out time or add the source and render a preview.', true); }
  }

  function setRange(which, value) {
    if (!active || active.image) return;
    const patch = {...mediaMarks()};
    const position = clamp(value, active);
    if (which === 'in') patch.start = position / canvas.fps;
    else patch.end = position / canvas.fps;
    if (clamp(patch.end, active) - clamp(patch.start, active) < minimumClipFrames()) {
      status('Leave at least ' + minimumClipFrames() + ' frames between In and Out.', true);
      return false;
    }
    marks.set(active.path, patch);
    status();
    refresh();
    return true;
  }
  function mark(which) {
    const frame = Number(scrub.value) + (which === 'out' ? 1 : 0);
    setRange(which, frame / canvas.fps);
  }

  function entryFor(media, range) {
    const duration = (range.end - range.start) / canvas.fps;
    const clip = {...media, sourceDuration: lengthOf(media), audio: !!media.audio};
    const recipe = {path: clip.path, name: clip.name, start: range.start / canvas.fps, duration,
      speed: 1, volume: 1, fit: canvas.fit, transition: {type: 'cut', duration: 0}};
    return {clip, recipe};
  }

  async function append() {
    if (!active || appendButton.disabled) return false;
    pause();
    const kept = await ui.perform('append', clips.length, entryFor(active, span()));
    if (!kept && ui.latestTimelineStatus()) status(ui.latestTimelineStatus(), true);
    return kept;
  }

  const originalAddPaths = addPaths;
  addPaths = async (paths, kind = 'media') => {
    if (kind !== 'media') return originalAddPaths(paths, kind);
    if (!paths.length) return;
    const result = await api('import', {paths});
    if (result.items.some(item => !item.image && !item.video)) {
      throw new Error('Choose a video or image. To use audio files, open Audio in the Inspector.');
    }
    const entries = result.items.map(item => entryFor(item, {
      start: 0, end: item.image ? 3 * canvas.fps : completeFrames(item)
    }));
    if (entries.some(item => clipFrames(item.recipe.duration) < minimumClipFrames())) {
      throw new Error('One selected video is shorter than the minimum clip length at this frame rate.');
    }
    if (!await ui.perform('append', clips.length, entries) && ui.latestTimelineStatus()) {
      throw new Error(ui.latestTimelineStatus());
    }
  };

  $('cg-media-filter').addEventListener('input', filterBin);
  $('cg-import').onclick = pick;
  $('cg-paste-media').onclick = () => dialog('Import local media',
    'Enter one full video or image path per line.', '', value => importPaths(splitPaths(value)));
  $('cg-source-project').onclick = () => {
    ui.showBin(true);
    $('cg-import').focus();
  };
  $('cg-source-play').onclick = togglePlay;
  $('cg-mark-in').onclick = () => mark('in');
  $('cg-mark-out').onclick = () => mark('out');
  $('cg-reset-source').onclick = () => {
    if (active) marks.delete(active.path);
    status();
    refresh();
  };
  for (const which of ['in', 'out']) {
    const input = $('cg-source-' + which + '-value');
    input.onchange = () => {
      if (Number.isFinite(input.valueAsNumber)) setRange(which, input.valueAsNumber);
      const next = span();
      if (next) input.value = String(Number(((which === 'in' ? next.start : next.end) / canvas.fps).toFixed(6)));
    };
  }
  $('cg-still-length').onchange = event => {
    const {valueAsNumber} = event.target;
    if (!active?.image || !Number.isFinite(valueAsNumber)) return;
    const frames = Math.max(minimumClipFrames(), Math.min(86400 * canvas.fps, clipFrames(valueAsNumber)));
    marks.set(active.path, {...mediaMarks(), still: frames / canvas.fps});
    event.target.value = String(Number((frames / canvas.fps).toFixed(6)));
    refresh();
  };
  appendButton.onclick = append;
  scrub.oninput = () => { pause(); seek(Number(scrub.value)); };
  for (const event of ['timeupdate', 'pause', 'play', 'ended']) video.addEventListener(event, refresh);
  video.addEventListener('loadedmetadata', () => { flush(); refresh(); });
  video.addEventListener('loadeddata', () => {
    if (typeof video.requestVideoFrameCallback === 'function') {
      video.requestVideoFrameCallback(captureThumbnail);
    } else {
      requestAnimationFrame(() => requestAnimationFrame(captureThumbnail));
    }
  });
  video.addEventListener('error', () => {
    if (active && !active.image) {
      status('Preview unavailable for this source. You can still add it and render the timeline.', true);
    }
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') ui.showBin(false);
  });

  function entryForDrag(id) {
    const media = [...assets.values()].find(item => item.id === id);
    if (!media) return null;
    const settings = marks.get(media.path) || emptyMarks(media);
    const range = media.image ? {start: 0, end: clipFrames(settings.still)}
      : {start: clamp(settings.start, media), end: clamp(settings.end, media)};
    return entryFor(media, range);
  }

  window.CutgrainSourceMonitor = {syncProject, reset, pick, append, togglePlay, pause, mark,
    dragType, entryForDrag, openSource: selectMedia, remember, restore,
    waitForRestoredMedia: () => stillRestoring};
})();
