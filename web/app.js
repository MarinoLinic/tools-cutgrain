'use strict';
const $ = id => document.getElementById(id);
const token = location.hash.slice(1);
let config, clips = [], texts = [], music = null, selected = -1, currentJob = null;
let convertSource = null, projectPath = null, dirty = false, revision = 0, renderedRevision = -1;
let renderedSelection = null;
let suppressDirty = false;
let effects = {}, overlays = [], audioTracks = [], annotations = [], markers = [];
let rhythmGrid = null;
let addingGraphic = false;
let assetPreviewMarkup = '';
let textPreviewMarkup = '';
let previewedVideo = null;
let previewedSourceStart = 0;
let editDraftPending = false;
const rhythm = {key: '', pending: '', result: null, audit: null, encoded: null, previousEncoded: null, pendingEncoded: null,
  cue: null, at: 0, hit: null, windowStart: 0, cut: null, raf: 0, followVideo: false};
const rhythmLimit = 600;
const rhythmLabels = {hierarchy: 'musical event', downbeat: 'bar start', beat: 'beat', subbeat: 'subbeat',
  syncopation: 'off-grid attack', onsets: 'attack', harmonic: 'harmonic attack', percussive: 'percussion attack',
  between: 'between events', outside: 'outside analysis'};
const rhythmColors = {downbeat: '#ffd189', beat: '#a5e4d2', subbeat: '#899aa6', syncopation: '#c7a0d4',
  onsets: '#ffc46b', harmonic: '#ebbaec', percussive: '#94dbc1'};
const maximumAccentSeconds = 8;
let drawingOutline=false, outlinePoints=[];
const motionCurves={linear:'Linear',smooth:'Smooth',fast:'Fast middle','ease-in':'Accelerate','ease-out':'Decelerate','reference-in':'Measured entry','reference-out':'Measured exit'};
const canvas = {width: 854, height: 480, fps: 30, fit: 'cover'};
const mediaURL = (id, download = false) => `/media?id=${encodeURIComponent(id)}&token=${encodeURIComponent(token)}${download ? '&download=1' : ''}`;
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num = (id, fallback = 0) => $(id).value === '' ? fallback : Number($(id).value);
const time = seconds => {
  const centiseconds = Math.round(Math.max(0, seconds) * 100);
  return `${String(Math.floor(centiseconds / 6000)).padStart(2, '0')}:${(centiseconds % 6000 / 100).toFixed(2).padStart(5, '0')}`;
};
const outgoing = (clip, i) => i < clips.length - 1 && clip.transition.type !== 'cut' ? clip.transition.duration : 0;
function clipFrames(seconds) {
  const frames = seconds * canvas.fps, lower = Math.floor(frames);
  return frames - lower === .5 ? lower + lower % 2 : Math.round(frames);
}
const minimumClipFrames = () => Math.max(1, clipFrames(.1));
const clipTime = index => clips.slice(0, index).reduce((n, c, i) => n + Math.max(1, clipFrames(c.duration)) - clipFrames(outgoing(c, i)), 0) / canvas.fps;
const total = () => Math.round(clipTime(clips.length) * 1e6) / 1e6;
const overlaySpec = ({id, image, video, audio, duration, sourceDuration, ...overlay}) => ({
  ...overlay, end: overlay.end == null ? total() : Math.min(overlay.end, total())
});

async function api(path, data) {
  const r = await fetch('/api/' + path, {method: data === undefined ? 'GET' : 'POST',
    headers: {'X-VT-Token': token, ...(data === undefined ? {} : {'Content-Type': 'application/json'})},
    body: data === undefined ? undefined : JSON.stringify(data)});
  const result = await r.json();
  if (!r.ok) throw new Error(result.error || 'Request failed');
  return result;
}
function notice(message, error = false) {
  $('notice').hidden = !message;
  $('notice').classList.toggle('error', error);
  $('notice').textContent = message;
}
function act(id, callback) {
  $(id).addEventListener('click', async () => {try {await callback();} catch(e) {notice(e.message, true);}});
}
function changed() {
  if (suppressDirty) return;
  dirty = true; revision++;
  $('save-project').textContent = 'Save project ·';
  renderSummary();
  renderPreview();
}
function project() {
  return {version: 1, markers:markers.map(marker=>({...marker})), annotations:annotations.map(a=>({...a})), effects: {...effects}, overlays: overlays.map(overlaySpec), audio_tracks: audioTracks.map(({id,image,video,audio:hasAudio,sourceDuration,...o})=>({...o,audio:o.settings||{},settings:undefined})), export:{filename:$("export-name").value,quality:num("export-quality",20),codec:$("export-codec").value,audio_bitrate:num("export-audio-bitrate",192)}, canvas: {...canvas}, clips: clips.map(c => ({path:c.path, duration:c.duration,
    key:c.key, freeze_at:c.freeze_at, crop:c.crop, keyframes:c.keyframes, audio:c.settings||{}, name:c.name, start:c.start, speed:c.speed, volume:c.volume, motion:c.motion, effects:{...c.effects}, fit:c.fit, transition:{...c.transition}})),
    texts: texts.filter(t => t.text.trim()).map(t => ({...t, end:t.end == null ? total() : Math.min(t.end,total())})),
    ...(rhythmGrid ? {rhythm_grid: rhythmGrid} : {}),
    ...(music ? {music:{name:music.name, path:music.path, start:music.start, volume:music.volume, fade_in:music.fade_in, fade_out:music.fade_out, loop:music.loop, duck:!!music.duck}} : {})};
}
function renderSummary() {
  $('summary').textContent = clips.length ? `${clips.length} ${clips.length === 1 ? 'clip' : 'clips'} · ${total().toFixed(2)} seconds${dirty ? ' · unsaved' : ''}` : 'Start with a photo or video';
  $('timeline-duration').textContent = time(total());
  $('canvas-label').textContent = `${canvas.width} × ${canvas.height} · ${canvas.fps} fps`;
  $('media-count').textContent = clips.length;
  $('empty-library').hidden = !!clips.length;
  $('export-button').disabled = !clips.length || !!currentJob;
  $('export-audio-setting').hidden = !['mp4', 'mov', 'mkv'].includes($('export-format').value);
  $('preview-button').disabled = !clips.length || !!currentJob;
  updateReviewControls();
  renderRhythm();
  renderGraphicShelf();
  refreshTimedEffectControls();
  updateSharedEdits();
}
function renderMedia() {
  $('media-list').innerHTML = clips.map((c, i) => `<button class="media-card ${i === selected ? 'selected' : ''}" data-select="${i}" aria-label="Select clip ${i+1}: ${esc(c.name)}" aria-pressed="${i === selected}">${c.image ? `<img src="${mediaURL(c.id)}" alt="" loading="lazy">` : `<video src="${mediaURL(c.id)}" preload="metadata" muted></video>`}<span><strong>${esc(c.name)}</strong><small>${String(i+1).padStart(2,'0')} · ${c.duration.toFixed(2)}s · ${c.image ? 'PHOTO' : 'VIDEO'}</small></span></button>`).join('');
  $('media-list').querySelectorAll('[data-select]').forEach(b => b.onclick = () => selectClip(Number(b.dataset.select)));
  renderTimeline();
  renderSummary();
}
function renderTimeline() {
  $('timeline-track').innerHTML = clips.map((c, i) => {
    const start = clipTime(i);
    return `<button class="timeline-clip ${i === selected ? 'selected' : ''}" style="width:${Math.max(115, c.duration*50)}px" data-select="${i}" aria-label="Clip ${i+1}, starts at ${start.toFixed(2)} seconds, ${esc(c.name)}"><span class="clip-number">${String(i+1).padStart(2,'0')} · ${time(start)}</span><strong>${esc(c.name)}</strong><small>${c.duration.toFixed(2)}s${outgoing(c,i) ? ' / '+esc(config.transitions[c.transition.type]) : ''}</small></button>`;
  }).join('');
  $('timeline-track').querySelectorAll('[data-select]').forEach(b => b.onclick = () => selectClip(Number(b.dataset.select)));
}
function selectClip(i) {
  selected = i;
  $('rhythm-alignment-feedback').textContent = '';
  editStatus('cut-status');
  transitionMessage();
  renderMedia();
  renderInspector();
  renderPreview();
}
function editStatus(id, message = '', error = false) {
  const status = $(id);
  status.textContent = message;
  status.hidden = !message;
  status.classList.toggle('error', error);
}

function updateSharedEdits() {
  if (!config.shared_edits) return;
  const hasCut = selected >= 0 && selected + 1 < clips.length;
  $('cut-trim').hidden = !hasCut;
  if (hasCut) {
    $('cut-label').textContent = (selected + 1) + '. ' + clips[selected].name + ' \u2192 ' + (selected + 2) + '. ' + clips[selected + 1].name;
    $('cut-frame').textContent = 'f' + clipFrames(clipTime(selected + 1));
  }
  $('cut-earlier').disabled = $('cut-later').disabled = !hasCut || editDraftPending;
  $('cut-review').disabled = !hasCut || !!currentJob || editDraftPending;
  const hasTarget = !!clips.length && ($('recipe-scope').value === 'movie' || !!clips[selected]);
  $('recipe-current').disabled = $('recipe-apply').disabled = !hasTarget || editDraftPending;
  $('recipe-preview').disabled = !hasTarget || !!currentJob || editDraftPending;
}

async function requestEditDraft(operation) {
  const expected = revision;
  const result = await api('edit-draft', {project: project(), operation});
  if (revision !== expected) throw new Error('The project changed while checking this edit. Try again.');
  return result.project;
}

async function commitRoll(index, deltaFrames) {
  if (!clips[index + 1]) throw new Error('Select an outgoing clip with a clip after it.');
  const accepted = await requestEditDraft({
    op: 'roll_cut', target: {collection: 'clips', index: index + 1}, delta_frames: deltaFrames
  });
  for (const i of [index, index + 1]) {
    if (window.CutgrainEditorState) {
      clips[i] = window.CutgrainEditorState.clipWithRecipe(clips[i], accepted.clips[i]);
    } else {
      const {duration, start, keyframes, effects: editedEffects} = accepted.clips[i];
      Object.assign(clips[i], {duration, start, keyframes, effects: editedEffects});
    }
  }
  changed();
  renderMedia();
  renderInspector();
}

function previewEditWindow(raw, startFrame, endFrame, draft = false) {
  const end = Math.min(clipFrames(total()), endFrame);
  return startJob({kind: 'preview', project: raw, start: Math.max(0, startFrame) / canvas.fps,
    end: end / canvas.fps, draft}, true);
}

function initSharedEdits() {
  if (!config.shared_edits) return;
  $('effect-recipes').hidden = false;
  const templates = config.effect_templates;
  const recipe = $('recipe-json');
  const scope = $('recipe-scope');
  const template = $('recipe-template');
  const visualFields = [
    ['preset', $('recipe-look')], ['grain', $('recipe-grain')],
    ['contrast', $('recipe-contrast')], ['saturation', $('recipe-saturation')]
  ];
  for (const [key, label] of Object.entries(config.effects)) $('recipe-look').add(new Option(label, key));
  const syncFields = value => {
    for (const [key, input] of visualFields) input.value = value[key] ?? '';
  };
  const loadRecipe = value => {
    recipe.value = JSON.stringify(value, null, 2);
    syncFields(value);
    editStatus('recipe-status');
  };
  const readRecipe = () => {
    try {
      const value = JSON.parse(recipe.value);
      if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error();
      return value;
    } catch {
      throw new Error('Enter a JSON object with effect settings.');
    }
  };
  const action = (id, status, callback) => {
    $(id).onclick = async () => {
      if (editDraftPending) return;
      editDraftPending = true;
      editStatus(status);
      updateSharedEdits();
      try { await callback(); }
      catch (error) { editStatus(status, error.message, true); }
      finally { editDraftPending = false; updateSharedEdits(); }
    };
  };
  for (const [id, delta] of [['cut-earlier', -1], ['cut-later', 1]]) {
    action(id, 'cut-status', async () => {
      const index = selected;
      await commitRoll(index, delta);
      if (selected === index) editStatus('cut-status', 'Cut moved to frame ' + clipFrames(clipTime(index + 1)) + '.');
    });
  }
  action('cut-review', 'cut-status', () => {
    const start = clipFrames(clipTime(selected + 1));
    const overlap = clipFrames(outgoing(clips[selected], selected));
    return previewEditWindow(project(), start - 6, start + overlap + 6);
  });
  for (const [key, entry] of Object.entries(templates)) template.add(new Option(entry.label, key));
  const setCustom = () => { template.value = ''; editStatus('recipe-status'); };
  template.onchange = () => { if (template.value) loadRecipe(templates[template.value].effects); };
  scope.onchange = () => { editStatus('recipe-status'); updateSharedEdits(); };
  recipe.oninput = () => {
    setCustom();
    try { syncFields(readRecipe()); } catch { /* Allow incomplete JSON during typing. */ }
  };
  for (const [key, input] of visualFields) {
    input.onchange = () => {
      try {
        const value = readRecipe();
        if (!input.checkValidity()) throw new Error(input.validationMessage);
        if (!input.value) delete value[key];
        else value[key] = input.type === 'number' ? input.valueAsNumber : input.value;
        setCustom();
        loadRecipe(value);
      } catch (error) { editStatus('recipe-status', error.message, true); }
    };
  }
  $('recipe-current').onclick = () => {
    setCustom();
    loadRecipe((scope.value === 'movie' ? effects : clips[selected]?.effects) || {});
  };
  $('recipe-file').onchange = async event => {
    const file = event.target.files[0];
    if (!file) return;
    try {
      if (file.size > 65536) throw new Error('Choose an effect recipe under 64 KiB.');
      const value = JSON.parse(await file.text());
      if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('Choose a JSON object with effect settings.');
      setCustom();
      loadRecipe(value);
    } catch (error) { editStatus('recipe-status', error.message, true); }
    finally { event.target.value = ''; }
  };
  $('recipe-download').onclick = () => {
    try {
      const url = URL.createObjectURL(new Blob([JSON.stringify(readRecipe(), null, 2) + '\n'], {type: 'application/json'}));
      const link = document.createElement('a');
      link.href = url;
      link.download = (template.value || 'cutgrain-effects') + '.json';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { editStatus('recipe-status', error.message, true); }
  };
  for (const [id, preview] of [['recipe-apply', false], ['recipe-preview', true]]) {
    action(id, 'recipe-status', async () => {
      const clip = selected;
      const isMovie = scope.value === 'movie';
      const target = isMovie ? {collection: 'movie'} : {collection: 'clips', index: clip + 1};
      const patch = readRecipe();
      const accepted = await requestEditDraft({op: 'set_effects', target, effects: patch});
      if (preview) {
        const first = isMovie ? 0 : clipFrames(clipTime(clip));
        const last = isMovie ? clipFrames(total()) : first + clipFrames(clips[clip].duration);
        const acceptedEffects = isMovie ? accepted.effects : accepted.clips[clip].effects;
        const accent = patch.accents?.length ? acceptedEffects.accents[0] : null;
        const focus = first + (accent ? clipFrames(Number(accent.start)) : 0);
        const span = clipFrames(Math.max(3, accent ? Number(accent.duration || 0) + .5 : 3));
        await previewEditWindow(accepted, Math.max(first, focus - 6), Math.min(last, focus + span), true);
        editStatus('recipe-status', 'Draft preview requested.');
        return;
      }
      if (isMovie) {
        effects = accepted.effects;
        renderEffectControls('global-effects', effects);
      } else {
        clips[clip].effects = accepted.clips[clip].effects;
        renderInspector();
      }
      changed();
      editStatus('recipe-status', 'Recipe applied. Save the project to keep it.');
    });
  }
  loadRecipe({});
  updateSharedEdits();
}

function updateReviewControls() {
  const hasMarker = $('marker-select').value !== '';
  $('add-marker').disabled = !clips.length || hasMarker || markers.length >= 128;
  $('update-marker').disabled = !hasMarker || !clips.length;
  $('remove-marker').disabled = !hasMarker;
  $('preview-marker').disabled = !hasMarker || !clips.length || !!currentJob;
  $('preview-range').disabled = !clips.length || !!currentJob;
  $('marker-time').placeholder = String(roundSeconds(clipTime(Math.max(0, selected))));
  $('range-end').placeholder = String(Math.min(total(), num('range-start') + 5));
}
const roundSeconds = value => Math.round(value * 1e6) / 1e6;
function selectMarker() {
  const marker = $('marker-select').value === '' ? null : markers[Number($('marker-select').value)];
  $('marker-time').value = marker?.time ?? '';
  $('marker-label').value = marker?.label ?? '';
  updateReviewControls();
}
function renderMarkers(active) {
  markers.sort((a, b) => a.time - b.time);
  const select = $('marker-select');
  select.replaceChildren(new Option('New marker', ''), ...markers.map((marker, i) =>
    new Option(`${time(marker.time)} · ${marker.label}`, i)));
  select.value = active ? String(markers.indexOf(active)) : '';
  selectMarker();
}
function resetTimelineReview() {
  $('timeline-review').open = !!markers.length;
  $('timeline-error').hidden = true;
  rhythm.cut = null;
  $('rhythm-anchor').value = 'start';
  $('range-start').value = 0;
  $('range-end').value = '';
  $('graphic-placement').value = 'preset';
  graphicStatus();
  transitionMessage();
  renderMarkers(markers[0]);
}
function initTimelineReview() {
  const localAction = (id, callback) => {
    $(id).onclick = async () => {
      const error = $('timeline-error');
      error.hidden = true;
      try { await callback(); }
      catch (e) { error.textContent = e.message; error.hidden = false; }
    };
  };
  const writeMarker = index => {
    const label = $('marker-label').value.trim();
    const at = num('marker-time', clipTime(Math.max(0, selected)));
    if (!label) throw new Error('Enter a label for the marker.');
    if (!Number.isFinite(at) || at < 0 || at >= clipTime(clips.length)) {
      throw new Error('Place the marker before the movie ends.');
    }
    const marker = {...markers[index], time: at, label};
    if (index === undefined) markers.push(marker);
    else markers[index] = marker;
    renderMarkers(marker);
    changed();
  };
  const preview = async options => {
    const raw = project();
    await api('validate', {project: raw});
    await startJob({kind: 'preview', project: raw, ...options}, true);
  };
  $('marker-select').onchange = selectMarker;
  $('range-start').addEventListener('input', updateReviewControls);
  localAction('add-marker', () => writeMarker());
  localAction('update-marker', () => writeMarker(Number($('marker-select').value)));
  localAction('remove-marker', () => {
    markers.splice(Number($('marker-select').value), 1);
    renderMarkers();
    changed();
  });
  localAction('preview-marker', () => preview({marker: Number($('marker-select').value) + 1}));
  localAction('preview-range', () => {
    const start = num('range-start'), end = num('range-end', Math.min(total(), start + 5));
    if (!(start >= 0 && end <= total() && start < end)) {
      throw new Error('Choose a start and end inside the timeline.');
    }
    return preview({start, end});
  });
}
function rhythmRequest() {
  if (!music) return null;
  const duration = clipTime(clips.length) || Math.min(30, Math.max(.1, music.duration - music.start));
  return {kind: 'rhythm', source_id: music.id, start: music.start, duration: Math.min(rhythmLimit, duration),
    fps: canvas.fps, loop: !!music.loop, grid: rhythmGrid};
}
function showRhythmGrid() {
  $('rhythm-bpm').value = rhythmGrid?.bpm ?? '';
  $('rhythm-downbeat').value = rhythmGrid?.downbeat ?? '';
  $('rhythm-meter').value = rhythmGrid?.beats_per_bar ?? 4;
}
function rhythmMessage(message = '') {
  $('rhythm-error').textContent = message;
  $('rhythm-error').hidden = !message;
}
function clearRhythm() {
  const audio = $('rhythm-audio');
  audio.pause();
  audio.removeAttribute('src');
  audio.load();
  rhythm.result = null;
  rhythm.audit = null;
  rhythm.encoded = null;
  rhythm.previousEncoded = null;
  rhythm.pendingEncoded = null;
  rhythm.cue = null;
  rhythm.at = 0;
  rhythm.hit = null;
  rhythm.followVideo = false;
  rhythm.windowStart = 0;
  $('rhythm-zoom').value = '0';
  $('rhythm-band').value = 'mix';
  $('rhythm-marker-label').value = '';
  $('rhythm-cue-action').value = '';
  $('rhythm-cue-timing').hidden = true;
  $('rhythm-cue-offset').value = '0';
  $('rhythm-cue-tolerance').value = '1';
  $('rhythm-cue-phase').value = 'start';
  $('rhythm-feedback').textContent = '';
  $('rhythm-alignment-feedback').textContent = '';
  rhythmMessage();
}
function finishRhythm(data, result, error = '', cancelled = false) {
  const key = JSON.stringify(data);
  if (rhythm.pending === key) rhythm.pending = '';
  if (key !== JSON.stringify(rhythmRequest())) { renderRhythm(); return; }
  if (result) {
    rhythm.result = result;
    rhythm.at = result.offset;
    rhythm.windowStart = result.offset;
    $('rhythm-kind').value = result.hierarchy.events.length ? 'hierarchy' : 'onsets';
    $('rhythm-audio').src = mediaURL(result.id);
  }
  renderRhythm();
  if (cancelled) $('rhythm-status').textContent = 'Analysis canceled.';
  else if (error) rhythmMessage(error);
}
function renderRhythm() {
  const request = rhythmRequest(), key = JSON.stringify(request);
  if (key !== rhythm.key) { clearRhythm(); rhythm.key = key; }
  const result = rhythm.result, pending = !!rhythm.pending;
  const status = $('rhythm-status');
  status.title = '';
  $('rhythm-add-music').hidden = !!request;
  $('rhythm-analyze').hidden = !request || pending;
  $('rhythm-analyze').disabled = !!currentJob;
  $('rhythm-analyze').textContent = result ? 'Analyze again' : 'Analyze soundtrack';
  $('rhythm-cancel').hidden = !pending;
  $('rhythm-cancel').disabled = !currentJob;
  $('rhythm-result').hidden = !result;
  $('rhythm-grid-settings').hidden = !request;
  $('rhythm-grid-at').disabled = !result || pending;
  if (!request) { status.textContent = 'Add music to see beats and cuts together.'; return; }
  $('rhythm-audio').volume = Math.max(0, Math.min(1, music.volume));
  if (pending) { status.textContent = 'Analyzing soundtrack…'; return; }
  if (!result) { status.textContent = music.name; return; }
  const pulse = result.hierarchy.pulse_bpm;
  const tempo = pulse ? `${rhythmGrid?.bpm ? 'Set to ' : 'About '}${Math.round(pulse)} BPM · ${result.hierarchy.beats_per_bar} beats per bar` : 'No steady pulse detected';
  const alternatives = result.alternate_tempos_bpm || [];
  status.title = alternatives.length ? `Other possible tempos: ${alternatives.map(value => Math.round(value)).join(', ')} BPM` : '';
  status.textContent = `${tempo}${clipTime(clips.length) > rhythmLimit ? ' · first 10:00 of the edit' : ''}`;
  renderRhythmCuts();
  drawRhythm();
  renderRhythmPosition();
  renderRhythmAudit();
  renderRhythmEncoded();
}
function rhythmWindow(center = false) {
  const start = rhythm.result.offset, end = start + rhythm.result.duration;
  const span = Math.min(Number($('rhythm-zoom').value) || rhythm.result.duration, rhythm.result.duration);
  if (center) rhythm.windowStart = rhythm.at - span / 2;
  if (rhythm.at < rhythm.windowStart) rhythm.windowStart = rhythm.at;
  else if (rhythm.at > rhythm.windowStart + span) rhythm.windowStart = rhythm.at;
  rhythm.windowStart = Math.max(start, Math.min(end - span, rhythm.windowStart));
  return {start: rhythm.windowStart, end: rhythm.windowStart + span, span};
}
function rhythmEvents() {
  const kind = $('rhythm-kind').value;
  const events = rhythm.result.hierarchy.events;
  if (rhythm.result.lanes?.[kind]) return rhythm.result.lanes[kind].events;
  if (kind === 'onsets') return rhythm.result.onsets;
  if (kind === 'hierarchy') return events;
  return events.filter(event => event.kind === kind || kind === 'beat' && event.kind === 'downbeat');
}
function rhythmEventName(event) { return rhythmLabels[event?.kind || $('rhythm-kind').value]; }
function rhythmFrame() { return rhythm.hit?.frame ?? clipFrames(rhythm.at); }
function composedPlayback() { return renderedRevision === revision && !!$('player').dataset.rendered; }
function renderRhythmCuts() {
  const list = $('rhythm-cut');
  const end = rhythm.result.offset + rhythm.result.duration;
  const labels = clips.slice(0, -1).filter((_, index) => clipTime(index + 1) < end).map((clip, index) =>
    `${index + 1} → ${index + 2} · ${clips[index + 1].name} · ${config.transitions[clip.transition.type]}`);
  const last = labels.length - 1;
  rhythm.cut = Math.min(Math.max(0, selected), last);
  if (list.dataset.labels !== JSON.stringify(labels)) {
    list.dataset.labels = JSON.stringify(labels);
    const emptyLabel = clips.length < 2 ? 'Add two clips to align a cut' : 'No boundary in the analyzed range';
    list.replaceChildren(...(labels.length ? labels.map((label, index) => new Option(label, index)) : [new Option(emptyLabel, '')]));
  }
  list.disabled = !labels.length;
  list.value = labels.length ? String(rhythm.cut) : '';
  $('rhythm-anchor-label').hidden = !clips[rhythm.cut] || !outgoing(clips[rhythm.cut], rhythm.cut);
}
function rhythmBoundary() {
  const index = rhythm.cut, clip = clips[index];
  if (!clip || index >= clips.length - 1) return null;
  const first = clipFrames(clipTime(index + 1));
  const overlap = clipFrames(outgoing(clip, index));
  const mode = $('rhythm-anchor').value;
  const frame = first + (mode === 'end' ? overlap : mode === 'middle' ? Math.floor(overlap / 2) : 0);
  const label = overlap ? `Transition ${mode === 'middle' ? 'midpoint' : mode}` : 'Cut';
  return {index, frame, time: frame / canvas.fps, start: first / canvas.fps,
    end: (first + overlap) / canvas.fps, label};
}
function drawRhythm(center = false) {
  if (!rhythm.result) return;
  const plot = $('rhythm-plot'), {width, height} = plot.getBoundingClientRect();
  if (!width || !height) return;
  const {start, end, span} = rhythmWindow(center);
  const band = $('rhythm-band').value;
  const kind = $('rhythm-kind').value;
  const laneSelected = !!rhythm.result.lanes?.[kind];
  document.querySelectorAll('[data-grid-key]').forEach(key => { key.hidden = laneSelected; });
  for (const lane of ['harmonic', 'percussive']) $('rhythm-key-' + lane).hidden = kind !== lane;
  const envelope = rhythm.result.lanes?.[band]?.waveform ?? rhythm.result.band_waveforms?.[band] ?? rhythm.result.waveform;
  const waveform = span <= 12 ? envelope.detail ?? envelope : envelope;
  const overview = $('rhythm-kind').value === 'hierarchy' && span > 18;
  const surface = $('rhythm-waveform'), ctx = surface.getContext('2d'), scale = window.devicePixelRatio || 1;
  surface.width = Math.round(width * scale);
  surface.height = Math.round(height * scale);
  ctx.scale(scale, scale);
  const projectX = value => (value - start) / span * width;
  const ticks = width >= 480 ? 5 : 3;
  const tickTimes = Array.from({length: ticks}, (_, i) => start + i * span / (ticks - 1));
  $('rhythm-ruler').replaceChildren(...tickTimes.map(value => {
    const tick = document.createElement('span');
    tick.textContent = time(value);
    return tick;
  }));
  ctx.fillStyle = '#433b34';
  for (const value of tickTimes) ctx.fillRect(projectX(value), 0, 1, height);
  const middle = (height + 20) / 2;
  ctx.fillRect(0, middle, width, 1);
  ctx.fillStyle = {mix: '#bb9b83', bass: '#84a9b7', mid: '#c8a382', high: '#b9a6c4',
    harmonic: '#c49bc4', percussive: '#8ac1ad'}[band];
  const first = Math.max(0, Math.floor((start - waveform.start) / waveform.step));
  const last = Math.min(waveform.peaks.length, Math.ceil((end - waveform.start) / waveform.step));
  const barWidth = Math.max(.75, waveform.step / span * width * .80);
  for (let i = first; i < last; i++) {
    const amplitude = waveform.peaks[i] * (middle - 30);
    if (amplitude > 0) ctx.fillRect(projectX(waveform.start + i * waveform.step), middle - amplitude, barWidth, 2 * amplitude);
  }
  for (const event of rhythmEvents()) {
    if (event.time < start || event.time > end) continue;
    const isHit = event === rhythm.hit, x = projectX(event.time);
    const minor = ['subbeat', 'syncopation'].includes(event.kind);
    if (overview && minor && !isHit) continue;
    const markHeight = event.kind === 'downbeat' ? 10 : minor ? 4 : 7;
    ctx.fillStyle = rhythmColors[event.kind ?? 'onsets'];
    ctx.fillRect(x - 1, 25 - markHeight, 3, markHeight);
    ctx.globalAlpha = isHit ? 1 : event.kind === 'downbeat' ? .7 : .37;
    ctx.fillRect(x, 25, isHit ? 2 : 1, minor && !isHit ? 19 : height - 29);
    ctx.globalAlpha = 1;
  }
  for (const marker of markers) {
    if (marker.time < start || marker.time > end) continue;
    ctx.fillStyle = '#9eb6e4';
    ctx.fillRect(projectX(marker.time), height - 6, 3, 6);
  }
  clips.slice(0, -1).forEach((clip, index) => {
    const at = clipTime(index + 1);
    const overlap = clipFrames(outgoing(clip, index)) / canvas.fps;
    if (at + overlap < start || at > end) return;
    const x = projectX(at), isCut = index === rhythm.cut;
    ctx.fillStyle = isCut ? '#ffd2af' : '#d48260';
    ctx.fillRect(x, 2, Math.max(isCut ? 3 : 2, overlap / span * width), 12);
  });
  const boundary = rhythmBoundary();
  if (boundary && boundary.time >= start && boundary.time <= end) {
    ctx.strokeStyle = '#ffd2af';
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(projectX(boundary.time), 14);
    ctx.lineTo(projectX(boundary.time), height);
    ctx.stroke();
  }
}
function renderRhythmPosition(clockOnly = false) {
  if (!rhythm.result) return;
  const {start, end, span} = rhythmWindow();
  const seek = $('rhythm-seek');
  seek.max = end;
  seek.min = start;
  seek.value = rhythm.at;
  const frame = rhythmFrame();
  const display = `${time(rhythm.at)} · f${frame}`;
  $('rhythm-clock').textContent = display;
  seek.setAttribute('aria-valuetext', rhythm.hit ? `${rhythmEventName(rhythm.hit)} at ${display}` : display);
  $('rhythm-cursor').style.left = `${100 * (rhythm.at - start) / span}%`;
  if (clockOnly) return;
  renderGraphicShelf();
  refreshTimedEffectControls();
  const audio = $('rhythm-audio'), name = rhythmEventName(), boundary = rhythmBoundary();
  const events = rhythmEvents(), hasEvents = !!events.length;
  const playing = !audio.paused || (composedPlayback() && !$('player').paused);
  $('rhythm-play').textContent = audio.paused ? 'Play soundtrack' : 'Pause soundtrack';
  $('rhythm-play').disabled = !Number.isFinite(audio.duration) || !!audio.error;
  for (const [id, direction, available] of [['rhythm-previous', 'Previous', events.some(e => e.time < rhythm.at - .0005)],
    ['rhythm-next', 'Next', events.some(e => e.time > rhythm.at + .0005)]]) {
    $(id).setAttribute('aria-label', `${direction} ${name}`);
    $(id).title = `${direction} ${name}`;
    $(id).disabled = !available && !playing;
  }
  $('rhythm-nearest').textContent = `Find nearest ${name}`;
  $('rhythm-nearest').disabled = !hasEvents || !boundary;
  $('rhythm-snap-attack').hidden = rhythm.hit?.attack_time == null || Math.abs(rhythm.hit.attack_time - rhythm.hit.time) < .0005;
  $('rhythm-snap-attack').disabled = playing;
  $('rhythm-align').disabled = !boundary || boundary.frame === frame || playing || !!currentJob;
  $('rhythm-preview').disabled = !boundary || !!currentJob;
  $('rhythm-add-marker').disabled = !clips.length || frame >= clipFrames(clipTime(clips.length)) || markers.length >= 128 || playing;
  const shift = boundary ? frame - boundary.frame : 0;
  const location = boundary ? `${boundary.label} at ${time(boundary.time)} · frame ${boundary.frame}.` : '';
  const motion = boundary && [clips[boundary.index], clips[boundary.index + 1]].some(clip => clip.keyframes?.length);
  const proposal = boundary && shift ? ` Move ${Math.abs(shift)} ${Math.abs(shift) === 1 ? 'frame' : 'frames'} ${shift > 0 ? 'later' : 'earlier'}.${motion ? ' Camera moves follow the new clip lengths.' : ''}` : '';
  const matchedAttack = rhythm.hit?.attack_time == null ? '' : `, attack at ${time(rhythm.hit.attack_time)}`;
  const measuredLane = !!rhythm.result.lanes?.[rhythm.hit?.kind];
  const match = rhythm.hit ? ` ${rhythmEventName(rhythm.hit)} at ${time(rhythm.hit.time)}${matchedAttack || (rhythm.hit.kind && !measuredLane ? ' (grid estimate)' : '')}.` : '';
  $('rhythm-alignment').textContent = location + (playing ? '' : match + proposal);
}
function renderRhythmAudit() {
  const audit = rhythm.audit, fresh = audit?.revision === revision;
  $('rhythm-audit-results').hidden = !fresh;
  $('rhythm-run-audit').disabled = !clips.length || !!currentJob || !!rhythm.checking;
  const summary = $('rhythm-audit-summary');
  $('rhythm-cue-focus').hidden = !fresh || !rhythm.cue;
  $('rhythm-preview-cue').disabled = !!currentJob;
  $('rhythm-cue-focus-label').textContent = rhythm.cue?.label || '';
  if (!fresh) {
    summary.textContent = rhythm.checking ? 'Checking cut and cue timing…' : audit ? 'The edit changed. Check timing again.' : '';
    return;
  }
  const {cue_count: marked, cue_matches: met, cuts_by_kind: kinds} = audit.report.summary;
  const lane = $('rhythm-kind').value;
  const matches = audit.report.summary.measured_attacks?.[lane];
  const timing = matches
    ? `${matches.exact} cuts on ${rhythmLabels[lane]} frames · ${matches.within_one_frame} within one frame`
    : `Grid · ${kinds.downbeat + kinds.beat} cuts on main beats · ${kinds.subbeat + kinds.syncopation} on optional accents · ${kinds.between} between events${kinds.outside ? ` · ${kinds.outside} outside analysis` : ''}`;
  summary.textContent = `${marked ? `${met} of ${marked} cues met` : 'No expected actions marked'} · ${timing}`;
}
function putRhythmAudit(report) {
  const row = (title, detail, tag, status, jump) => {
    const li = document.createElement('li');
    const button = document.createElement('button');
    button.className = 'quiet';
    button.onclick = jump;
    const description = document.createElement('span');
    const name = document.createElement('strong');
    name.textContent = title;
    const info = document.createElement('small');
    info.textContent = detail;
    description.append(name, info);
    const badge = document.createElement('span');
    badge.className = `rhythm-audit-tag ${status}`;
    badge.textContent = tag;
    button.append(description, badge);
    li.append(button);
    return li;
  };
  const action = {cut: 'Cut', accent: 'Accent', hold: 'Hold'};
  const cues = [...report.cues].sort((a, b) => Number(a.ok) - Number(b.ok));
  $('rhythm-cue-results').replaceChildren(...cues.map(cue => row(cue.label,
    `${time(cue.target_frame / report.fps)} · f${cue.target_frame} · ${action[cue.action]}${cue.phase === 'peak' ? ' peak' : ''}`,
    cue.ok ? 'Met' : 'Check', cue.ok ? 'met' : 'check', () => {
      const cut = cue.action === 'cut' && report.cuts.find(cut => cut.frame === cue.nearest_frame);
      if (cut) {
        selectClip(cut.from_clip - 1);
        if (cut.type !== 'cut') $('rhythm-anchor').value = 'middle';
      }
      rhythm.cue = cue;
      seekRhythm(cue.target_frame / report.fps);
      renderRhythmAudit();
      $('rhythm-preview-cue').focus({preventScroll: true});
    })));
  const {median_frames: typical, shots} = report.pacing;
  $('rhythm-pacing-summary').textContent = `${shots.length} shots · Median ${(typical / report.fps).toFixed(2)} s · Longest first`;
  $('rhythm-pacing-shots').replaceChildren(...shots.map(shot => {
    const at = shot.start_frame / report.fps;
    const rhythmLength = shot.beats === null ? '' : ` · ${shot.beats} ${shot.beats === 1 ? 'beat' : 'beats'}`;
    const detail = `${time(at)} · f${shot.start_frame}${rhythmLength}${shot.planned_hold ? ' · Planned hold' : ''}`;
    return row(clips[shot.clip - 1].name, detail, `${(shot.frames / report.fps).toFixed(2)} s`, '', () => {
      selectClip(shot.clip - 1);
      seekRhythm(at);
      if (composedPlayback() && at >= renderedSelection.start && at < renderedSelection.end) {
        seekPreviewFrame(shot.start_frame - clipFrames(renderedSelection.start));
      }
    });
  }));
  $('rhythm-cut-results').replaceChildren(...report.cuts.map(cut => {
    const label = rhythmLabels[cut.kind];
    const laneDeltas = Object.entries(cut.measured_attacks ?? {}).map(([kind, result]) => {
      const delta = result.delta_frames;
      return `${rhythmLabels[kind]} ${delta > 0 ? '+' : ''}${delta}f`;
    });
    const detail = [time(cut.time), `f${cut.frame}`, label, ...laneDeltas].join(' · ');
    const delta = cut.delta_ms === null ? '—' : `${cut.delta_ms > 0 ? '+' : ''}${cut.delta_ms.toFixed(0)} ms`;
    return row(`${clips[cut.from_clip - 1].name} → ${clips[cut.to_clip - 1].name}`, detail, delta, '', () => {
      selectClip(cut.from_clip - 1);
      seekRhythm(cut.time);
    });
  }));
}
function earlierCheckedExport() {
  const {encoded, previousEncoded} = rhythm;
  if (!previousEncoded || encoded?.revision !== revision) return null;
  return previousEncoded.report.frames === encoded.report.frames && previousEncoded.report.fps === encoded.report.fps
    ? previousEncoded : null;
}
function openRhythmEncoded(at, showEarlier = false) {
  window.CutgrainWorkbench?.showProgram(true);
  const check = showEarlier ? earlierCheckedExport() : rhythm.encoded;
  if (!check?.report) return;
  const player = $('player');
  const {duration} = check.report;
  renderedSelection = {start: 0, end: duration, encodedSource: check.source_id};
  renderedRevision = revision;
  player.dataset.rendered = 'true';
  delete player.dataset.source;
  player.onloadedmetadata = () => {
    if (composedPlayback()) seekPreviewFrame(clipFrames(at));
    player.onloadedmetadata = null;
  };
  player.src = mediaURL(check.source_id);
  renderPreview();
  $('preview-label').textContent = showEarlier ? 'Earlier checked export' : 'Checked export';
  $('preview-frame').scrollIntoView({block: 'center'});
}
function renderRhythmEncoded() {
  const state = rhythm.encoded;
  const fresh = state?.revision === revision;
  const pending = rhythm.pendingEncoded === revision;
  for (const id of ['rhythm-check-export', 'rhythm-pick-encode']) $(id).disabled = !!currentJob || pending || clips.length < 2;
  $('rhythm-play-encoded').hidden = !fresh || pending;
  const summary = $('rhythm-encoded-summary');
  const list = $('rhythm-encoded-results');
  list.hidden = true;
  if (!fresh || pending) {
    summary.textContent = pending ? 'Decoding the export…' : state ? 'The edit changed. Check the current export again.' : '';
    return;
  }
  const {report} = state;
  const counts = report.summary;
  const file = report.source.split(/[\\/]/).at(-1);
  summary.textContent = `${file} · ${report.frames} decoded frames · ${counts.at_cut} strong changes at cuts · ${counts.in_transition} within transitions · ${counts.near_cut + counts.subtle} to review`;
  const needsReview = report.cuts.filter(cut => cut.status === 'near_cut' || cut.status === 'subtle');
  list.hidden = !needsReview.length;
  list.replaceChildren(...needsReview.map(cut => {
    const li = document.createElement('li'), button = document.createElement('button');
    button.className = 'quiet';
    button.textContent = `${time(cut.planned_frame / report.fps)} · ${clips[cut.to_clip - 1].name} · ${cut.status === 'subtle' ? 'Subtle picture change' : `Strongest at f${cut.peak_frame}`}`;
    button.onclick = () => {
      const at = cut.planned_frame / report.fps;
      selectClip(cut.from_clip - 1);
      seekRhythm(at);
      openRhythmEncoded(at);
    };
    li.append(button);
    return li;
  }));
}
function seekRhythm(at, hit = null) {
  const audio = $('rhythm-audio'), {offset, duration} = rhythm.result;
  audio.pause();
  rhythm.followVideo = false;
  if (composedPlayback()) $('player').pause();
  rhythm.at = Math.max(offset, Math.min(offset + duration, at));
  rhythm.hit = hit;
  $('rhythm-alignment-feedback').textContent = '';
  if (Number.isFinite(audio.duration)) audio.currentTime = Math.min(audio.duration, rhythm.at - offset);
  drawRhythm();
  renderRhythmPosition();
}
function nearestRhythmEvent(at, events) {
  return events.reduce((closest, event) => !closest || Math.abs(event.time - at) < Math.abs(closest.time - at) ? event : closest, null);
}
async function alignRhythmBoundary() {
  const boundary = rhythmBoundary();
  if (!boundary) return;
  const {index} = boundary, fps = canvas.fps;
  const frame = rhythmFrame();
  const shift = frame - boundary.frame;
  if (!shift) return;
  if (config.shared_edits) {
    await commitRoll(index, shift);
    $('rhythm-alignment-feedback').textContent = 'Aligned to ' + time(frame / fps) + '.';
    return;
  }
  const current = project(), freshRevision = revision;
  const first = clips[index], second = clips[index + 1];
  const frames1 = Math.max(1, clipFrames(first.duration)) + shift;
  const frames2 = Math.max(1, clipFrames(second.duration)) - shift;
  const minimum = minimumClipFrames();
  if (Math.min(frames1, frames2) < minimum) throw new Error(`Choose a point that leaves at least ${minimum} ${minimum === 1 ? 'frame' : 'frames'} in each clip.`);
  const duration1 = frames1 / fps, duration2 = frames2 / fps;
  const start = !second.image && second.freeze_at == null ? second.start + shift / fps * second.speed : second.start;
  if (start < -1e-8) throw new Error('The incoming clip needs more source footage before its current start.');
  if (!first.image && first.freeze_at == null && first.start + duration1 * first.speed > first.sourceDuration + 1 / fps + .02) {
    throw new Error('The outgoing clip needs more source footage after its current end.');
  }
  const outgoingEffects = current.clips[index].effects.accents || [];
  const incomingEffects = (current.clips[index + 1].effects.accents || []).map(effect => ({
    ...effect, start: (clipFrames(effect.start) - shift) / fps
  }));
  const crossesEdge = (effects, length) => effects.some(effect =>
    effect.start < 0 || clipFrames(effect.start) + clipFrames(effect.duration) > length
  );
  if (crossesEdge(outgoingEffects, frames1)) throw new Error('This move would trim a timed effect on the outgoing clip. Choose a different beat or move the effect first.');
  if (crossesEdge(incomingEffects, frames2)) throw new Error('This move would trim a timed effect on the incoming clip. Choose a different beat or move the effect first.');
  if (incomingEffects.length) current.clips[index + 1].effects.accents = incomingEffects;
  const retime = (clip, duration) => (clip.keyframes || []).map(point => ({...point, time: point.time / clip.duration * duration}));
  Object.assign(current.clips[index], {duration: duration1, keyframes: retime(first, duration1)});
  Object.assign(current.clips[index + 1], {duration: duration2, start: Math.max(0, start), keyframes: retime(second, duration2)});
  const {project: accepted} = await api('validate', {project: current});
  if (revision !== freshRevision) throw new Error('The edit changed during validation. Check the timing and try again.');
  for (const i of [index, index + 1]) {
    const {duration, start, keyframes} = accepted.clips[i];
    Object.assign(clips[i], {duration, start, keyframes});
  }
  if (incomingEffects.length) second.effects = accepted.clips[index + 1].effects;
  $('rhythm-alignment-feedback').textContent = `Aligned to ${time(frame / fps)}.`;
  changed();
  renderMedia();
  renderInspector();
}
function initRhythm() {
  const audio = $('rhythm-audio'), seek = $('rhythm-seek'), plot = $('rhythm-plot');
  const action = (id, callback) => $(id).onclick = async () => {
    rhythmMessage();
    try { await callback(); } catch (error) { rhythmMessage(error.message); }
  };
  action('rhythm-add-music', () => choose('audio', 'audio'));
  action('rhythm-analyze', async () => {
    const request = rhythmRequest();
    if (!request || rhythm.pending || currentJob) return;
    const focusStatus = document.activeElement === $('rhythm-analyze');
    clearRhythm();
    rhythm.pending = JSON.stringify(request);
    renderRhythm();
    if (focusStatus) $('rhythm-status').focus();
    try { await startJob(request); } catch (error) { finishRhythm(request, null, error.message); }
  });
  action('rhythm-cancel', async () => {
    if (currentJob) { await api('cancel', {id: currentJob}); $('rhythm-cancel').disabled = true; }
  });
  action('rhythm-grid-at', () => { $('rhythm-downbeat').value = rhythm.at.toFixed(4); });
  action('rhythm-grid-apply', () => {
    const ids = ['rhythm-bpm', 'rhythm-downbeat', 'rhythm-meter'];
    for (const id of ids) if (!$(id).reportValidity()) return;
    const bpm = num('rhythm-bpm', null), downbeat = num('rhythm-downbeat', null), beats_per_bar = num('rhythm-meter', 4);
    if (downbeat !== null && downbeat >= rhythmRequest().duration) throw new Error('Choose a bar start inside the analyzed soundtrack.');
    rhythmGrid = bpm === null && downbeat === null && beats_per_bar === 4 ? null : {bpm, downbeat, beats_per_bar};
    changed();
    if (!rhythm.result && !$('rhythm-analyze').disabled) $('rhythm-analyze').click();
  });
  action('rhythm-play', async () => {
    if (!audio.paused) { audio.pause(); return; }
    rhythm.followVideo = false;
    $('player').pause();
    const {offset, duration} = rhythm.result;
    if (rhythm.at - offset >= Math.min(duration, audio.duration) - .005) seekRhythm(offset);
    audio.currentTime = Math.min(audio.duration, rhythm.at - offset);
    rhythm.hit = null;
    drawRhythm();
    await audio.play();
  });
  for (const [id, step] of [['rhythm-previous', -1], ['rhythm-next', 1]]) {
    action(id, () => {
      const events = rhythmEvents();
      const event = step > 0 ? events.find(e => e.time > rhythm.at + .0005) : events.findLast(e => e.time < rhythm.at - .0005);
      if (event) seekRhythm(event.time, event);
    });
  }
  $('rhythm-kind').onchange = () => {
    const lane = $('rhythm-kind').value;
    if (rhythm.result?.lanes?.[lane]) $('rhythm-band').value = lane;
    rhythm.hit = null;
    drawRhythm();
    renderRhythmPosition();
    renderRhythmAudit();
  };
  $('rhythm-zoom').onchange = () => { drawRhythm(true); renderRhythmPosition(); };
  $('rhythm-band').onchange = () => drawRhythm();
  $('rhythm-cut').onchange = () => {
    selectClip(Number($('rhythm-cut').value));
    seekRhythm(rhythmBoundary().time);
  };
  $('rhythm-anchor').onchange = () => seekRhythm(rhythmBoundary().time);
  action('rhythm-nearest', () => {
    const event = nearestRhythmEvent(rhythmBoundary().time, rhythmEvents());
    if (event) seekRhythm(event.time, event);
  });
  action('rhythm-snap-attack', () => {
    const hit = rhythm.hit;
    if (hit?.attack_time == null) return;
    const frame = clipFrames(hit.attack_time);
    seekRhythm(hit.attack_time, {...hit, time: hit.attack_time, frame, snap_time: frame / canvas.fps});
  });
  action('rhythm-align', alignRhythmBoundary);
  action('rhythm-preview', async () => {
    const boundary = rhythmBoundary(), raw = project();
    audio.pause();
    await api('validate', {project: raw});
    const start = Math.max(0, boundary.start - .85), end = Math.min(clipTime(clips.length), boundary.end + 1.15);
    await startJob({kind: 'preview', project: raw, start, end}, true);
  });
  action('rhythm-preview-cue', async () => {
    if (!rhythm.cue || rhythm.audit?.revision !== revision) return;
    const at = rhythm.cue.target_frame / canvas.fps;
    const start = Math.max(0, at - 1), end = Math.min(clipTime(clips.length), at + 1.4);
    audio.pause();
    await startJob({kind: 'preview', project: project(), start, end}, true);
  });
  $('rhythm-cue-action').onchange = () => {
    $('rhythm-cue-timing').hidden = !$('rhythm-cue-action').value;
    $('rhythm-cue-phase-label').hidden = $('rhythm-cue-action').value !== 'accent';
  };
  action('rhythm-add-marker', () => {
    const selectedAction = $('rhythm-cue-action').value;
    const markerTime = selectedAction && rhythm.hit ? rhythm.hit.time : rhythmFrame() / canvas.fps;
    const eventName = rhythm.hit ? rhythmEventName(rhythm.hit) : 'soundtrack';
    const name = eventName[0].toUpperCase() + eventName.slice(1);
    const label = $('rhythm-marker-label').value.trim() || `${name} at ${time(markerTime)}`;
    const marker = {time: markerTime, label};
    if (selectedAction) {
      for (const id of ['rhythm-cue-offset', 'rhythm-cue-tolerance']) {
        if (!$(id).reportValidity()) { $('rhythm-cue-timing').open = true; return; }
      }
      const offset_frames = num('rhythm-cue-offset'), tolerance_frames = num('rhythm-cue-tolerance', 1);
      const target = clipFrames(markerTime) + offset_frames;
      if (target < 0 || target >= clipFrames(clipTime(clips.length))) throw new Error('The cue target must fall inside the movie.');
      marker.rhythm = {action: selectedAction, offset_frames, tolerance_frames,
        ...(selectedAction === 'accent' ? {phase: $('rhythm-cue-phase').value} : {})};
    }
    markers.push(marker);
    renderMarkers(marker);
    $('timeline-review').open = true;
    $('rhythm-marker-label').value = '';
    $('rhythm-feedback').textContent = `Added “${label}” at ${time(markerTime)}.`;
    changed();
  });
  action('rhythm-run-audit', async () => {
    const freshRevision = revision, analysisId = rhythm.result.id;
    rhythm.checking = true;
    renderRhythmAudit();
    try {
      const report = await api('rhythm-audit', {project: project(), analysis_id: analysisId});
      if (revision !== freshRevision || rhythm.result?.id !== analysisId) return;
      rhythm.audit = {report, revision};
      rhythm.cue = null;
      putRhythmAudit(report);
    } finally {
      rhythm.checking = false;
      renderRhythmAudit();
    }
  });
  const checkEncoded = async path => {
    if (!path || currentJob || rhythm.pendingEncoded !== null) return;
    const requestRevision = revision;
    const {items: [item]} = await api('import', {paths: [path]});
    if (!item.video || item.image) throw new Error('Choose a rendered video file.');
    if (currentJob || requestRevision !== revision || rhythm.pendingEncoded !== null) return;
    rhythm.pendingEncoded = revision;
    renderRhythmEncoded();
    try { await startJob({kind: 'rhythm-frames', source_id: item.id, project: project()}); }
    catch (error) { rhythm.pendingEncoded = null; renderRhythmEncoded(); throw error; }
  };
  action('rhythm-check-export', () => checkEncoded(outputPath($('export-folder').value, $('export-name').value)));
  action('rhythm-pick-encode', async () => {
    const {paths} = await api('pick', {kind: 'media'});
    if (paths.length > 1) throw new Error('Choose one rendered video.');
    await checkEncoded(paths[0]);
  });
  action('rhythm-play-encoded', () => {
    if (rhythm.encoded?.report && rhythm.encoded.revision === revision) openRhythmEncoded(rhythm.at);
  });
  seek.oninput = () => seekRhythm(Number(seek.value));
  seek.onkeydown = event => {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    const direction = ['ArrowRight', 'ArrowUp'].includes(event.key) ? 1 : -1;
    seekRhythm((rhythmFrame() + direction) / canvas.fps);
  };
  plot.onclick = event => {
    const rect = plot.getBoundingClientRect(), {start, span} = rhythmWindow();
    const at = start + span * (event.clientX - rect.left) / rect.width;
    const hit = nearestRhythmEvent(at, rhythmEvents());
    if (hit && Math.abs(hit.time - at) / span * rect.width <= 7) seekRhythm(hit.time, hit);
    else seekRhythm(at);
  };
  const tick = () => {
    if (!rhythm.result || audio.paused) return;
    const previous = rhythm.windowStart;
    rhythm.at = rhythm.result.offset + Math.min(audio.currentTime, rhythm.result.duration);
    rhythmWindow();
    if (previous !== rhythm.windowStart) drawRhythm();
    renderRhythmPosition(true);
    rhythm.raf = requestAnimationFrame(tick);
  };
  audio.onplay = () => { renderRhythmPosition(); rhythm.raf = requestAnimationFrame(tick); };
  audio.onpause = () => { cancelAnimationFrame(rhythm.raf); renderRhythmPosition(); };
  audio.onloadedmetadata = () => renderRhythmPosition();
  audio.onerror = () => {
    if (!rhythm.result) return;
    rhythmMessage('Soundtrack audio could not play. The timing analysis is still available.');
    renderRhythmPosition();
  };
  const player = $('player');
  player.addEventListener('play', () => {
    audio.pause();
    rhythm.followVideo = composedPlayback();
    renderRhythmPosition();
  });
  const followComposition = event => {
    if (!rhythm.result || $('editor').hidden || !composedPlayback() || !audio.paused || (!rhythm.followVideo && event.type !== 'seeked')) return;
    if (event.type === 'pause' || event.type === 'ended') rhythm.followVideo = false;
    const at = (renderedSelection?.start ?? 0) + player.currentTime;
    const {offset, duration} = rhythm.result;
    if (at < offset || at > offset + duration) { renderRhythmPosition(); return; }
    const previous = rhythm.windowStart, selectedHit = rhythm.hit;
    rhythm.at = at;
    rhythm.hit = null;
    rhythmWindow();
    if (selectedHit || previous !== rhythm.windowStart) drawRhythm();
    if (player.paused && Number.isFinite(audio.duration)) audio.currentTime = Math.min(audio.duration, at - offset);
    renderRhythmPosition(event.type === 'timeupdate' && !player.paused);
  };
  for (const event of ['timeupdate', 'pause', 'ended', 'seeked']) player.addEventListener(event, followComposition);
  $('rhythm-review').ontoggle = () => {
    if ($('rhythm-review').open) drawRhythm();
    else audio.pause();
  };
  new ResizeObserver(() => drawRhythm()).observe(plot);
}
function renderInspector() {
  const c = clips[selected];
  $('clip-settings').hidden = !c;
  $('empty-settings').hidden = !!c;
  $('selected-number').textContent = c ? `${String(selected+1).padStart(2,'0')} / ${clips.length}` : '—';
  if (!c) return;
  renderEffectControls('clip-effects', c.effects || (c.effects={}));
  renderCrop('clip-crop',c); renderKeyframes('clip-keyframes',c,false);
  $('clip-audio-preset').value=c.settings?.preset||'none';
  $('clip-fade-in').value=c.settings?.fade_in||0; $('clip-fade-out').value=c.settings?.fade_out||0;
  $('analyze-pauses').disabled=c.image||!c.audio||!!currentJob;
  $('clip-duration').value = roundSeconds(c.duration);
  $('clip-start').value = c.start;
  $('clip-start').disabled = c.image;
  $('clip-speed').value = c.speed;
  $('clip-motion').value = c.motion;
  $('clip-motion').disabled = !c.image&&c.freeze_at==null;
  $('clip-freeze').checked=c.freeze_at!=null; $('clip-freeze').disabled=c.image;
  $('clip-freeze-at').value=c.freeze_at??c.start; $('clip-freeze-at').disabled=c.image;
  $('clip-speed').disabled=c.image||c.freeze_at!=null;
  $('clip-fit').value = c.fit;
  $('clip-volume').value = c.volume;
  $('clip-volume').disabled = c.image;
  $('clip-volume-value').textContent = `${Math.round(c.volume*100)}%`;
  $('clip-transition').value = c.transition.type;
  $('clip-overlap').value = roundSeconds(c.transition.duration);
  $('push-controls').hidden=!c.transition.type.startsWith('push')||selected===clips.length-1;
  $('transition-ease').value=c.transition.ease||'fast';
  renderTransitionFrames();
  $('clip-transition').disabled = selected === clips.length - 1;
  $('clip-overlap').disabled = selected === clips.length - 1 || c.transition.type === 'cut';
  $('last-clip-note').hidden = selected !== clips.length - 1;
  $('move-left').disabled = selected === 0;
  $('move-right').disabled = selected === clips.length - 1;
}
function renderPreview() {
  if ($('editor').hidden) return;
  const c = clips[selected];
  const frame = $('preview-frame');
  frame.style.aspectRatio = `${canvas.width}/${canvas.height}`;
  // Fit the canvas inside the stage without distorting portrait media.
  const stage = $('stage');
  stage.classList.toggle('landscape-stage', canvas.width > canvas.height);
  const availableWidth = stage.clientWidth - 30, availableHeight = stage.clientHeight - 30;
  const ratio = canvas.width / canvas.height;
  frame.style.width = Math.min(availableWidth, availableHeight*ratio)+'px';
  frame.style.height = Math.min(availableHeight, availableWidth/ratio)+'px';
  frame.classList.toggle('has-media', !!c);
  $('empty-preview').hidden = !!c;
  if (renderedRevision === revision && $('player').dataset.rendered) {
    window.CutgrainLiveLayers?.clear();
    $('still').hidden = true; $('player').hidden = false; $('text-preview').hidden = true; $('asset-preview').hidden=true; $('still').style.filter=''; $('player').style.filter='';
    $('player').controls = renderedSelection === null;
    $('range-playback').hidden = renderedSelection === null;
    syncRangePlayback();
    $('annotation-preview').setAttribute('hidden', '');
    return;
  }
  $('range-playback').hidden = true;
  $('focal-guides').hidden = true;
  $('text-preview').hidden = false; $('asset-preview').hidden=false;
  if (c) {
    const url = mediaURL(c.id);
    if (c.image) {
      $('player').pause(); $('player').hidden = true; $('still').hidden = false; $('still').src = url;
      $('still').style.objectFit = c.fit === 'contain' ? 'contain' : 'cover';
    } else {
      const player = $('player');
      $('still').hidden = true; player.hidden = false;
      const newSource = player.dataset.source !== c.id;
      if (newSource) {
        player.src = url; player.dataset.source = c.id; delete player.dataset.rendered;
      }
      const start = c.freeze_at ?? c.start;
      if (newSource || previewedVideo !== c || previewedSourceStart !== start) {
        const seekStart = () => { player.currentTime = Math.min(start, player.duration || 0); };
        if (!newSource && player.readyState) seekStart();
        else player.onloadedmetadata = seekStart;
        previewedVideo = c;
        previewedSourceStart = start;
      }
      player.controls = c.freeze_at == null;
      if (c.freeze_at != null) player.pause();
      player.playbackRate = c.speed;
      player.volume = Math.min(1,c.volume);
    }
    $('preview-label').textContent = 'Selected clip · render to see all effects';
    const css=effectCSS(c.effects)+' '+effectCSS(effects); $('still').style.filter=css; $('player').style.filter=css;
  } else { $('still').hidden = true; $('player').pause(); $('player').hidden = true; }
  renderPreviewLayers();
}
function syncRangePlayback() {
  if (!renderedSelection || $('range-playback').hidden) return;
  const player = $('player'), seek = $('range-seek');
  const ready = Number.isFinite(player.duration) && player.duration > 0;
  const last = Math.max(0, clipFrames(renderedSelection.end - renderedSelection.start) - 1);
  const frame = Math.min(last, Math.floor(player.currentTime * canvas.fps + .0001));
  seek.disabled = !ready;
  $('range-play').disabled = !ready;
  $('range-previous-frame').disabled = !ready || frame <= 0;
  $('range-next-frame').disabled = !ready || frame >= last;
  if (ready) {
    seek.max = player.duration;
    seek.step = 1 / canvas.fps;
    seek.value = player.currentTime;
  }
  const at = time(renderedSelection.start + frame / canvas.fps);
  seek.setAttribute('aria-valuetext', at);
  $('range-clock').textContent = at;
  const movieFrame = clipFrames(renderedSelection.start) + frame;
  $('range-frame-number').textContent = ready ? `f${movieFrame}` : '';
  $('range-play').textContent = player.paused ? 'Play' : 'Pause';
  $('range-mute').textContent = player.muted ? 'Unmute' : 'Mute';
  const earlier = earlierCheckedExport();
  const source = renderedSelection.encodedSource;
  const compare = $('range-compare');
  compare.hidden = !earlier || (source !== earlier.source_id && source !== rhythm.encoded.source_id);
  compare.disabled = !ready;
  compare.textContent = source === earlier?.source_id ? 'Show latest' : 'Show earlier';
  syncFocalGuides(movieFrame, ready);
}
function focalTargets(frame) {
  const targets = [];
  const collect = (accents, offset) => {
    for (const effect of accents || []) {
      const spec = config.timed_effects[effect.type];
      if (!spec?.positioned) continue;
      const start = offset + clipFrames(effect.start);
      if (frame >= start && frame < start + clipFrames(effect.duration)) {
        targets.push({label: spec.label, x: (effect.x ?? .5) * 100, y: (effect.y ?? .5) * 100, angle: effect.angle});
      }
    }
  };
  collect(effects.accents, 0);
  let start = 0;
  for (const [index, clip] of clips.entries()) {
    if (start > frame) break;
    collect(clip.effects?.accents, start);
    start += Math.max(1, clipFrames(clip.duration)) - clipFrames(outgoing(clip, index));
  }
  return targets;
}
function syncFocalGuides(frame, ready) {
  const button = $('range-focal-guides'), guide = $('focal-guides');
  const label = $('range-focal-label'), player = $('player');
  button.disabled = !ready;
  guide.hidden = !ready || !player.paused || !player.videoWidth || !player.clientHeight ||
    button.getAttribute('aria-pressed') !== 'true';
  label.hidden = guide.hidden;
  if (guide.hidden) return;
  const ratio = (player.videoWidth / player.videoHeight) / (player.clientWidth / player.clientHeight);
  guide.style.width = `${100 * Math.min(1, ratio)}%`;
  guide.style.height = `${100 * Math.min(1, 1 / ratio)}%`;
  const targets = focalTargets(frame);
  guide.replaceChildren(...targets.map(({x, y}) => {
    const target = document.createElement('i');
    target.className = 'focal-target';
    target.style.left = `${x}%`;
    target.style.top = `${y}%`;
    return target;
  }));
  label.textContent = targets.length ? targets.map(({label, x, y, angle}) =>
    `${label} · X ${roundSeconds(x)}% · Y ${roundSeconds(y)}%${angle == null ? '' : ` · ${roundSeconds(angle)}°`}`).join(' / ') : 'Frame center';
}
function seekPreviewFrame(frame) {
  const player = $('player');
  const last = Math.max(0, clipFrames(renderedSelection.end - renderedSelection.start) - 1);
  const index = Math.max(0, Math.min(last, frame));
  // Seek inside the frame to avoid a timestamp roundoff selecting its predecessor.
  player.currentTime = (index + .2) / canvas.fps;
}
function selectedClipPreviewTime() {
  const c = clips[selected], player = $('player');
  if (!c) return null;
  const sourceTime = c.image || c.freeze_at != null || player.dataset.source !== c.id ? c.start : player.currentTime;
  const frame = Math.floor((sourceTime - c.start) / c.speed * canvas.fps + 1e-8);
  if (frame < 0 || frame >= Math.max(1, clipFrames(c.duration))) return null;
  return clipTime(selected) + frame / canvas.fps;
}
function renderPreviewLayers(when) {
  const workbench = window.CutgrainWorkbench;
  if (when instanceof Event && workbench?.isPlayingLive()) return;
  const layer = $('text-preview');
  if (layer.hidden) return;
  // Decoder events can arrive for the previous source seek. The desktop
  // playhead owns overlay placement even while paused or still decoding.
  const at = typeof when === 'number' ? when
    : workbench && clips.length ? workbench.timelineFrame() / canvas.fps : selectedClipPreviewTime();
  renderAnnotationPreview(at);
  if (at === null) {
    assetPreviewMarkup = '';
    textPreviewMarkup = '';
    if (window.CutgrainLiveLayers) window.CutgrainLiveLayers.clear();
    else $('asset-preview').replaceChildren();
    layer.replaceChildren();
    return;
  }
  if (window.CutgrainLiveLayers) {
    window.CutgrainLiveLayers.render(overlays, at, workbench?.isPlayingLive() ?? false);
  } else {
    const assets = overlays.filter(o => o.image && o.start <= at + 1e-7 && (o.end == null || at < o.end))
      .map(o => `<img src="${mediaURL(o.id)}" alt="" style="width:${o.width*100}%;left:${o.x*(1-o.width)*100}%;top:${o.y*100}%;transform:translateY(-${o.y*100}%);opacity:${o.opacity}">`).join('');
    if (assets !== assetPreviewMarkup) {
      assetPreviewMarkup = assets;
      $('asset-preview').innerHTML = assets;
    }
  }
  const previewWidth = $('preview-frame').clientWidth || 300;
  const captionFaces = { 'story-serif':'Constantia, Georgia, serif', 'reading-serif':'Cambria, Georgia, serif', 'caption-sans':'Segoe UI, sans-serif', 'pixel-mono':'Consolas, monospace' };
  const words = texts.filter(t => t.text && t.start <= at+1e-7 && (t.end == null || at < t.end))
    .map(t => {
      const face = captionFaces[t.font_face];
      const outline = t.stroke_ratio ? `;-webkit-text-stroke:${t.stroke_ratio*1.6}em ${esc(t.stroke_color || '#171019')};paint-order:stroke fill` : '';
      const style = `${face ? `;font-family:${face}` : ''}${outline}${t.balance_lines?';text-wrap:balance':''}`;
      return `<div class="overlay-preview ${t.box?'box':''}" style="left:${(t.x??.5)*100}%;top:${t.y*100}%;width:${t.width*100}%;font-size:${Math.max(6,t.size*previewWidth/canvas.width)}px;color:${esc(t.color || '#ffffff')}${style}">${esc(t.text)}</div>`;
    }).join('');
  if (words !== textPreviewMarkup) {
    textPreviewMarkup = words;
    layer.innerHTML = words;
  }
}
async function addPaths(paths, kind='media') {
  if (!paths.length) return;
  const result = await api('import', {paths});
  if (kind === 'overlay') {
    if(overlays.length+result.items.length>32)throw new Error('Up to 32 overlays per project.');
    if(result.items.some(m=>!m.image&&!m.video))throw new Error('Choose a picture or video overlay.');
    overlays.push(...result.items.map(m=>({...m,start:0,end:null,source_start:0,opacity:.3,width:1,x:0,y:0,fit:'contain'})));
    renderOverlays(); changed();
  } else if (kind === 'sound') {
    if(audioTracks.length+result.items.length>64)throw new Error('Use at most 64 timed sounds.');
    if(result.items.some(m=>!m.audio))throw new Error('Choose audio files.');
    audioTracks.push(...result.items.map(m=>({...m,sourceDuration:m.duration,start:0,source_start:0,duration:Math.min(m.duration,total()||3),volume:1,role:'sfx',settings:{}})));renderSounds();changed();
  } else if (kind === 'audio') {
    const m = result.items[0];
    if (!m.audio) throw new Error('Choose a file with an audio stream.');
    music = {...m, start:0, volume:.65, fade_in:.15, fade_out:.5, loop:true};
    renderMusic(); changed();
  } else if (kind === 'convert') {
    convertSource = result.items[0];
    $('convert-source').textContent = convertSource.path + ` · ${convertSource.duration.toFixed(2)} seconds`;
    updateConvertOutput();
  } else {
    if (clips.length + result.items.length > 128) throw new Error('A project can have up to 128 clips.');
    if (result.items.some(m => !m.video && !m.image)) throw new Error('Choose photos or videos. Add audio with Add music.');
    for (const m of result.items) clips.push({...m, sourceDuration:m.duration, duration:m.image ? 3 : Math.min(3,m.duration),
      start:0, speed:1, volume:1, motion:'none', fit:'cover', transition:{type:'fade',duration:.5}});
    selected = clips.length-result.items.length;
    changed(); renderMedia(); renderInspector(); renderPreview();
  }
  notice('');
}
async function choose(kind, use='media') {
  const result = await api('pick', {kind});
  if (kind === 'project') {if(result.paths[0]) await loadProject(result.paths[0]);}
  else if (kind === 'folder') {if(result.paths[0]) $('export-folder').value = result.paths[0];}
  else await addPaths(result.paths, use);
}
let dialogAction;
function dialog(title, description, value, action, captionImport=false) {
  $('dialog-title').textContent = title;
  $('dialog-description').textContent = description;
  $('dialog-paths').value = value || '';
  $('dialog-input-label').textContent = captionImport ? 'Subtitles' : 'Path';
  $('dialog-paths').placeholder = captionImport ? 'Paste SRT or WebVTT text' : 'One full path per line';
  $('caption-style-field').hidden = !captionImport;
  $('caption-style').value = '';
  $('dialog-submit').textContent = captionImport ? 'Import captions' : 'Continue';
  $('dialog-error').textContent = '';
  dialogAction = action;
  $('path-dialog').showModal();
  $('dialog-paths').focus();
}
$('dialog-submit').onclick = async () => {
  try {await dialogAction($('dialog-paths').value.trim()); $('path-dialog').close();}
  catch(e) {$('dialog-error').textContent = e.message;}
};
const splitPaths = value => value.split(/\r?\n/).map(x => x.trim().replace(/^"|"$/g,'')).filter(Boolean);
async function loadProject(path, {continueSession = false} = {}) {
  const r = await api('load', {path});
  if (!continueSession && hasUnsavedEdit() && !confirm('Open this project and discard the current unsaved edits?')) return;
  const p = r.project;
  Object.assign(canvas, p.canvas);
  clips = p.clips.map((c,i) => ({...r.items[i], ...c, sourceDuration:r.items[i].duration, audio:r.items[i].audio, settings:c.audio, fit:c.fit || p.canvas.fit, transition:{...c.transition,
    duration:c.transition.duration || .5}}));
  annotations=p.annotations||[];renderAnnotations();
  texts = p.texts.map(t => ({...t, end:Math.abs(t.end-p.clips.reduce((n,c)=>n+c.duration-c.transition.duration,0))<.02 ? null : t.end}));
  music = p.music ? {...r.music,...p.music} : null;
  audioTracks=(p.audio_tracks||[]).map((t,i)=>({...r.audio_tracks[i],...t,sourceDuration:r.audio_tracks[i].duration,settings:t.audio,audio:r.audio_tracks[i].audio}));renderSounds();
  effects=p.effects||{}; overlays=(p.overlays||[]).map((o,i)=>({...r.overlays[i],...o}));
  renderEffectControls('global-effects',effects); renderOverlays();
  $('export-name').value=p.export.filename; $('export-format').value=p.export.filename.split('.').pop();
  if(![...$('export-quality').options].some(o=>Number(o.value)===p.export.quality))$('export-quality').add(new Option('Custom CRF '+p.export.quality,p.export.quality));
  $('export-quality').value=p.export.quality; $('export-codec').value=p.export.codec;
  const bitrate = p.export.audio_bitrate ?? 192, bitrateSelect = $('export-audio-bitrate');
  if (![...bitrateSelect.options].some(option => Number(option.value) === bitrate)) bitrateSelect.add(new Option(`${bitrate} kbps`, bitrate));
  bitrateSelect.value = bitrate;
  $('export-folder').value=p.managed?outputPath(r.path.replace(/[\\/][^\\/]+$/,''),'exports'):config.exports;
  projectPath = r.path; dirty = false; revision++; selected = 0;
  markers = p.markers;
  rhythmGrid = p.rhythm_grid || null;
  showRhythmGrid();
  resetTimelineReview();
  $('save-project').textContent = 'Save project';
  const size = Object.entries(config.sizes).find(([,d]) => d[0]===canvas.width && d[1]===canvas.height);
  if (!size) {
    const option = document.createElement('option'); option.value='custom'; option.textContent=`Custom · ${canvas.width} × ${canvas.height}`;
    $('canvas-size').append(option);
  }
  $('canvas-size').value = size ? size[0] : 'custom';
  if (![...$('canvas-fps').options].some(o=>Number(o.value)===canvas.fps)) $('canvas-fps').add(new Option(String(canvas.fps),String(canvas.fps)));
  $('canvas-fps').value = canvas.fps;
  renderMedia(); renderInspector(); renderTexts(); renderMusic(); renderPreview();
  notice('Project opened.');
}
function hasUnsavedEdit() {
  return dirty || window.CutgrainSourceMonitor?.hasChanges();
}

function resetProject() {
  if (window.VideoToolsRecipe?.confirmDiscard() === false) return;
  if (hasUnsavedEdit() && !confirm('Discard the current unsaved edits and start a new project?')) return;
  clips = []; texts = []; music = null; effects = {}; overlays = []; annotations = []; audioTracks = [];
  selected = -1; markers = []; rhythmGrid = null; projectPath = null; dirty = false; revision++;
  $('export-folder').value = config.exports;
  $('export-name').value = 'my-movie.mp4';
  $('export-format').value = 'mp4';
  $('export-codec').value = 'h264';
  $('export-quality').value = '20';
  $('export-audio-bitrate').value = '192';
  $('save-project').textContent = 'Save project';
  window.CutgrainWorkbench?.onNewProject();
  renderAnnotations(); renderSounds(); renderEffectControls('global-effects', effects); renderOverlays();
  showRhythmGrid(); resetTimelineReview();
  renderMedia(); renderTexts(); renderMusic(); renderInspector(); renderPreview();
}
function renderMusic() {
  $('music-settings').hidden = !music;
  $('no-music').hidden = !!music;
  if (!music) return;
  $('music-name').textContent = music.name;
  for (const [id,key] of [['music-start','start'],['music-volume','volume'],['music-fade-in','fade_in'],['music-fade-out','fade_out']]) $(id).value = music[key];
  $('music-loop').checked = music.loop; $('music-duck').checked=!!music.duck;
}
function renderTexts() {
  $('no-text').hidden = !!texts.length;
  $('text-list').innerHTML = texts.map((t,i) => `<div class="text-item" data-index="${i}"><div class="text-top"><label for="text-${i}">Caption ${i+1}</label><button data-remove-text="${i}" class="quiet danger">Remove</button></div><textarea id="text-${i}" data-key="text" aria-label="Caption ${i+1} text">${esc(t.text)}</textarea><div class="text-controls"><label>Start (s)<input data-key="start" type="number" min="0" step="0.1" value="${t.start}"></label><label>End (s)<input data-key="end" type="number" min="0" step="0.1" value="${t.end ?? ''}" placeholder="Movie end"></label><label>Font size<input data-key="size" type="number" min="8" max="500" value="${Math.round(t.size)}"></label><label>Position<select data-key="y"><option value="0.2" ${t.y===.2?'selected':''}>Top</option><option value="0.5" ${t.y===.5?'selected':''}>Center</option><option value="0.8" ${t.y===.8?'selected':''}>Bottom</option><option value="${t.y}" hidden ${![.2,.5,.8].includes(t.y)?'selected':''}>Custom</option></select></label><label>Text color<input data-key="color" type="color" value="${esc(t.color || '#ffffff')}"></label><label>Horizontal position<input data-key="x" type="number" min="0" max="1" step=".05" value="${t.x??.5}"></label><label>Fade in (s)<input data-key="fade_in" type="number" min="0" step=".05" value="${t.fade_in||0}"></label><label>Fade out (s)<input data-key="fade_out" type="number" min="0" step=".05" value="${t.fade_out||0}"></label></div><label class="check"><input data-key="box" type="checkbox" ${t.box?'checked':''}> Dark backing for readability</label><details><summary>Caption movement</summary><div id="text-fly-${i}"></div></details></div>`).join('');
  texts.forEach((t,i)=>renderFlyControls('text-fly-'+i,t));
  $('text-list').querySelectorAll('[data-key]').forEach(el => el.addEventListener('input', () => {
    const i = Number(el.closest('[data-index]').dataset.index), key = el.dataset.key;
    texts[i][key] = key==='text'||key==='color' ? el.value : key==='box' ? el.checked : key==='end' && el.value==='' ? null : Number(el.value);
    changed();
  }));
  $('text-list').querySelectorAll('[data-remove-text]').forEach(el => el.onclick = () => {texts.splice(Number(el.dataset.removeText),1);changed();renderTexts();});
}
function codecFor(format, codec) {
  if(format==='webm') return 'vp9';
  if(format==='avi'||format==='gif') return 'h264';
  return codec==='vp9' ? 'h264' : codec;
}
function outputPath(folder, filename) {return folder.replace(/[\\/]$/,'')+'/'+filename;}
async function startJob(data, preview=false) {
  if(currentJob) throw new Error('Wait for the current job to finish or cancel it.');
  const jobRevision = revision;
  notice('');
  const job = await api('start', data);
  currentJob = job.id;
  $('job-panel').hidden=data.kind==='rhythm'; $('job-result').replaceChildren(); $('job-message').textContent='';
  if (data.kind !== 'rhythm') window.CutgrainWorkbench?.showActivity();
  $('cancel-job').hidden=false; $('cancel-job').disabled=false;
  $('convert-button').disabled=true;
  renderSummary();
  let poll = async () => {
    try {
      const j = await api(`job?id=${job.id}`);
      $('job-title').textContent = j.phase;
      $('job-percent').textContent=Math.round(j.progress*100)+'%';
      $('job-progress').value=j.progress;
      if(j.message) $('job-message').textContent=j.message;
      if(['queued','running'].includes(j.status)) {setTimeout(poll,450);return;}
      currentJob=null; $('cancel-job').hidden=true; $('convert-button').disabled=false;renderSummary();
      if(data.kind==='rhythm') {finishRhythm(data, j.result, j.error, j.status==='cancelled');return;}
      if(data.kind==='rhythm-frames') {
        rhythm.pendingEncoded = null;
        if (j.result && revision === jobRevision) {
          if (rhythm.encoded?.source_id !== j.result.source_id) rhythm.previousEncoded = rhythm.encoded;
          rhythm.encoded = {...j.result, revision};
          syncRangePlayback();
        }
        if (j.result) $('job-message').textContent = 'Decoded frame check is ready in Soundtrack rhythm.';
        renderRhythmEncoded();
        if (j.error && j.status === 'failed') rhythmMessage(j.error);
        return;
      }
      if(j.status==='failed'||j.status==='cancelled') {notice(j.error,j.status==='failed');return;}
      const r=j.result, path=r.files[0], ext=path.split('.').pop().toLowerCase();
      $('job-message').textContent=`Saved ${path} · ${(r.bytes/1024/1024).toFixed(2)} MB`;
      const download=document.createElement('a'); download.href=mediaURL(r.id,true);download.className='result-link';download.textContent='Download file';
      $('job-result').append(download);
      if(data.kind==='pauses') {
        const button=document.createElement('button');button.textContent='Review suggested cuts';
        button.onclick=()=>dialog('Pause cuts',`${r.removed_seconds.toFixed(2)} seconds suggested for removal. Quiet words and intentional pauses need listening review. Source ranges to keep:`,JSON.stringify(r.keep,null,2),async value=>{
          if(revision!==jobRevision)throw new Error('The edit changed after analysis. Analyze again.');
          if(clips.length!==1||texts.length||overlays.length||audioTracks.length||music)throw new Error('Apply pause cuts to a single recording before adding other media, captions or sound.');
          const ranges=JSON.parse(value),c=clips[0];if(!Array.isArray(ranges)||!ranges.length)throw new Error('Keep at least one source range.');
          const replacement=ranges.map(pair=>{if(!Array.isArray(pair)||pair.length!==2||!pair.every(Number.isFinite)||pair[0]<data.start||pair[1]>data.end||pair[1]<=pair[0])throw new Error('Invalid source range.');return {...c,start:pair[0],duration:Math.floor((pair[1]-pair[0])/c.speed*canvas.fps)/canvas.fps,keyframes:[],settings:{...c.settings,fade_in:.005,fade_out:.005},transition:{type:'cut',duration:0}};});
          await api('validate',{project:{...project(),clips:replacement.map(c=>({...c,audio:c.settings}))}});clips=replacement;selected=0;changed();renderMedia();renderInspector();
        });$('job-result').append(button);button.click();
      }
      if(data.kind==='matte') {
        const o=overlays[data.overlayIndex];
        if(revision===jobRevision&&o&&o.path===data.source){o.mask=path;o.mask_start=0;renderOverlays();changed();notice('Person mask attached. Render preview to inspect hair, hands and edges.');}
        else notice('Mask saved. The edit changed; attach the saved mask path to the intended overlay.');
      }
      if(['render','preview'].includes(data.kind)&&['mp4','webm','mov'].includes(ext)&&revision===jobRevision) {
        window.CutgrainWorkbench?.showProgram(preview);
        renderedSelection = r.selection ?? null;
        $('player').src=mediaURL(r.id);$('player').dataset.rendered='true';delete $('player').dataset.source;
        $('player').onloadedmetadata=null;
        renderedRevision=jobRevision;
        renderPreview();
        $('preview-label').textContent=r.selection
          ? `${time(r.selection.start)} – ${time(r.selection.end)}`
          : preview?'Rendered preview':'Exported movie';
        if (data.draft) $('preview-label').prepend('Effect draft \u00b7 ');
        $('player').playbackRate=1;
        if (window.CutgrainWorkbench) window.CutgrainWorkbench.applyProgramVolume();
        else $('player').volume=1;
        if(data.kind==='preview') $('preview-frame').scrollIntoView({block:'center'});
        if (preview) window.CutgrainWorkbench?.hideActivity();
      } else if(data.kind==='render'&&ext==='gif') {
        $('still').src=mediaURL(r.id);$('still').hidden=false;$('player').pause();$('player').hidden=true;$('text-preview').hidden=true;
        $('annotation-preview').setAttribute('hidden', '');
        $('range-playback').hidden=true;
        $('preview-label').textContent='Exported GIF';
      }
      if(['mkv','avi','mov'].includes(ext)) notice('Export saved. Browser playback varies for this format; open it in VLC or another video player.');
    } catch(e) {
      currentJob=null;$('cancel-job').hidden=true;$('convert-button').disabled=false;renderSummary();
      if(data.kind==='rhythm') finishRhythm(data, null, e.message);
      else if(data.kind==='rhythm-frames') {rhythm.pendingEncoded=null;renderRhythmEncoded();rhythmMessage(e.message);}
      else notice(e.message,true);
    }
  };
  await poll();
}
function updateConvertOutput() {
  if(!convertSource) return;
  const stem=convertSource.name.replace(/\.[^.]+$/,'');
  $('convert-output').value=outputPath($('export-folder').value || config.exports,stem+'-converted.'+$('convert-format').value);
}
function populateConvertFormats() {
  const audio=$('convert-kind').value==='audio';
  const formats=audio?['mp3','m4a','wav','flac','opus']:config.formats;
  $('convert-format').innerHTML=formats.map(f=>`<option value="${f}">${f.toUpperCase()}</option>`).join('');
  for(const id of ['convert-size','convert-speed','convert-codec','convert-quality','convert-mute']) $(id).disabled=audio;
  updateConvertOutput();
}
function pausedRhythmTime() {
  if (!rhythm.result || !$('rhythm-audio').paused || (composedPlayback() && !$('player').paused)) return null;
  const at = rhythmFrame() / canvas.fps;
  return at < clipTime(clips.length) ? at : null;
}
function graphicStatus(message = '', error = false) {
  $('graphic-status').textContent = message;
  $('graphic-status').classList.toggle('error', error);
}
function renderGraphicShelf() {
  if ($('graphic-shelf').hidden) return;
  const placement = $('graphic-placement'), at = pausedRhythmTime();
  const playhead = $('graphic-place-playhead');
  playhead.disabled = at === null;
  playhead.textContent = at === null ? 'Soundtrack playhead (unavailable)' : `Soundtrack playhead · ${time(at)}`;
  $('add-graphic').disabled = addingGraphic || selected < 0 || (placement.value === 'playhead' && at === null);
  $('add-graphic').textContent = addingGraphic ? 'Adding…' : 'Add graphic';
}
async function addGraphic() {
  const preset = $('graphic-preset').value, placement = $('graphic-placement').value;
  const at = placement === 'playhead' ? pausedRhythmTime() : placement === 'clip' ? clipTime(selected) : null;
  if (addingGraphic || selected < 0 || (placement === 'playhead' && at === null)) return;
  const freshRevision = revision;
  addingGraphic = true;
  graphicStatus();
  renderGraphicShelf();
  try {
    const result = await api('graphic-preset', {preset, at, duration: total(), fps: canvas.fps});
    const added = result.overlays.map((overlay, index) => ({...result.items[index], ...overlay}));
    if (revision !== freshRevision) throw new Error('The edit changed while generating the graphic. Choose its location again.');
    if (overlays.length + added.length > 32) throw new Error('A project can hold up to 32 overlays. Remove an overlay to make room.');
    const raw = project();
    raw.overlays.push(...added.map(overlaySpec));
    const {project: accepted} = await api('validate', {project: raw});
    if (revision !== freshRevision) throw new Error('The edit changed while placing the graphic. Choose its location again.');
    const normalized = accepted.overlays.slice(overlays.length);
    overlays.push(...added.map((layer, index) => ({...layer, ...normalized[index]})));
    renderOverlays();
    changed();
    const name = config.graphic_presets[preset];
    graphicStatus(at === null ? `${name} added.` : `${name} placed at ${time(at)}.`);
  } catch (error) {
    graphicStatus(error.message, true);
  } finally {
    addingGraphic = false;
    renderGraphicShelf();
  }
}
function transitionMessage(message = '', error = false) {
  const status = $('transition-message');
  status.textContent = message;
  status.hidden = !message;
  status.classList.toggle('error', error);
}
function impactFrames(index, requested) {
  const first = clips[index], next = clips[index + 1], previous = clips[index - 1];
  const usableFrames = clip => {
    const picture = Math.max(1, clipFrames(clip.duration));
    if (clip.image || clip.freeze_at != null || !Number.isFinite(clip.sourceDuration)) return picture;
    const source = (clip.sourceDuration + 1 / canvas.fps + .02 - clip.start) / clip.speed;
    return Math.min(picture, Math.floor(source * canvas.fps));
  };
  const incoming = previous ? clipFrames(outgoing(previous, index - 1)) : 0;
  const outgoingNext = clipFrames(outgoing(next, index + 1));
  return Math.min(requested, usableFrames(first) - incoming - 1, usableFrames(next) - outgoingNext - 1);
}
function selectTransition() {
  const field = $('clip-transition'), current = clips[selected], kind = field.value;
  if (!current || selected >= clips.length - 1) return;
  const transition = current.transition;
  let message = '';
  const preferred = config.transition_defaults?.[kind];
  if (Number.isFinite(preferred)) {
    const requested = Math.max(1, clipFrames(preferred));
    const frames = impactFrames(selected, requested);
    if (frames < 1) {
      field.value = transition.type;
      transitionMessage('There is no room for a transition. Lengthen either clip or shorten a neighboring overlap.', true);
      return;
    }
    transition.duration = frames / canvas.fps;
    if (frames < requested) message = `Overlap shortened to ${frames} ${frames === 1 ? 'frame' : 'frames'} to fit the clips.`;
  }
  if (kind.startsWith('push') && !transition.type.startsWith('push')) transition.ease = 'fast';
  transition.type = kind;
  changed();
  renderMedia();
  renderInspector();
  transitionMessage(message);
}
async function init() {
  if(!token) {notice('This window needs a session link. Open Cutgrain.cmd or run vt gui.',true);return;}
  config=await api('config');
  $('load-example').hidden = !config.example_available;
  initTimelineReview();
  initSharedEdits();
  initRhythm();
  resetTimelineReview();
  const player = $('player');
  player.addEventListener('timeupdate', renderPreviewLayers);
  for (const event of ['loadedmetadata','timeupdate','seeked','play','pause','ended','volumechange']) {
    player.addEventListener(event, syncRangePlayback);
  }
  act('range-play', async () => { if (player.paused) await player.play(); else player.pause(); });
  act('range-mute', () => { player.muted = !player.muted; });
  act('range-focal-guides', () => {
    const button = $('range-focal-guides');
    button.setAttribute('aria-pressed', String(button.getAttribute('aria-pressed') !== 'true'));
    syncRangePlayback();
  });
  act('range-compare', () => {
    const earlier = earlierCheckedExport();
    if (!renderedSelection?.encodedSource || !earlier) return;
    const frame = Math.floor(player.currentTime * canvas.fps + .0001);
    openRhythmEncoded(frame / canvas.fps, renderedSelection.encodedSource !== earlier.source_id);
  });
  $('range-seek').oninput = () => { player.currentTime = Number($('range-seek').value); };
  for (const [id, step] of [['range-previous-frame', -1], ['range-next-frame', 1]]) act(id, () => {
    player.pause();
    const frame = Math.floor(player.currentTime * canvas.fps + .0001);
    seekPreviewFrame(frame + step);
  });
  renderEffectControls('global-effects',effects);renderEffectControls('convert-effects',convertEffects);
  initEditingControls();
  act('add-overlay',()=>choose('media','overlay'));
  act('paste-overlay',()=>dialog('Add overlay','Paste the local path of a PNG, picture, or looping video.','',v=>addPaths(splitPaths(v),'overlay')));
  const graphics = Object.entries(config.graphic_presets || {});
  if (graphics.length) {
    $('graphic-preset').replaceChildren(...graphics.map(([key, label]) => new Option(label, key)));
    $('graphic-shelf').hidden = false;
    $('graphic-placement').onchange = () => { graphicStatus(); renderGraphicShelf(); };
    $('graphic-preset').onchange = () => graphicStatus();
    act('add-graphic', addGraphic);
  }
  $('export-folder').value=config.exports;
  const options=Object.entries(config.sizes).map(([k,[w,h]])=>`<option value="${k}">${k.split('-')[0][0].toUpperCase()+k.split('-')[0].slice(1)} · ${w} × ${h}</option>`).join('');
  $('canvas-size').innerHTML=options;$('canvas-size').value='landscape-480';
  $('convert-size').insertAdjacentHTML('beforeend',options);
  $('export-format').innerHTML=config.formats.map(f=>`<option value="${f}">${f.toUpperCase()}</option>`).join('');
  $('transition-ease').innerHTML=Object.entries(motionCurves).map(([k,v])=>`<option value="${k}">${v}</option>`).join('');
  $('transition-ease').onchange=()=>{clips[selected].transition.ease=$('transition-ease').value;changed();};
  document.querySelectorAll('[data-transition-time]').forEach(el=>el.onclick=()=>{$('clip-overlap').value=el.dataset.transitionTime;$('clip-overlap').dispatchEvent(new Event('input'));});
  $('clip-audio-preset').innerHTML=audioPresetOptions();
  const impactTransitions = document.createElement('optgroup');
  impactTransitions.label = 'Impact transitions';
  for (const [key, label] of Object.entries(config.transitions)) {
    const group = Object.hasOwn(config.transition_defaults || {}, key) ? impactTransitions : $('clip-transition');
    group.append(new Option(label, key));
  }
  if (impactTransitions.children.length) $('clip-transition').append(impactTransitions);
  populateConvertFormats();
  act('add-media',()=>choose('media'));
  act('paste-paths',()=>dialog('Add local files','One full file path per line. Your originals stay where they are.','',value=>addPaths(splitPaths(value))));
  act('add-music',()=>choose('audio','audio'));
  act('remove-music',()=>{music=null;renderMusic();changed();});
  act('open-project',()=>choose('project'));
  act('save-project',()=>dialog('Save project folder','Copies your assets into this folder and saves project.json. Exports go in its exports folder.',projectPath?projectPath.replace(/[\\/][^\\/]+$/,''):outputPath(config.projects,'my-movie'),async folder=>{await api('validate',{project:project()}); let r; try {r=await api('save-bundle',{project:project(),folder});} catch(e){if(!e.message.startsWith('Project exists:')||!confirm('Save changes and keep a backup of the previous project file?'))throw e;r=await api('save-bundle',{project:project(),folder,overwrite:true});} dirty=false; await loadProject(r.files[0], {continueSession: true}); notice('Project saved with its assets.');}));
  act('new-project', resetProject);
  act('load-example',async()=>{const r=await api('example',{});await loadProject(r.path);});
  act('move-left',()=>{if(selected>0){if(window.CutgrainWorkbench)return window.CutgrainWorkbench.perform('move',selected,selected-1);[clips[selected-1],clips[selected]]=[clips[selected],clips[selected-1]];selected--;changed();renderMedia();renderInspector();}});
  act('move-right',()=>{if(selected<clips.length-1){if(window.CutgrainWorkbench)return window.CutgrainWorkbench.perform('move',selected,selected+1);[clips[selected+1],clips[selected]]=[clips[selected],clips[selected+1]];selected++;changed();renderMedia();renderInspector();}});
  act('remove-clip',()=>{if(window.CutgrainWorkbench)return window.CutgrainWorkbench.perform('remove',selected);clips.splice(selected,1);selected=Math.min(selected,clips.length-1);changed();renderMedia();renderInspector();renderPreview();});
  const fields={'clip-duration':'duration','clip-start':'start','clip-volume':'volume','clip-motion':'motion','clip-fit':'fit'};
  Object.entries(fields).forEach(([id,key])=>$(id).addEventListener('input',()=>{if(!clips[selected]||$(id).value==='')return;clips[selected][key]=['motion','fit'].includes(key)?$(id).value:num(id);changed();renderMedia();if(key==='volume')$('clip-volume-value').textContent=Math.round(clips[selected].volume*100)+'%';}));
  $('clip-speed').onchange = () => {
    const field = $('clip-speed'), clip = clips[selected];
    if (!clip || field.disabled) return;
    if (!field.checkValidity()) {
      field.value = clip.speed;
      notice('Enter a playback speed from 0.25× to 4×.', true);
      return;
    }
    const speed = field.valueAsNumber;
    if (speed === clip.speed) return;
    clip.speed = speed;
    changed();
    renderMedia();
    renderPreview();
  };
  $('clip-transition').onchange = selectTransition;
  $('clip-overlap').oninput=()=>{if(!clips[selected]||$('clip-overlap').value==='')return;clips[selected].transition.duration=num('clip-overlap');transitionMessage();renderTransitionFrames();changed();renderMedia();};
  [['music-start','start'],['music-volume','volume'],['music-fade-in','fade_in'],['music-fade-out','fade_out']].forEach(([id,key])=>$(id).oninput=()=>{if(music&&$(id).value!==''){music[key]=num(id);changed();}});
  $('music-duck').onchange=()=>{if(music){music.duck=$('music-duck').checked;changed();}};
  $('music-loop').onchange=()=>{if(music){music.loop=$('music-loop').checked;changed();}};
  act('add-text',()=>{if(texts.length>=256)throw new Error('Use at most 256 captions.');texts.push({text:'Your words here',start:0,end:null,size:Math.round(canvas.width/14),y:.5,width:.88,box:false,color:'#ffffff'});renderTexts();changed();});
  $('canvas-size').onchange=()=>{const size=config.sizes[$('canvas-size').value];if(!size)return;const scale=size[0]/canvas.width;texts.forEach(t=>t.size=Math.max(8,Math.round(t.size*scale)));[canvas.width,canvas.height]=size;changed();renderTexts();};
  $('canvas-fps').onchange=()=>{canvas.fps=num('canvas-fps',30);renderTransitionFrames();changed();};
  $('export-format').onchange=()=>{changed();const f=$('export-format').value;$('export-name').value=$('export-name').value.replace(/\.[^.]*$/,'')+'.'+f;$('export-codec').value=codecFor(f,$('export-codec').value);$('export-detail').textContent=f==='gif'?'GIF has no audio. For music, choose a video format.':f==='mp4'?'MP4 plays in most browsers, phones and video players.':'Export is saved locally; browser playback depends on the format and codec.';};
  for(const id of ['export-name','export-quality','export-codec','export-audio-bitrate'])$(id).addEventListener('input',changed);
  act('choose-folder',()=>choose('folder'));
  act('preview-button',async()=>{await api('validate',{project:project()});await startJob({kind:'render',project:project(),preview:true},true);});
  act('export-button',async()=>{const filename=$('export-name').value.trim();if(!filename||/[\\/]/.test(filename))throw new Error('Use a filename without folder separators.');await api('validate',{project:project()});await startJob({kind:'render',project:project(),output:outputPath($('export-folder').value,filename),quality:num('export-quality',20),codec:codecFor(filename.split('.').pop(),$('export-codec').value),overwrite:$('export-overwrite').checked});});
  act('cancel-job',async()=>{if(currentJob){await api('cancel',{id:currentJob});$('cancel-job').disabled=true;$('job-title').textContent='Cancelling…';}});
  act('edit-tab',()=>{ $('editor').hidden=false;$('converter').hidden=true;$('edit-tab').classList.add('active');$('convert-tab').classList.remove('active');$('edit-tab').setAttribute('aria-selected','true');$('convert-tab').setAttribute('aria-selected','false');renderPreview();});
  act('convert-tab',()=>{$('rhythm-audio').pause();$('editor').hidden=true;$('converter').hidden=false;$('convert-tab').classList.add('active');$('edit-tab').classList.remove('active');$('edit-tab').setAttribute('aria-selected','false');$('convert-tab').setAttribute('aria-selected','true');});
  act('choose-convert',()=>choose('media','convert'));
  act('paste-convert',()=>dialog('Choose a source','Paste one local video or audio file path.','',value=>addPaths(splitPaths(value),'convert')));
  $('convert-kind').onchange=populateConvertFormats;$('convert-format').onchange=()=>{updateConvertOutput();$('convert-codec').value=codecFor($('convert-format').value,$('convert-codec').value);};
  act('convert-button',async()=>{
    if(!convertSource)throw new Error('Choose a source file first.');
    const data={kind:$('convert-kind').value,source:convertSource.path,output:$('convert-output').value,overwrite:$('convert-overwrite').checked};
    const start=num('convert-start'),end=$('convert-end').value===''?null:num('convert-end');
    if(data.kind==='audio'){data.start=start;data.end=end;}
    else{
      if (!$('convert-speed').reportValidity()) return;
      const size=config.sizes[$('convert-size').value];data.options={effects:{...convertEffects},start,end,speed:num('convert-speed',1),mute:$('convert-mute').checked,codec:codecFor($('convert-format').value,$('convert-codec').value),quality:num('convert-quality',20),...(size?{width:size[0],height:size[1],fit:'contain'}:{})};}
    await startJob(data);
  });
  act('help',()=>{$('help-dialog').showModal();});act('close-help',()=>{$('help-dialog').close();});
  act('quit',async()=>{if(currentJob&&!confirm('Cancel the running export and close Cutgrain?'))return;if(dirty&&!confirm('Close Cutgrain with unsaved project edits?'))return;await api('shutdown',{});dirty=false;notice('Cutgrain is closed. You can close this tab.');});
  document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key==='s'){e.preventDefault();$('save-project').click();}if((e.ctrlKey||e.metaKey)&&e.key==='o'){e.preventDefault();$('open-project').click();}});
  window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
  new ResizeObserver(renderPreview).observe($('stage'));
  renderMedia();renderPreview();
  if (config.initial_project) {
    $('summary').textContent = 'Opening project…';
    try { await loadProject(config.initial_project); }
    finally { renderSummary(); }
  }
}

const convertEffects={};
function effectCSS(e={}) {
  const p={mono:'grayscale(1)',sepia:'sepia(1)',vivid:'saturate(1.3) contrast(1.08)',warm:'sepia(.2)',cool:'hue-rotate(10deg)',retro:'sepia(.2) saturate(.8)',vhs:'blur(.5px)',dream:'blur(.7px) brightness(1.04)',haunted:'brightness(.84) contrast(1.04) saturate(1.05)',moonlight:'brightness(.88) saturate(.75) hue-rotate(10deg)',faded:'brightness(1.015) contrast(.85) saturate(.75)'};
  return `${p[e.preset]||''} brightness(${1+(e.brightness||0)}) contrast(${e.contrast??1}) saturate(${e.saturation??1}) hue-rotate(${e.hue||0}deg) blur(${e.blur||0}px)`;
}
function timedEffectBounds(scope) {
  const clip = scope === 'clip' ? clips[selected] : null;
  const first = clip ? clipFrames(clipTime(selected)) : 0;
  const frames = scope === 'clip' ? (clip ? Math.max(1, clipFrames(clip.duration)) : 0) : clipFrames(clipTime(clips.length));
  const at = pausedRhythmTime();
  const frame = at === null ? -1 : clipFrames(at) - first;
  return {frames, playhead: frame >= 0 && frame < frames ? frame : null};
}
function refreshTimedEffectControls() {
  for (const group of document.querySelectorAll('[data-timed-scope]')) {
    const {frames, playhead} = timedEffectBounds(group.dataset.timedScope);
    const place = group.querySelector('[data-accent-place]');
    const option = place.querySelector('option[value=playhead]');
    option.disabled = playhead === null;
    option.textContent = playhead === null ? 'Soundtrack playhead (unavailable)' : `Soundtrack playhead · ${time(pausedRhythmTime())}`;
    group.querySelector('[data-accent-add]').disabled = !frames ||
      group.querySelectorAll('[data-accent]').length >= 32 || (place.value === 'playhead' && playhead === null);
  }
}
function renderTimedEffects(container, effects, scope, open) {
  if (!Object.keys(config.timed_effects || {}).length) return;
  const panel = document.createElement('details');
  panel.dataset.timedScope = scope;
  panel.className = 'timed-effects';
  panel.open = open;
  const startLabel = scope === 'clip' ? 'Clip start' : 'Movie start';
  const timeLabel = scope === 'clip' ? 'Start in clip (s)' : 'Start on timeline (s)';
  panel.innerHTML = `<summary>Timed video effects</summary><div class="timed-effects-controls">
    <label>Effect<select data-accent-preset></select></label>
    <label>Place at<select data-accent-place><option value="start">${startLabel}</option><option value="playhead">Soundtrack playhead</option></select></label>
    <button data-accent-add>Add effect</button>
    </div><p data-accent-status class="hint" role="status"></p><div data-accent-list></div>`;
  container.append(panel);
  const preset = panel.querySelector('[data-accent-preset]');
  const place = panel.querySelector('[data-accent-place]');
  const feedback = panel.querySelector('[data-accent-status]');
  const list = panel.querySelector('[data-accent-list]');
  preset.replaceChildren(...Object.entries(config.timed_effects).map(([type, spec]) => new Option(spec.label, type)));
  const status = (text='', error=false) => { feedback.textContent = text; feedback.classList.toggle('error',error); };
  const positionInputs = item => !config.timed_effects[item.type]?.positioned ? '' : ['x', 'y'].map(axis =>
    `<label>Center ${axis.toUpperCase()} (%)<input data-accent-field="${axis}" type="number" min="0" max="100" step="any" value="${roundSeconds((item[axis] ?? .5) * 100)}"></label>`
  ).join('');
  const renderItems = () => {
    list.innerHTML = (effects.accents || []).map((item,index) => `<div class="accent-item" data-accent="${index}">
      <div class="text-top"><strong>${esc(config.timed_effects[item.type]?.label || item.type)}</strong>
      <button class="quiet danger" data-accent-remove aria-label="Remove ${esc(config.timed_effects[item.type]?.label || item.type)}">Remove</button></div>
      <div class="two-fields">
        <label>${timeLabel}<input data-accent-field="start" type="number" min="0" step="any" value="${roundSeconds(item.start)}"></label>
        <label>Duration (s)<input data-accent-field="duration" type="number" min=".001" max="${maximumAccentSeconds}" step="any" value="${roundSeconds(item.duration)}"></label>
        <label>Strength (%)<input data-accent-field="strength" type="number" min="0" max="100" step="any" value="${roundSeconds(item.strength * 100)}"></label>
        ${positionInputs(item)}
        ${config.timed_effects[item.type]?.directional ? `<label>Travel angle (°)<input data-accent-field="angle" type="number" min="-180" max="180" step="any" value="${roundSeconds(item.angle ?? 0)}"></label>` : ''}
      </div></div>`).join('');
    for (const row of list.querySelectorAll('[data-accent]')) {
      const index = Number(row.dataset.accent), item = effects.accents[index];
      row.querySelector('[data-accent-remove]').onclick = () => {
        effects.accents.splice(index, 1);
        status();
        renderItems();
        changed();
        panel.querySelector('[data-accent-add]').focus();
      };
      for (const input of row.querySelectorAll('[data-accent-field]')) {
        input.onchange = () => {
          const field = input.dataset.accentField, raw = Number(input.value);
          const position = field === 'x' || field === 'y';
          const percent = field === 'strength' || position, isDuration = field === 'duration', direction = field === 'angle';
          const framesAtValue = isDuration ? Math.min(Math.floor(maximumAccentSeconds * canvas.fps), Math.max(1, clipFrames(raw))) : clipFrames(raw);
          const value = direction ? raw : percent ? raw / 100 : framesAtValue / canvas.fps;
          const candidate = {...item, [field]: value};
          const {frames} = timedEffectBounds(scope);
          const invalid = input.value === '' || !Number.isFinite(raw) || raw < (direction ? -180 : 0) ||
            (direction && raw > 180) || (percent && raw > 100) ||
            (isDuration && (raw < .001 || raw > maximumAccentSeconds));
          if (invalid ||
              clipFrames(candidate.duration) < 1 || clipFrames(candidate.start) + clipFrames(candidate.duration) > frames) {
            const previous = item[field] ?? (position ? .5 : 0);
            input.value = roundSeconds(percent ? previous * 100 : previous);
            status(direction && invalid ? 'Enter an angle from −180° to 180°.' : percent && invalid ? 'Enter a value from 0 to 100%.' :
              `Choose a span of one frame to 8 seconds inside the ${scope === 'clip' ? 'clip' : 'movie'}.`, true);
            return;
          }
          input.value = roundSeconds(percent ? value * 100 : value);
          item[field] = value;
          status();
          changed();
        };
      }
    }
    refreshTimedEffectControls();
  };
  place.onchange = () => { status(); refreshTimedEffectControls(); };
  panel.querySelector('[data-accent-add]').onclick = () => {
    const {frames, playhead} = timedEffectBounds(scope), spec = config.timed_effects[preset.value];
    const start = place.value === 'playhead' ? playhead : 0;
    const accents = effects.accents || [];
    if (!frames || start === null || accents.length >= 32) return;
    const duration = Math.min(frames-start, Math.max(1, clipFrames(spec.duration)));
    const accent = {type:preset.value, start:start / canvas.fps, duration:duration / canvas.fps, strength:spec.strength};
    if (spec.positioned) Object.assign(accent, {x:.5, y:.5});
    if (spec.directional) accent.angle = 0;
    effects.accents = [...accents, accent];
    status(`${spec.label} added at ${time(start / canvas.fps)}.`);
    renderItems();
    changed();
  };
  renderItems();
}
function renderEffectControls(id,e) {
  const container = $(id), timedOpen = container.querySelector('.timed-effects')?.open ?? !!e.accents?.length;
  const specs=[['brightness','Brightness',0,-1,1,.02],['gamma','Midtone gamma',1,.3,3,.05],['contrast','Contrast',1,.1,3,.05],['saturation','Saturation',1,0,3,.05],['hue','Hue',0,-180,180,1],['grain','Film grain',0,0,40,1],['vignette','Vignette',0,0,1,.05],['blur','Blur',0,0,10,.1],['sharpen','Sharpen',0,0,2,.1],['rgb_split','RGB separation',0,0,20,1],['hue_speed','Hue rotation speed',0,-720,720,'any','°/s']];
  $(id).innerHTML=`<label>Look<select data-fx="preset">${Object.entries(config.effects).map(([k,v])=>`<option value="${k}" ${k===(e.preset||'none')?'selected':''}>${esc(v)}</option>`).join('')}</select></label><div class="two-fields">${specs.map(([k,label,d,min,max,step,unit])=>`<label${unit?' class="wide"':''}>${label}${unit?` <span class="unit">${unit}</span>`:''}<input data-fx="${k}" type="number" min="${min}" max="${max}" step="${step}" value="${e[k]??d}"></label>`).join('')}</div>`;
  $(id).querySelectorAll('[data-fx]').forEach(el=>el.oninput=()=>{e[el.dataset.fx]=el.dataset.fx==='preset'?el.value:Number(el.value);if(id!=='convert-effects')changed();});
  if (id !== 'convert-effects') renderTimedEffects(container,e,id === 'clip-effects' ? 'clip' : 'movie',timedOpen);
}
function renderOverlays() {
  $('overlay-list').innerHTML=overlays.map((o,i)=>`<div class="text-item" data-overlay="${i}"><div class="text-top"><strong>${esc(o.name)}</strong><button class="quiet danger" data-remove-overlay="${i}">Remove</button></div><div class="two-fields">${[['start','Start (s)',0,86400,.1],['end','End (s)',0,86400,.1],['source_start','Start in source (s)',0,864000,.1],['opacity','Opacity',0,1,.05],['width','Frame width',.02,1,.05],['x','Horizontal position',0,1,.05],['y','Vertical position',0,1,.05]].map(([k,label,min,max,step])=>`<label>${label}<input data-overlay-key="${k}" type="number" min="${min}" max="${max}" step="${step}" value="${o[k]??''}" placeholder="Movie end"></label>`).join('')}<label>Fit<select data-overlay-key="fit"><option value="contain" ${o.fit==='contain'?'selected':''}>Keep proportions</option><option value="cover" ${o.fit==='cover'?'selected':''}>Fill height & crop</option></select></label></div><details><summary>Movement, crop & cutout</summary><div id="overlay-fly-${i}"></div><div id="overlay-crop-${i}"></div><div id="overlay-keyframes-${i}"></div><div class="two-fields"><label>Rotation (degrees)<input data-overlay-key="rotation" type="number" min="-360" max="360" value="${o.rotation||0}"></label><label>Fade in (s)<input data-overlay-key="fade_in" type="number" min="0" step=".05" value="${o.fade_in||0}"></label><label>Fade out (s)<input data-overlay-key="fade_out" type="number" min="0" step=".05" value="${o.fade_out||0}"></label><label>Mask start (s)<input data-overlay-key="mask_start" type="number" min="0" step=".01" value="${o.mask_start??o.source_start??0}"></label></div><label>Mask file<input data-overlay-key="mask" value="${esc(o.mask||'')}" placeholder="Local image or grayscale video path"></label><button data-matte="${i}" ${o.image?'disabled':''}>Create person mask</button><label>Key color<input data-chroma="${i}" placeholder="#00ff00" value="${esc(o.chroma?.color||'')}"></label></details></div>`).join('');
  overlays.forEach((o,i)=>{renderFlyControls('overlay-fly-'+i,o);renderCrop('overlay-crop-'+i,o);renderKeyframes('overlay-keyframes-'+i,o,true);});
  $('overlay-list').querySelectorAll('[data-overlay-key]').forEach(el=>el.oninput=()=>{const o=overlays[Number(el.closest('[data-overlay]').dataset.overlay)],k=el.dataset.overlayKey;o[k]=['fit','mask'].includes(k)?el.value:k==='end'&&el.value===''?null:Number(el.value);changed();});
  $('overlay-list').querySelectorAll('[data-matte]').forEach(el=>el.onclick=()=>{const i=Number(el.dataset.matte),o=overlays[i];startJob({kind:'matte',source:o.path,start:o.source_start||0,end:(o.source_start||0)+(o.end??total())-o.start,overlayIndex:i}).catch(e=>notice(e.message,true));});
  $('overlay-list').querySelectorAll('[data-chroma]').forEach(el=>el.onchange=()=>{overlays[Number(el.dataset.chroma)].chroma=el.value?{color:el.value,similarity:.12,blend:.05}:null;changed();});
  $('overlay-list').querySelectorAll('[data-remove-overlay]').forEach(el=>el.onclick=()=>{overlays.splice(Number(el.dataset.removeOverlay),1);renderOverlays();changed();});
}

init().catch(e=>notice(e.message,true));

function renderCrop(id, owner) {
  const c=owner.crop||{x:0,y:0,width:1,height:1};
  $(id).innerHTML=`<div class="two-fields">${[['x','Crop left'],['y','Crop top'],['width','Crop width'],['height','Crop height']].map(([k,label])=>`<label>${label}<input data-crop="${k}" type="number" min="0" max="1" step=".01" value="${c[k]}"></label>`).join('')}</div>`;
  $(id).querySelectorAll('[data-crop]').forEach(el=>el.oninput=()=>{owner.crop={...c,...owner.crop,[el.dataset.crop]:Number(el.value)};changed();});
}
function renderKeyframes(id, owner, isOverlay) {
  const keys=isOverlay?['width','x','y','rotation','offset_x','offset_y']:['zoom','x','y'];
  const names={width:'Width',zoom:'Zoom',x:'Horizontal',y:'Vertical',rotation:'Rotation',offset_x:'Horizontal offset',offset_y:'Vertical offset'};
  const points=owner.keyframes||[];
  $(id).innerHTML=`<div class="keyframes">${points.map((point,i)=>`<div class="keyframe" data-point="${i}"><div class="two-fields"><label>Time in clip (s)<input data-point-key="time" type="number" min="0" step="any" value="${roundSeconds(point.time)}"></label>${keys.map(k=>`<label>${names[k]}<input data-point-key="${k}" type="number" step="${k==='rotation'?1:.05}" value="${point[k]??(k==='zoom'?1:k==='width'?owner.width:k==='rotation'||k.startsWith('offset_')?0:.5)}"></label>`).join('')}<label>Movement<select data-point-key="ease">${[...Object.entries(motionCurves),['hold','Hold']].map(([k,v])=>`<option value="${k}" ${point.ease===k?'selected':''}>${v}</option>`).join('')}</select></label></div><button data-remove-point="${i}" class="quiet danger">Remove keyframe</button></div>`).join('')}<button data-add-point>Add keyframe</button></div>`;
  $(id).querySelector('[data-add-point]').onclick=()=>{const d=isOverlay?(owner.end??total())-owner.start:owner.duration;const time=points.length?Math.min(d,points.at(-1).time+1):0;if(points.length&&time<=points.at(-1).time){notice('The last keyframe is at the clip end. Edit its time before adding another.',true);return;}points.push({time,ease:'smooth',...Object.fromEntries(keys.map(k=>[k,points.at(-1)?.[k]??(k==='zoom'?1:owner[k]??(k==='rotation'||k.startsWith('offset_')?0:.5))]))});owner.keyframes=points;renderKeyframes(id,owner,isOverlay);changed();};
  $(id).querySelectorAll('[data-point-key]').forEach(el=>el.oninput=()=>{const i=Number(el.closest('[data-point]').dataset.point),key=el.dataset.pointKey;points[i][key]=key==='ease'?el.value:Number(el.value);changed();});
  $(id).querySelectorAll('[data-remove-point]').forEach(el=>el.onclick=()=>{points.splice(Number(el.dataset.removePoint),1);owner.keyframes=points;renderKeyframes(id,owner,isOverlay);changed();});
}
function audioPresetOptions(selected = 'none') {
  return Object.entries(config.audio_presets).map(([key, label]) =>
    `<option value="${esc(key)}" ${key===selected?'selected':''}>${esc(label)}</option>`).join('');
}
function renderSounds() {
  $('sound-list').innerHTML=audioTracks.map((t,i)=>`<div class="text-item" data-sound="${i}"><div class="text-top"><strong>${esc(t.name)}</strong><button data-remove-sound="${i}" class="quiet danger">Remove</button></div><div class="two-fields">${[['start','Timeline start (s)'],['source_start','Source start (s)'],['duration','Duration (s)'],['volume','Volume']].map(([k,label])=>`<label>${label}<input data-sound-key="${k}" type="number" min="0" step=".05" value="${t[k]}"></label>`).join('')}<label>Role<select data-sound-key="role"><option value="sfx" ${t.role==='sfx'?'selected':''}>Sound effect</option><option value="voice" ${t.role==='voice'?'selected':''}>Narration</option></select></label><label>Cleanup<select data-sound-preset>${audioPresetOptions(t.settings?.preset)}</select></label>${['fade_in','fade_out'].map(k=>`<label>${k==='fade_in'?'Fade in':'Fade out'} (s)<input data-sound-fade="${k}" type="number" min="0" step=".01" value="${t.settings?.[k]||0}"></label>`).join('')}</div></div>`).join('');
  $('sound-list').querySelectorAll('[data-sound-key],[data-sound-preset],[data-sound-fade]').forEach(el=>el.oninput=()=>{const t=audioTracks[Number(el.closest('[data-sound]').dataset.sound)],k=el.dataset.soundKey;if(k)t[k]=k==='role'?el.value:Number(el.value);else if(el.hasAttribute('data-sound-preset'))t.settings={...t.settings,preset:el.value};else t.settings={...t.settings,[el.dataset.soundFade]:Number(el.value)};changed();});
  $('sound-list').querySelectorAll('[data-remove-sound]').forEach(el=>el.onclick=()=>{audioTracks.splice(Number(el.dataset.removeSound),1);renderSounds();changed();});
}
function initEditingControls() {
  initOutlineDrawing();
  $('clip-freeze').onchange=()=>{const c=clips[selected];c.freeze_at=$('clip-freeze').checked?num('clip-freeze-at',c.start):null;if(c.freeze_at!=null)c.speed=1;renderInspector();changed();};
  $('clip-freeze-at').oninput=()=>{const c=clips[selected];if(c?.freeze_at!=null){c.freeze_at=num('clip-freeze-at');changed();}};
  act('add-sound',()=>choose('sound','sound'));
  act('paste-sound',()=>dialog('Add narration or sound effects','One local audio path per line.','',v=>addPaths(splitPaths(v),'sound')));
  act('import-captions',()=>dialog('Import captions','Paste timed subtitles in SRT or WebVTT format.','',async text=>{
    const imported=await api('captions',{text,size:canvas.width/14,canvas_width:canvas.width,style:$('caption-style').value});
    const next=[...texts,...imported.texts];
    await api('validate',{project:{...project(),texts:next}});
    texts=next;
    renderTexts();
    changed();
  },true));
  for(const [id,key] of [['clip-audio-preset','preset'],['clip-fade-in','fade_in'],['clip-fade-out','fade_out']])$(id).oninput=()=>{const c=clips[selected];if(c){c.settings={...c.settings,[key]:key==='preset'?$(id).value:num(id)};changed();}};
  act('zoom-clip',()=>{const c=clips[selected];c.keyframes=[{time:0,zoom:1,x:.5,y:.5,ease:'smooth'},{time:c.duration,zoom:1.3,x:.5,y:.5}];renderInspector();changed();});
  act('pan-clip',()=>{const c=clips[selected];c.keyframes=[{time:0,zoom:1.4,x:0,y:.5,ease:'smooth'},{time:c.duration,zoom:1.4,x:1,y:.5}];renderInspector();changed();});
  for (const [id, recipe] of [['punch-in-clip', 'beat-punch-in'], ['punch-out-clip', 'beat-punch-out'], ['zoom-cut-clip', 'zoom-into-cut']]) act(id, async () => {
    const clip = clips[selected], atRevision = revision;
    const {keyframes} = await api('clip-motion', {recipe, duration: clip.duration, fps: canvas.fps});
    if (revision !== atRevision || clips[selected] !== clip) return;
    clip.keyframes = keyframes;
    clip.motion = 'none';
    renderInspector();
    changed();
  });
  act('reset-motion',()=>{clips[selected].keyframes=[];renderInspector();changed();});
  act('analyze-pauses',()=>{const c=clips[selected];return startJob({kind:'pauses',source:c.path,start:c.start,end:c.start+c.duration*c.speed,threshold:num('pause-threshold',-38),minimum:num('pause-minimum',.45),padding:num('pause-padding',.12)});});
}

function renderTransitionFrames() {
  $('clip-duration').min = Math.min(.1, minimumClipFrames() / canvas.fps);
  $('clip-overlap').min = Math.min(.05, 1 / canvas.fps);
  const frames = Math.max(1, clipFrames(num('clip-overlap', .48)));
  const hint = $('transition-frames');
  hint.hidden = !clips[selected] || !outgoing(clips[selected], selected);
  hint.textContent = `${frames} ${frames === 1 ? 'frame' : 'frames'} · ${(frames / canvas.fps).toFixed(3)} seconds at ${canvas.fps} fps`;
}
function renderFlyControls(id, owner) {
  $(id).innerHTML=['entrance','exit'].map(key=>{const m=owner[key]||{type:'none',duration:.48,ease:'smooth'};return `<div class="fly-motion" data-fly="${key}"><strong>${key==='entrance'?'Enter from':'Exit toward'}</strong><div class="two-fields"><label>Direction<select data-fly-key="type">${['none','left','right','top','bottom'].map(k=>`<option ${m.type===k?'selected':''}>${k}</option>`).join('')}</select></label><label>Movement time (s)<input data-fly-key="duration" type="number" min=".01" max="10" step=".01" value="${m.duration}"></label><label>Curve<select data-fly-key="ease">${Object.entries(motionCurves).map(([k,v])=>`<option value="${k}" ${m.ease===k?'selected':''}>${v}</option>`).join('')}</select></label></div></div>`;}).join('');
  $(id).querySelectorAll('[data-fly-key]').forEach(el=>el.oninput=()=>{const key=el.closest('[data-fly]').dataset.fly,field=el.dataset.flyKey;owner[key]={type:'none',duration:.48,ease:'smooth',...owner[key],[field]:field==='duration'?Number(el.value):el.value};changed();});
}

function renderAnnotations() {
  $('annotation-list').innerHTML=annotations.map((a,i)=>`<div class="text-item" data-annotation="${i}"><div class="text-top"><strong>Outline ${i+1}</strong><button data-remove-annotation="${i}" class="quiet danger">Remove</button></div><div class="two-fields">${[['start','Start (s)',0],['end','End (s)',total()],['draw_duration','Trace time (s)',.3],['stroke','Line width',.004],['fill_opacity','Fill opacity',0],['fade_in','Fade in (s)',0],['fade_out','Fade out (s)',0]].map(([k,label,d])=>`<label>${label}<input data-annotation-key="${k}" type="number" min="0" step="${k==='stroke'?'.001':'.05'}" value="${a[k]??d}"></label>`).join('')}<label>Color<input data-annotation-key="color" type="color" value="${a.color||'#ffffff'}"></label><label class="check"><input data-annotation-key="closed" type="checkbox" ${a.closed!==false?'checked':''}> Close outline</label></div></div>`).join('');
  $('annotation-list').querySelectorAll('[data-annotation-key]').forEach(el=>el.oninput=()=>{const a=annotations[Number(el.closest('[data-annotation]').dataset.annotation)],k=el.dataset.annotationKey;a[k]=k==='color'?el.value:k==='closed'?el.checked:Number(el.value);changed();});
  $('annotation-list').querySelectorAll('[data-remove-annotation]').forEach(el=>el.onclick=()=>{annotations.splice(Number(el.dataset.removeAnnotation),1);renderAnnotations();changed();});
  renderAnnotationPreview();
}
function renderAnnotationPreview(at = selectedClipPreviewTime()) {
  const svg=$('annotation-preview');if(!svg)return;
  if ($('text-preview').hidden) return;
  const shapes = at === null ? [] : annotations.filter(a => (a.start ?? 0) <= at + 1e-7 && at + 1e-7 < (a.end ?? total()));
  if (drawingOutline && outlinePoints.length) shapes.push({points:outlinePoints,color:'#ffffff',stroke:.004,closed:false});
  svg.toggleAttribute('hidden', !drawingOutline && !shapes.length);
  svg.setAttribute('viewBox',`0 0 ${canvas.width} ${canvas.height}`);
  svg.innerHTML=shapes.map(a=>`<${a.closed===false?'polyline':'polygon'} points="${a.points.map(([x,y])=>`${x*canvas.width},${y*canvas.height}`).join(' ')}" fill="${a.closed===false||!a.fill_opacity?'none':esc(a.color||'#ffffff')}" fill-opacity="${a.fill_opacity||0}" stroke="${esc(a.color||'#ffffff')}" stroke-width="${(a.stroke||.004)*canvas.width}" stroke-linejoin="round"/>`).join('');
  svg.classList.toggle('drawing',drawingOutline);
}
function initOutlineDrawing() {
  act('draw-outline',()=>{if(!clips.length)throw new Error('Add a video or picture first.');if(annotations.length>=64)throw new Error('Use at most 64 outlines.');drawingOutline=!drawingOutline;if(drawingOutline){window.CutgrainWorkbench?.showProgram(true);renderedRevision=-1;renderPreview();}outlinePoints=[];$('draw-outline').textContent=drawingOutline?'Cancel drawing':'Draw outline';$('drawing-hint').hidden=!drawingOutline;renderAnnotationPreview();$('preview-frame').scrollIntoView({block:'center'});});
  const svg=$('annotation-preview');let pointer=null;
  const point=e=>{const r=svg.getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))];};
  svg.addEventListener('pointerdown',e=>{if(!drawingOutline)return;e.preventDefault();$('player').pause();pointer=e.pointerId;svg.setPointerCapture(pointer);outlinePoints=[point(e)];});
  svg.addEventListener('pointermove',e=>{if(pointer!==e.pointerId)return;const p=point(e),last=outlinePoints.at(-1);if(Math.hypot(p[0]-last[0],p[1]-last[1])>.002){outlinePoints.push(p);if(outlinePoints.length>512)outlinePoints=outlinePoints.filter((_,i)=>i%2===0);renderAnnotationPreview();}});
  const finish=e=>{if(pointer!==e.pointerId)return;pointer=null;if(outlinePoints.length>=2){let start=0;for(let i=0;i<selected;i++)start+=clips[i].duration-outgoing(clips[i],i);annotations.push({points:outlinePoints,start,end:Math.min(total(),start+clips[selected].duration),draw_duration:.3,fade_out:.1,stroke:.004,color:'#ffffff',opacity:1,fill_opacity:0,closed:true});drawingOutline=false;outlinePoints=[];$('draw-outline').textContent='Draw outline';$('drawing-hint').hidden=true;renderAnnotations();changed();}};
  svg.addEventListener('pointerup',finish);svg.addEventListener('pointercancel',()=>{pointer=null;outlinePoints=[];renderAnnotationPreview();});
}
