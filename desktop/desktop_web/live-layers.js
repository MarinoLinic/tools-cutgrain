'use strict';

(() => {
  const active = new Map();

  function geometry(entry, layer) {
    const {x = 0, y = 0, width = 1, opacity = 1, fit = 'contain'} = layer;
    const previous = entry.geometry;
    if (previous?.x === x && previous.y === y && previous.width === width &&
        previous.opacity === opacity && previous.fit === fit) return;
    entry.geometry = {x, y, width, opacity, fit};
    Object.assign(entry.node.style, {
      position: 'absolute',
      width: 100 * width + '%',
      height: fit === 'cover' ? '100%' : 'auto',
      left: 100 * x * (1 - width) + '%',
      top: 100 * y + '%',
      transform: 'translateY(' + -100 * y + '%)',
      opacity: String(opacity),
      objectFit: fit === 'cover' ? 'cover' : 'contain',
    });
  }

  function setPlaying(entry, playing) {
    if (entry.playing === playing) return;
    entry.playing = playing;
    entry.version++;
    entry.playBlocked = false;
    entry.realign = true;
  }

  async function play(entry) {
    const version = entry.version;
    entry.playPending = true;
    try {
      await entry.node.play();
      if (!entry.attached || !entry.playing) entry.node.pause();
    } catch {
      // A paused or unloaded source aborts its pending play. Retry a subsequent
      // play gesture, while avoiding a rejected promise on every Program frame.
      if (entry.attached && entry.version === version) entry.playBlocked = true;
    } finally {
      entry.playPending = false;
    }
  }

  function sync(entry) {
    if (!entry.attached || !entry.video) return;
    const player = entry.node;
    if (!entry.playing && !player.paused) player.pause();
    if (!player.readyState) return;

    const duration = Number.isFinite(player.duration) && player.duration > 0 ? player.duration : null;
    const sourceTime = duration === null ? entry.seconds : entry.seconds % duration;
    // Seek slightly inside the target frame, including near fractional source offsets.
    const inset = Math.min(0.002, 0.06 / entry.fps);
    const target = duration === null ? sourceTime + inset :
      Math.min(Math.max(0, duration - 0.0005), sourceTime + inset);
    const difference = Math.abs(player.currentTime - target);
    const freeRunning = entry.playing && !entry.realign && !player.paused;
    const drift = freeRunning && duration !== null ? Math.min(difference, Math.max(0, duration - difference)) : difference;
    const tolerance = freeRunning ? Math.min(0.12, Math.max(0.07, 2 / entry.fps)) : Math.min(0.004, 0.15 / entry.fps);
    const changedTarget = entry.lastSeek === null || Math.abs(entry.lastSeek - target) > 1e-8;
    if (!player.seeking) {
      if (drift > tolerance && (freeRunning || entry.realign || changedTarget)) {
        try {
          player.currentTime = target;
          entry.lastSeek = target;
        } catch {
          // Media can announce metadata while it is still becoming seekable.
          return;
        }
      }
      entry.realign = false;
    }
    if (entry.playing && !player.seeking && player.readyState >= 2 && player.paused &&
        !entry.playPending && !entry.playBlocked) play(entry);
  }

  function create(layer, video) {
    const node = document.createElement(video ? 'video' : 'img');
    node.className = video ? 'cg-live-layer cg-live-layer-video' : 'cg-live-layer';
    node.setAttribute('aria-hidden', 'true');
    const entry = {
      node, video, id: layer.id, attached: true, geometry: null, playing: false, version: 0,
      playPending: false, playBlocked: false, realign: true, seconds: 0, fps: 30, lastSeek: null,
      first: null, offset: null,
    };
    if (video) {
      node.preload = 'auto';
      node.defaultMuted = true;
      node.muted = true;
      node.playsInline = true;
      node.loop = true;
      node.disablePictureInPicture = true;
      node.disableRemotePlayback = true;
      for (const kind of ['loadedmetadata', 'canplay', 'seeked', 'ended']) {
        node.addEventListener(kind, () => sync(entry));
      }
    } else {
      node.alt = '';
    }
    node.src = mediaURL(layer.id);
    return entry;
  }

  function release(entry) {
    entry.attached = false;
    entry.node.remove();
    if (entry.video) {
      entry.node.pause();
      entry.node.removeAttribute('src');
      entry.node.load();
    }
  }

  function clear() {
    for (const entry of active.values()) release(entry);
    active.clear();
  }

  function pause() {
    for (const entry of active.values()) {
      if (!entry.video) continue;
      setPlaying(entry, false);
      sync(entry);
    }
  }

  function render(layers, time, playing = false) {
    const mount = $('asset-preview');
    if (!mount || !Number.isFinite(time) || time < 0) {
      clear();
      return;
    }
    const fps = Number(canvas.fps) || 30;
    const frame = Math.floor(time * fps + 1e-8);
    const next = new Set();
    const order = [];
    for (const layer of layers) {
      const first = Math.ceil(Number(layer.start ?? 0) * fps - 1e-8);
      const end = layer.end == null ? Infinity : Math.ceil(Number(layer.end) * fps - 1e-8);
      const video = !layer.image && Boolean(layer.video);
      if (layer.id == null || (!layer.image && !video) || !Number.isFinite(first) ||
          Number.isNaN(end) || frame < first || frame >= end) continue;

      next.add(layer);
      let entry = active.get(layer);
      if (entry && (entry.id !== layer.id || entry.video !== video)) {
        release(entry);
        entry = null;
      }
      if (!entry) {
        entry = create(layer, video);
        active.set(layer, entry);
      }
      geometry(entry, layer);
      order.push(entry);
      if (entry.video) {
        const source = Number(layer.source_start ?? 0);
        const offset = Number.isFinite(source) ? Math.max(0, source) : 0;
        if (entry.fps !== fps || entry.first !== first || entry.offset !== offset) entry.realign = true;
        entry.fps = fps;
        entry.first = first;
        entry.offset = offset;
        // The first pass starts at source_start; subsequent loops start at 0.
        entry.seconds = offset + (frame - first) / fps;
        setPlaying(entry, playing);
      }
    }
    for (const [layer, entry] of active) {
      if (!next.has(layer)) {
        release(entry);
        active.delete(layer);
      }
    }
    for (const [index, entry] of order.entries()) {
      if (mount.children[index] !== entry.node) mount.insertBefore(entry.node, mount.children[index] || null);
      sync(entry);
    }
  }

  globalThis.CutgrainLiveLayers = Object.freeze({render, clear, pause});
})();
