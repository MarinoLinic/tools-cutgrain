'use strict';
(() => {
  const track = $('timeline-track'), seek = $('desktop-timeline-seek');
  const lane = track?.closest('.desktop-timeline-lane');
  const viewport = lane?.parentElement, transport = viewport?.parentElement;
  const timeline = transport?.closest('.timeline');
  if (!timeline || !seek) return;

  const node = (tag, className, label) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (label) element.textContent = label;
    if (tag === 'button') element.type = 'button';
    return element;
  };
  const button = (label, action, handle) => {
    const result = node('button', null, label);
    result.title = action;
    result.setAttribute('aria-label', action);
    result.onclick = handle;
    return result;
  };

  const labels = node('div', 'cg-track-labels');
  labels.append(transport.querySelector('.desktop-timeline-clock'));
  const pictureLabel = node('div', 'cg-track-label cg-picture-label', 'Picture');
  const trackLabels = node('div', 'cg-layer-labels');
  const labelScroll = node('div', 'cg-label-scroll');
  labelScroll.append(trackLabels);
  labels.append(pictureLabel, labelScroll);
  transport.prepend(labels);
  transport.classList.add('cg-timeline-transport');
  track.classList.add('cg-picture-track');
  timeline.classList.add('cg-timeline');

  const ruler = node('div', 'cg-ruler');
  const ticks = node('div', 'cg-ruler-ticks');
  ticks.setAttribute('aria-hidden', 'true');
  const cueMarks = node('div', 'cg-ruler-markers');
  ruler.append(ticks, seek, cueMarks);
  const pinnedPicture = node('div', 'cg-pinned-picture');
  lane.prepend(ruler, pinnedPicture);
  const transitionBand = node('div', 'cg-transition-band');
  const layers = node('div', 'cg-layer-tracks');
  const layerGhost = node('div', 'cg-layer-ghost');
  layerGhost.hidden = true;
  layerGhost.setAttribute('aria-hidden', 'true');
  const layerMenu = node('div', 'cg-trim-menu');
  layerMenu.id = 'cg-layer-menu';
  layerMenu.setAttribute('popover', 'auto');
  layerMenu.setAttribute('aria-label', 'Timeline layer actions');
  timeline.append(layerMenu);
  const playhead = node('div', 'cg-playhead');
  const ghost = node('div', 'cg-trim-ghost');
  const insertion = node('div', 'cg-drop-marker');
  const snapLine = node('div', 'cg-snap-line');
  playhead.setAttribute('aria-hidden', 'true');
  ghost.setAttribute('aria-hidden', 'true');
  insertion.setAttribute('aria-hidden', 'true');
  snapLine.setAttribute('aria-hidden', 'true');
  ghost.hidden = insertion.hidden = snapLine.hidden = true;
  const empty = node('div', 'cg-empty-picture', 'Add footage from Source to start the edit.');
  pinnedPicture.append(track, empty, transitionBand);
  lane.append(layers, playhead, ghost, insertion, snapLine);

  function insertAt(clientX) {
    if (!length) return 0;
    const rect = lane.getBoundingClientRect();
    const frame = (clientX - rect.left) * length / rect.width;
    const before = spans.findIndex(span => frame < (span.start + span.next) / 2);
    return before < 0 ? spans.length : before;
  }

  let sourceDrop = false, dropTargets = [];
  function clearSourceDrop() {
    if (!sourceDrop) return;
    sourceDrop = false;
    insertion.hidden = true;
    snapLine.hidden = true;
    empty.classList.remove('cg-drop-ready');
  }
  viewport.addEventListener('dragover', event => {
    const source = window.CutgrainSourceMonitor;
    if (!source || !event.dataTransfer.types.includes(source.dragType)) return;
    const visualLayers = event.target.closest('.cg-lane-overlays');
    if (!visualLayers && !event.target.closest('.cg-pinned-picture')) {
      clearSourceDrop();
      return;
    }
    event.preventDefault();
    event.dataTransfer.dropEffect = 'copy';
    if (!sourceDrop) dropTargets = snapTargets();
    sourceDrop = true;
    if (visualLayers) {
      position(insertion, dropFrame(event));
      insertion.hidden = false;
      return;
    }
    const index = insertAt(event.clientX);
    snapLine.hidden = true;
    if (length) {
      position(insertion, index < spans.length ? spans[index].start : length);
      insertion.hidden = false;
    } else {
      empty.classList.add('cg-drop-ready');
    }
  });
  viewport.addEventListener('dragleave', event => {
    if (!viewport.contains(event.relatedTarget)) clearSourceDrop();
  });
  viewport.addEventListener('drop', event => {
    const source = window.CutgrainSourceMonitor;
    if (!source || !event.dataTransfer.types.includes(source.dragType)) return;
    const visualLayers = event.target.closest('.cg-lane-overlays');
    if (!visualLayers && !event.target.closest('.cg-pinned-picture')) {
      clearSourceDrop();
      return;
    }
    event.preventDefault();
    const entry = source.entryForDrag(event.dataTransfer.getData(source.dragType));
    const index = insertAt(event.clientX);
    const frame = visualLayers ? dropFrame(event) : 0;
    clearSourceDrop();
    if (!entry) return;
    if (visualLayers) {
      window.CutgrainWorkbench.addLayers('overlays', frame, [entry.clip], entry.recipe);
    } else {
      window.CutgrainWorkbench.perform('insert', index, entry);
    }
  });
  document.addEventListener('dragend', clearSourceDrop);

  const zoom = node('div', 'cg-timeline-zoom');
  zoom.setAttribute('aria-label', 'Timeline view controls');
  const fit = button('Fit', 'Fit timeline to window', () => setZoom(1));
  const less = button('\u2212', 'Zoom out timeline', () => setZoom(scale / 1.65));
  const more = button('+', 'Zoom in timeline', () => setZoom(scale * 1.65));
  let snapping = true;
  const snap = button('Snap', 'Snap to playhead, cuts, markers, and layers. Hold Alt to bypass.', () => {
    snapping = !snapping;
    snap.setAttribute('aria-pressed', String(snapping));
    snapLine.hidden = true;
  });
  snap.id = 'cg-timeline-snap';
  snap.setAttribute('aria-pressed', 'true');
  zoom.append(snap, less, more, fit);
  const heading = timeline.querySelector('.panel-heading');
  if (heading) heading.append(zoom);
  else transport.before(zoom);

  let spans = [], length = 0, scale = 1;
  let timingSignature = '', layerSignature = '', tickSignature = '', markerSignature = '';
  let gesture = null, suppressClick = false, scrubRequest = 0, dragScrollRequest = 0;
  let layoutRequest = 0;
  const maximumWidth = 2 ** 23;
  const projectFPS = () => canvas.fps;
  const labelTime = frames => {
    if (!Number.isInteger(projectFPS())) return time(frames / projectFPS());
    const fps = projectFPS(), seconds = Math.floor(frames / fps);
    const two = n => String(n).padStart(2, '0');
    const hours = Math.floor(seconds / 3600);
    return (hours ? two(hours) + ':' : '') + two(Math.floor(seconds / 60) % 60) +
      ':' + two(seconds % 60) + ':' + two(frames % fps);
  };
  const clampFrame = value => Math.min(Math.max(0, length - 1), Math.max(0, Math.round(value)));
  function frameAt(clientX) {
    const rect = lane.getBoundingClientRect();
    return clampFrame((clientX - rect.left) * length / rect.width);
  }
  function snapTargets(layer) {
    const targets = new Set([0, length, Number(seek.value)]);
    for (const span of spans) targets.add(span.start);
    for (const mark of markers) targets.add(clipFrames(mark.time));
    for (const group of currentLayers()) {
      if (!window.CutgrainWorkbench.isMediaLayer(group.kind)) continue;
      for (const item of group.items) {
        if (group.kind === layer?.collection && item.index === layer.index) continue;
        targets.add(item.first);
        targets.add(item.last);
      }
    }
    return [...targets].filter(frame => frame >= 0 && frame <= length);
  }

  function snapGesture(delta, edges, targets, minimum, maximum, bypass) {
    snapLine.hidden = true;
    if (!snapping || bypass) return delta;
    const range = Math.min(7 * length / lane.getBoundingClientRect().width, projectFPS() / 3);
    let nearest = null, distance = range;
    for (const target of targets) {
      for (const edge of edges) {
        const aligned = target - edge;
        const difference = Math.abs(delta - aligned);
        if (aligned < minimum || aligned > maximum || difference > distance) continue;
        distance = difference;
        nearest = {target, aligned};
      }
    }
    if (!nearest) return delta;
    position(snapLine, nearest.target);
    snapLine.hidden = false;
    return nearest.aligned;
  }

  function dropFrame(event) {
    return snapGesture(frameAt(event.clientX), [0], dropTargets, 0, length - 1, event.altKey);
  }
  const fraction = frame => 100 * frame / (length || 1) + '%';
  const position = (element, start, end) => {
    element.style.left = fraction(start);
    if (end !== undefined) element.style.width = fraction(end - start);
  };

  function setZoom(value) {
    if (!length || !viewport.clientWidth) return;
    const frame = clampFrame(Number(seek.value));
    const at = lane.offsetWidth * frame / length - viewport.scrollLeft;
    const upper = Math.max(1, Math.min(256, maximumWidth / viewport.clientWidth,
      96 * length / viewport.clientWidth));
    scale = Math.max(1, Math.min(upper, value));
    updateWidth();
    viewport.scrollLeft = scale === 1 ? 0 : lane.offsetWidth * frame / length - at;
    scheduleLayout();
  }

  function paintPlayhead(value = Number(seek.value)) {
    const frame = clampFrame(value);
    playhead.hidden = !length;
    position(playhead, frame);
    playhead.style.top = viewport.scrollTop + 'px';
  }

  function paintRuler() {
    const width = lane.offsetWidth;
    if (!length || !width) {
      tickSignature = '';
      ticks.replaceChildren();
      return;
    }
    const fps = projectFPS(), framesPerPixel = length / width;
    const guess = framesPerPixel * 84;
    const inSeconds = [0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
    const intervals = [1, 2, 5, ...inSeconds.map(value => Math.max(1, Math.round(value * fps)))]
      .sort((a, b) => a - b);
    const hour = Math.ceil(3600 * fps);
    const step = intervals.find(interval => interval >= guess) ?? Math.ceil(guess / hour) * hour;
    const minor = step % 5 === 0 ? step / 5 : step % 2 === 0 ? step / 2 : 0;
    const start = Math.max(0, Math.floor(viewport.scrollLeft * framesPerPixel / step - 1) * step);
    const end = Math.min(length, Math.ceil((viewport.scrollLeft + viewport.clientWidth) * framesPerPixel / step + 1) * step);
    const key = [length, fps, width, start, end].join(':');
    if (key === tickSignature) return;
    tickSignature = key;
    const marks = document.createDocumentFragment();
    for (let frame = start; frame < end; frame += step) {
      const major = node('span', 'cg-tick cg-major-tick', labelTime(frame));
      position(major, frame);
      marks.append(major);
      for (let distance = minor; distance > 0 && distance < step && frame + distance < length; distance += minor) {
        const small = node('span', 'cg-tick cg-minor-tick');
        position(small, frame + distance);
        marks.append(small);
      }
    }
    ticks.replaceChildren(marks);
  }

  function paintMarkers() {
    const visible = length ? markers.map(marker => ({label: marker.label, frame: clipFrames(marker.time)}))
      .filter(marker => marker.frame >= 0 && marker.frame < length) : [];
    const key = length + ':' + JSON.stringify(visible);
    if (markerSignature === key) return;
    markerSignature = key;
    const elements = visible.map(({label, frame}) => {
      const title = 'Marker ' + label + ' at ' + labelTime(frame);
      const marker = button('', title, () => {
        if (window.CutgrainWorkbench?.seek) window.CutgrainWorkbench.seek(frame);
        else {
          seek.value = String(frame);
          seek.dispatchEvent(new Event('input'));
        }
      });
      marker.className = frame === 0 ? 'cg-ruler-marker cg-ruler-origin' : 'cg-ruler-marker';
      position(marker, frame);
      return marker;
    });
    cueMarks.replaceChildren(...elements);
  }

  function updateWidth() {
    const width = Math.min(maximumWidth, Math.max(1, Math.round(viewport.clientWidth * scale)));
    lane.style.setProperty('--cg-lane-width', scale === 1 ? '100%' : width + 'px');
    paintRuler();
    less.disabled = fit.disabled = !length || scale <= 1;
    more.disabled = !length || scale >= 256 || width >= maximumWidth || width / length >= 96;
    snap.disabled = !length;
  }

  function paintPictures() {
    transitionBand.replaceChildren();
    for (const [index, span] of spans.entries()) {
      const item = track.children[index];
      if (!item) continue;
      position(item, span.start, span.next);
      item.dataset.layoutStart = String(span.start);
      if (!item.querySelector('.cg-handle')) {
        for (const edge of ['in', 'out']) {
          const handle = node('span', 'cg-handle cg-handle-' + edge);
          handle.dataset.edge = edge;
          handle.setAttribute('aria-hidden', 'true');
          item.append(handle);
        }
      }
      item.classList.toggle('cg-short-clip', (span.next - span.start) / (length || 1) * lane.offsetWidth < 32);
      if (span.overlap > 0) {
        const band = node('div', 'cg-transition-block');
        const name = config?.transitions[clips[index].transition.type] || clips[index].transition.type;
        const title = 'Edit ' + name + ', ' + span.overlap + ' output frames';
        const control = button(name, title, () => window.CutgrainWorkbench.inspectTransition(index));
        control.className = 'cg-transition-control';
        band.title = title;
        position(band, span.next, span.next + span.overlap);
        band.append(control);
        transitionBand.append(band);
      }
    }
  }

  function currentLayers() {
    if (!length) return [];
    const fps = projectFPS(), end = length / fps;
    const atOrAfter = seconds => Math.ceil(seconds * fps - 1e-8);
    const clean = (items, role, startOf, endOf, labelOf) => items.map((item, index) => {
      const start = startOf(item) ?? 0;
      const first = Math.max(0, role === 'audio_tracks' ? Math.floor(start * fps + 1e-8) : atOrAfter(start));
      const last = Math.min(length, atOrAfter(endOf(item) ?? end));
      return {first, last, name: labelOf(item, index), index, kind: role, image: item.image};
    }).filter(item => item.name && item.last > item.first);
    return [
      {label: 'Video & photo layers', kind: 'overlays',
        items: clean(overlays, 'overlays', o => o.start, o => o.end, (o, i) => o.name || 'Overlay ' + (i + 1))},
      {label: 'Captions', kind: 'texts',
        items: clean(texts, 'texts', t => t.start, t => t.end, t => t.text.trim())},
      {label: 'Highlights', kind: 'annotations',
        items: clean(annotations, 'annotations', a => a.start, a => a.end, (_, i) => 'Outline ' + (i + 1))},
      {label: 'Clip audio', kind: 'clip_audio',
        items: spans.flatMap((span, index) => clips[index].audio && clips[index].volume !== 0 &&
          clips[index].freeze_at == null ? [{index, kind: 'clip_audio', first: span.start, last: span.start + span.frames,
            name: clips[index].name}] : [])},
      {label: 'Audio layers', kind: 'audio_tracks',
        items: clean(audioTracks, 'audio_tracks', a => a.start, a => a.start + a.duration,
          (a, i) => a.name || 'Audio ' + (i + 1))},
      {label: 'Music', kind: 'music',
        items: music ? clean([music], 'music', () => 0, m => m.loop ? end : Math.min(end, m.duration - m.start),
          m => m.name || 'Music') : []}
    ].filter(group => group.items.length || group.kind === 'overlays');
  }

  function paintLayerSelection() {
    const selectedLayer = window.CutgrainWorkbench?.selectedLayer();
    const focusedLayer = selectedLayer ? selectedLayer.collection + '-' + selectedLayer.index : null;
    layers.querySelectorAll('button').forEach(button => {
      const active = button.dataset.layer === focusedLayer ||
        (!focusedLayer && button.dataset.layer === 'clip_audio-' + selected);
      button.setAttribute('aria-pressed', String(active));
    });
    timeline.classList.toggle('cg-has-layer-selection', !!selectedLayer);
  }

  function paintLayers() {
    const groups = currentLayers();
    const signature = JSON.stringify(groups);
    if (signature === layerSignature) {
      paintLayerSelection();
      return;
    }
    layerSignature = signature;
    const active = document.activeElement?.dataset.layer;
    const newLabels = document.createDocumentFragment(), newTracks = document.createDocumentFragment();
    for (const {label, kind, items} of groups) {
      const editable = window.CutgrainWorkbench?.isMediaLayer(kind);
      const rows = [], titles = node('div', editable ? 'cg-layer-labels-group' : 'cg-track-label cg-layer-label', editable ? '' : label);
      const group = node('div', 'cg-type-lane cg-lane-' + kind);
      group.setAttribute('role', 'group');
      group.setAttribute('aria-label', label);
      const sorted = items.slice().sort((a, b) => kind === 'overlays' ? b.index - a.index
        : kind === 'audio_tracks' ? a.index - b.index : a.first - b.first || a.index - b.index);
      for (const item of sorted) {
        let row = editable ? rows.length : rows.findIndex(end => end <= item.first);
        if (row === -1) row = rows.length;
        rows[row] = item.last;
        const rowLabel = kind === 'overlays' ? (item.image ? 'Photo ' : 'Video ') + (item.index + 1)
          : kind === 'audio_tracks' ? 'Audio ' + (item.index + 1) : label;
        if (editable) titles.append(node('div', 'cg-track-label cg-layer-row-label', rowLabel));
        const entry = node('button', 'cg-layer-item' + (editable ? ' cg-editable-layer' : ''), item.name);
        entry.dataset.layer = item.kind + '-' + item.index;
        entry.style.setProperty('--cg-layer-row', row);
        position(entry, item.first, item.last);
        entry.title = item.name + ' (' + labelTime(item.first) + ' to ' + labelTime(item.last) + ')';
        entry.setAttribute('aria-label', rowLabel + ', ' + entry.title);
        if (editable) {
          entry.setAttribute('aria-keyshortcuts', 'Alt+ArrowLeft Alt+ArrowRight Shift+F10 Delete');
          for (const edge of ['in', 'out']) {
            const handle = node('span', 'cg-handle cg-handle-' + edge);
            handle.dataset.edge = edge;
            handle.setAttribute('aria-hidden', 'true');
            entry.append(handle);
          }
          const target = {collection: kind, index: item.index, first: item.first, last: item.last};
          entry.addEventListener('pointerdown', event => beginGesture(event, group, entry, item.index, target, row));
          entry.oncontextmenu = event => {
            event.preventDefault();
            window.CutgrainWorkbench.layerOptions(layerMenu, target, event);
          };
          entry.onkeydown = event => {
            if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
              event.preventDefault();
              window.CutgrainWorkbench.layerOptions(layerMenu, target, event);
            } else if (event.altKey && ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
              event.preventDefault();
              window.CutgrainWorkbench.editLayer(kind, item.index, 'move', event.key === 'ArrowLeft' ? -1 : 1);
            } else if (event.key === 'Delete') {
              event.preventDefault();
              window.CutgrainWorkbench.editLayer(kind, item.index, 'remove');
            }
          };
        }
        entry.onclick = () => {
          if (item.kind === 'clip_audio') {
            window.CutgrainWorkbench.selectLayer(null);
            selectClip(item.index);
          } else window.CutgrainWorkbench?.focusLayer?.(item.kind, item.index);
          paintLayerSelection();
        };
        group.append(entry);
      }
      if (!items.length) {
        titles.append(node('div', 'cg-track-label cg-layer-row-label', 'Video & photo'));
        const target = node('span', 'cg-layer-empty', 'Drop a source here or choose + Layer.');
        group.append(target);
      }
      titles.style.setProperty('--cg-track-rows', rows.length);
      group.style.setProperty('--cg-track-rows', rows.length);
      newLabels.append(titles);
      newTracks.append(group);
    }
    trackLabels.replaceChildren(newLabels);
    layers.replaceChildren(newTracks);
    paintLayerSelection();
    if (active) {
      const layer = window.CutgrainWorkbench?.selectedLayer();
      const key = layer ? layer.collection + '-' + layer.index : active;
      [...layers.querySelectorAll('button')].find(item => item.dataset.layer === key)?.focus({preventScroll: true});
    }
  }

  function updateLayout() {
    let cursor = 0;
    spans = clips.map((clip, index) => {
      const duration = Number.isFinite(clip.duration) ? clip.duration : 0;
      const frames = Math.max(1, clipFrames(duration));
      const requested = outgoing(clip, index);
      const overlap = Number.isFinite(requested) ? Math.max(0, Math.min(frames - 1, clipFrames(requested))) : 0;
      const start = cursor;
      cursor += frames - overlap;
      return {start, next: cursor, overlap, frames};
    });
    length = cursor;
    if (!length) scale = 1;
    empty.hidden = !!length;
    track.hidden = !length;
    const signature = String(projectFPS()) + ':' + spans.map(({next, overlap}, i) =>
      next + '/' + overlap + '/' + clips[i].transition.type).join(',') + ':' + lane.offsetWidth;
    if (signature !== timingSignature || track.children.length !== spans.length ||
      [...track.children].some((child, i) => child.dataset.layoutStart !== String(spans[i]?.start))) {
      timingSignature = signature;
      paintPictures();
    }
    updateWidth();
    paintLayers();
    paintMarkers();
    paintPlayhead();
  }

  const originalTimeline = renderTimeline;
  renderTimeline = () => {
    originalTimeline();
    updateLayout();
  };
  const originalSummary = renderSummary;
  const scheduleLayout = () => {
    if (layoutRequest) return;
    layoutRequest = requestAnimationFrame(() => { layoutRequest = 0; updateLayout(); });
  };
  renderSummary = () => {
    originalSummary();
    scheduleLayout();
  };
  new ResizeObserver(scheduleLayout).observe(viewport);
  viewport.addEventListener('scroll', () => {
    labelScroll.scrollTop = viewport.scrollTop;
    paintPlayhead();
    paintRuler();
  }, {passive: true});
  new MutationObserver(() => paintPlayhead()).observe(seek,
    {attributes: true, attributeFilter: ['aria-valuetext']});

  function seekAt(clientX) {
    if (!length) return;
    const next = frameAt(clientX);
    paintPlayhead(next);
    if (scrubRequest) cancelAnimationFrame(scrubRequest);
    scrubRequest = requestAnimationFrame(() => {
      scrubRequest = 0;
      const engine = window.CutgrainWorkbench;
      if (engine?.seek) engine.seek(next);
      else {
        seek.value = String(next);
        seek.dispatchEvent(new Event('input'));
      }
    });
  }

  ruler.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0 || !length || event.target.closest('.cg-ruler-marker')) return;
    event.preventDefault();
    seek.focus({preventScroll: true});
    ruler.setPointerCapture(event.pointerId);
    seekAt(event.clientX);
  });
  ruler.addEventListener('pointermove', event => {
    if (ruler.hasPointerCapture(event.pointerId)) seekAt(event.clientX);
  });
  ruler.addEventListener('pointerup', event => {
    if (ruler.hasPointerCapture(event.pointerId)) seekAt(event.clientX);
  });

  seek.addEventListener('input', event => {
    if (!event.isTrusted || !window.CutgrainWorkbench?.seek) return;
    event.stopImmediatePropagation();
    window.CutgrainWorkbench.seek(Number(seek.value));
  }, true);

  function stopGesture() {
    if (!gesture) return;
    if (dragScrollRequest) cancelAnimationFrame(dragScrollRequest);
    dragScrollRequest = 0;
    const {pointer, clip, surface} = gesture;
    gesture = null;
    ghost.hidden = insertion.hidden = layerGhost.hidden = snapLine.hidden = true;
    clip.classList.remove('cg-drag-clip');
    if (surface.hasPointerCapture(pointer)) surface.releasePointerCapture(pointer);
  }

  function beginGesture(event, surface, clip, index, layer, row) {
    if (!event.isPrimary || event.button !== 0 || gesture || !window.CutgrainWorkbench?.perform) return;
    const edge = event.target.closest('[data-edge]')?.dataset.edge;
    gesture = {pointer: event.pointerId, clip, index, edge, surface, layer, row, origin: event.clientX,
      frameScale: length / lane.getBoundingClientRect().width, revision, scrollStart: viewport.scrollLeft,
      target: index, delta: 0, targets: layer || edge ? snapTargets(layer) : []};
  }
  track.addEventListener('pointerdown', event => {
    const clip = event.target.closest('.timeline-clip');
    const index = Number(clip?.dataset.select);
    if (clip && spans[index]) beginGesture(event, track, clip, index);
  });
  function paintGesture(clientX) {
    if (gesture.revision !== revision || !gesture.clip.isConnected) { stopGesture(); return; }
    const distance = clientX - gesture.origin + viewport.scrollLeft - gesture.scrollStart;
    if (gesture.layer) {
      const {edge, layer: {first, last}, row, surface} = gesture;
      const minimum = edge === 'out' ? first + 1 - last : -first;
      const maximum = edge === 'in' ? last - first - 1 : length - last;
      const requested = Math.min(maximum, Math.max(minimum, Math.round(distance * gesture.frameScale)));
      const edges = edge === 'in' ? [first] : edge === 'out' ? [last] : [first, last];
      const delta = snapGesture(requested, edges, gesture.targets, minimum, maximum, gesture.bypassSnap);
      gesture.delta = delta;
      const start = first + (edge === 'out' ? 0 : delta);
      const end = last + (edge === 'in' ? 0 : delta);
      position(layerGhost, start, end);
      layerGhost.style.setProperty('--cg-layer-row', row);
      layerGhost.textContent = labelTime(start) + ' – ' + labelTime(end);
      if (layerGhost.parentElement !== surface) surface.append(layerGhost);
      layerGhost.hidden = false;
    } else if (gesture.edge) {
      const span = spans[gesture.index];
      const origin = gesture.edge === 'in' ? span.start : span.next;
      const delta = Math.round(distance * gesture.frameScale);
      gesture.delta = snapGesture(delta, [origin], gesture.targets, -origin, length - origin, gesture.bypassSnap);
      position(ghost, Math.max(0, Math.min(length, origin + gesture.delta)));
      ghost.hidden = false;
    } else {
      const local = (clientX - lane.getBoundingClientRect().left) * gesture.frameScale;
      const before = spans.findIndex(span => local < (span.start + span.next) / 2);
      const at = before === -1 ? spans.length : before;
      gesture.target = at > gesture.index ? at - 1 : at;
      position(insertion, at < spans.length ? spans[at].start : length);
      insertion.hidden = gesture.target === gesture.index;
    }
  }

  function scrollDuringDrag() {
    dragScrollRequest = 0;
    if (!gesture?.active) return;
    const {left, right} = viewport.getBoundingClientRect();
    const delta = Math.round(Math.max(-18, Math.min(18,
      (gesture.clientX < left + 36 ? gesture.clientX - left - 36
        : Math.max(0, gesture.clientX - right + 36)) / 3)));
    const before = viewport.scrollLeft;
    viewport.scrollLeft += delta;
    if (before !== viewport.scrollLeft) {
      paintGesture(gesture.clientX);
      if (gesture) dragScrollRequest = requestAnimationFrame(scrollDuringDrag);
    }
  }

  viewport.addEventListener('pointermove', event => {
    if (!gesture || gesture.pointer !== event.pointerId) return;
    if (!event.buttons) { stopGesture(); return; }
    if (!gesture.active && Math.abs(event.clientX - gesture.origin) < 5) return;
    if (!gesture.active) {
      gesture.surface.setPointerCapture(event.pointerId);
      gesture.clip.classList.add('cg-drag-clip');
      gesture.active = true;
    }
    gesture.clientX = event.clientX;
    gesture.bypassSnap = event.altKey;
    paintGesture(event.clientX);
    if (gesture && !dragScrollRequest && viewport.scrollWidth > viewport.clientWidth) {
      dragScrollRequest = requestAnimationFrame(scrollDuringDrag);
    }
  });
  window.addEventListener('pointerup', async event => {
    if (!gesture || gesture.pointer !== event.pointerId) return;
    const current = gesture;
    stopGesture();
    if (!current.active) return;
    suppressClick = true;
    setTimeout(() => { suppressClick = false; }, 0);
    if (current.revision !== revision) return;
    try {
      if (current.layer && current.delta) {
        const {collection, index} = current.layer;
        await window.CutgrainWorkbench.editLayer(collection, index,
          current.edge ? 'trim-' + current.edge : 'move', current.delta);
      } else if (!current.layer && current.edge && current.delta) {
        await window.CutgrainWorkbench.perform('trim', current.index, current.edge === 'in' ? 'left' : 'right', current.delta);
      } else if (!current.layer && !current.edge && current.target !== current.index) {
        await window.CutgrainWorkbench.perform('move', current.index, current.target);
      }
    } catch (error) {
      notice(error.message, true);
    }
  });
  viewport.addEventListener('click', event => {
    if (!suppressClick) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    suppressClick = false;
  }, true);
  window.addEventListener('pointercancel', stopGesture);
  window.addEventListener('blur', stopGesture);
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && gesture?.active) {
      stopGesture();
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
  window.CutgrainLayerTimeline = {paintSelection: paintLayerSelection};
  updateLayout();
})();
