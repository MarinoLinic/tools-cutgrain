'use strict';
(() => {
  const view = $('editor');
  const program = view.querySelector('.preview-panel');
  const library = view.querySelector('.library');
  const inspector = view.querySelector('.inspector');
  const timeline = view.querySelector('.timeline');
  timeline.after(inspector);
  const tabs = document.querySelector('.tabs');
  const top = document.querySelector('.topbar');
  const port = window.CutgrainEditorState;
  const native = window.VideoToolsDesktop;

  view.classList.add('cg-workspace');
  document.body.classList.add('cg-desktop');
  const heading = document.querySelector('.heading');
  top.querySelector('.brand').after(heading);
  const title = heading.querySelector('h1');
  title.classList.add('cg-project-name');
  heading.querySelector('.project-actions').append($('help'));

  function node(tag, name, text) {
    const element = document.createElement(tag);
    if (name) element.className = name;
    if (text) element.textContent = text;
    return element;
  }

  function button(id, label, titleText = '') {
    const item = node('button', '', label);
    item.type = 'button';
    item.id = id;
    if (titleText) item.title = titleText;
    return item;
  }

  const mediaHeading = library.querySelector('.panel-heading');
  mediaHeading.querySelector('h2').textContent = 'Project media';
  const recentClips = node('details', 'cg-clip-list');
  const recentLabel = node('summary', '', 'Clips in this edit');
  const oldImports = library.querySelector('.add-actions');
  oldImports.classList.add('cg-quick-add');
  const oldHint = library.querySelector('.hint');
  oldHint.hidden = true;
  mediaHeading.querySelector('.count').hidden = true;
  recentClips.append(recentLabel, $('media-list'), $('empty-library'));
  oldImports.before(recentClips);
  const extraImport = node('details', 'cg-import-more');
  extraImport.append(node('summary', '', 'More import options'), oldImports, $('load-example'));
  library.append(extraImport);
  $('add-media').textContent = 'Add files straight to timeline';
  $('paste-paths').textContent = 'Add paths straight to timeline';

  const source = node('section', 'cg-source panel');
  source.id = 'cg-source';
  source.tabIndex = -1;
  source.setAttribute('aria-label', 'Source monitor');
  const monitors = node('div', 'cg-monitors');
  monitors.dataset.view = 'program';
  const monitorTabs = node('div', 'cg-monitor-tabs');
  monitorTabs.setAttribute('role', 'group');
  monitorTabs.setAttribute('aria-label', 'Monitor');
  const sourceTab = button('cg-view-source', 'Source');
  const programTab = button('cg-view-program', 'Program');
  monitorTabs.append(sourceTab, programTab);
  program.before(monitors);
  monitors.append(monitorTabs, source, program);
  program.querySelector('h2').textContent = 'Program';
  program.id = 'cg-program';
  program.tabIndex = -1;
  program.setAttribute('aria-label', 'Program monitor');
  for (const monitor of [source, program]) {
    monitor.addEventListener('pointerdown', event => {
      if (event.button !== 0 || event.target.closest('button, input, select, textarea, a, summary')) return;
      monitor.focus({preventScroll: true});
    });
  }
  sourceTab.setAttribute('aria-controls', source.id);
  programTab.setAttribute('aria-controls', program.id);
  const sourcePaneQuery = matchMedia('(max-width: 1030px)');
  function selectMonitor(mode) {
    monitors.dataset.view = mode;
    sourceTab.setAttribute('aria-pressed', String(mode === 'source'));
    programTab.setAttribute('aria-pressed', String(mode === 'program'));
    const single = sourcePaneQuery.matches || view.classList.contains('cg-inspector-wide');
    if (mode === 'program' && single) window.CutgrainSourceMonitor?.pause();
    if (mode === 'source' && single) pauseProgram();
    requestAnimationFrame(() => { if (program.clientWidth && config) renderPreview(); });
  }
  sourceTab.onclick = () => selectMonitor('source');
  programTab.onclick = () => selectMonitor('program');
  selectMonitor('program');

  const empty = $('empty-preview');
  empty.replaceChildren(node('h3', '', 'The timeline is empty'));
  const emptyHint = node('p', '', 'Choose what you want to use in Source, then add it to the timeline.');
  const emptyImport = button('cg-empty-import', 'Import media');
  emptyImport.className = 'primary';
  const emptyAdd = button('cg-empty-add', 'Add source to timeline');
  emptyAdd.className = 'primary';
  emptyAdd.hidden = true;
  empty.append(emptyHint, emptyImport, emptyAdd);
  emptyImport.onclick = () => window.CutgrainSourceMonitor?.pick();
  emptyAdd.onclick = () => window.CutgrainSourceMonitor?.append();

  const inspectorHeader = node('header', 'cg-inspector-title');
  const expandInspector = button('cg-expand-inspector', 'Widen', 'Change the width of this Inspector panel');
  inspectorHeader.append(node('h2', '', 'Inspector'), expandInspector);
  const expandedPanes = new Set(['review']);
  function updateInspectorWidth() {
    const wide = expandedPanes.has(panelName);
    view.classList.toggle('cg-inspector-wide', wide);
    expandInspector.textContent = wide ? 'Narrow' : 'Widen';
    expandInspector.setAttribute('aria-pressed', String(wide));
  }
  expandInspector.onclick = () => {
    if (expandedPanes.has(panelName)) expandedPanes.delete(panelName);
    else expandedPanes.add(panelName);
    updateInspectorWidth();
  };
  const panelTabs = node('div', 'cg-panel-tabs');
  panelTabs.setAttribute('role', 'tablist');
  panelTabs.setAttribute('aria-label', 'Inspector panels');
  const panelScroll = node('div', 'cg-panel-scroll');
  const clipEffectControls = $('clip-effects');
  const clipEffectSection = node('details', 'panel cg-effect-controls');
  clipEffectSection.id = 'cg-selected-effects';
  clipEffectSection.open = true;
  const clipEffectSummary = node('summary', '', 'Selected clip');
  const clipEffectShortcut = button('cg-open-clip-effects', 'Edit clip effects');
  clipEffectShortcut.onclick = () => {
    selectPanel('effects');
    clipEffectSection.open = true;
    clipEffectSummary.focus();
  };
  clipEffectControls.closest('details').replaceWith(clipEffectShortcut);
  clipEffectSection.append(clipEffectSummary, clipEffectControls);
  const movieEffectControls = view.querySelector('.effects-panel');
  const movieEffectSection = node('details', 'panel cg-effect-controls');
  movieEffectSection.id = 'cg-movie-effects';
  movieEffectSection.append(node('summary', '', 'Whole movie'), $('global-effects'));
  movieEffectControls.remove();
  const noClipEffects = node('p', 'hint cg-effects-empty', 'Select a timeline clip to edit its effects.');
  const effectRecipes = $('effect-recipes');
  effectRecipes.querySelector('summary').textContent = 'Advanced recipes';
  const oldClip = [...inspector.children];
  inspector.append(inspectorHeader, panelTabs, panelScroll);

  const definitions = [
    ['clip', 'Clip', oldClip],
    ['effects', 'Effects', [clipEffectSection, noClipEffects, movieEffectSection, effectRecipes]],
    ['layers', 'Layers', ['.overlays-panel', '.titles', '.annotations-panel'].map(selector => view.querySelector(selector))],
    ['audio', 'Audio', ['.audio-panel', '.sound'].map(selector => view.querySelector(selector))],
    ['review', 'Review', [$('timeline-review'), $('rhythm-review')]],
    ['export', 'Export', [view.querySelector('.export')]]
  ];
  const panels = new Map();
  for (const [name, label, content] of definitions) {
    const pane = node('section', 'cg-pane');
    pane.id = 'cg-panel-' + name;
    pane.setAttribute('role', 'tabpanel');
    const control = button('cg-tab-' + name, label);
    control.setAttribute('role', 'tab');
    control.setAttribute('aria-controls', pane.id);
    pane.setAttribute('aria-labelledby', control.id);
    pane.append(...content.filter(Boolean));
    panelScroll.append(pane);
    panelTabs.append(control);
    panels.set(name, {control, pane});
  }
  let panelName = 'clip';
  function selectPanel(name, {open = true} = {}) {
    if (!panels.has(name)) return;
    if (open) {
      showBin(false);
      native.setInspector(true);
    }
    for (const [id, {control, pane}] of panels) {
      const active = name === id;
      control.setAttribute('aria-selected', String(active));
      control.tabIndex = active ? 0 : -1;
      pane.hidden = !active;
    }
    if (panelName !== name) panelScroll.scrollTop = 0;
    panelName = name;
    updateInspectorWidth();
  }
  for (const [name, {control}] of panels) control.onclick = () => selectPanel(name);
  panelTabs.addEventListener('keydown', event => {
    const controls = [...panels.values()].map(({control}) => control);
    const index = controls.indexOf(document.activeElement);
    const key = event.key;
    if (index < 0 || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(key)) return;
    event.preventDefault();
    const next = key === 'Home' ? 0 : key === 'End' ? controls.length - 1
      : (index + (key === 'ArrowLeft' ? -1 : 1) + controls.length) % controls.length;
    controls[next].click();
    controls[next].focus();
  });
  selectPanel('clip', {open: false});

  $('timeline-review').open = true;

  const transitionControls = node('section', 'cg-transition-controls');
  transitionControls.setAttribute('aria-labelledby', 'cg-transition-title');
  const transitionTitle = node('h3', '', 'Transition');
  transitionTitle.id = 'cg-transition-title';
  const transitionFields = node('div', 'cg-transition-fields');
  const transitionSelect = $('clip-transition').closest('label');
  const transitionDuration = $('clip-overlap').closest('label');
  transitionSelect.firstChild.textContent = 'To next clip';
  transitionDuration.firstChild.textContent = 'Duration ';
  transitionFields.append(transitionSelect, transitionDuration);
  transitionControls.append(transitionTitle, transitionFields, $('push-controls'),
    $('transition-frames'), $('transition-message'), $('last-clip-note'));
  const clipSettings = $('clip-settings');
  const durationField = $('clip-duration').closest('label');
  const sourceFields = $('clip-start').closest('.two-fields');
  const held = $('clip-freeze').closest('label');
  const heldTime = $('clip-freeze-at').closest('label');
  const basic = node('section', 'cg-clip-timing');
  const basicTitle = node('h3', '', 'Timing');
  basic.append(basicTitle, durationField, sourceFields);
  clipSettings.prepend(basic, transitionControls);
  const camera = $('clip-crop').closest('details');
  camera.querySelector('summary').textContent = 'Framing & motion';
  camera.prepend(camera.querySelector('summary'), $('clip-fit').closest('label'), $('clip-motion').closest('label'));
  const freeze = node('details', 'cg-freeze-controls');
  freeze.append(node('summary', '', 'Freeze frame'), held, heldTime);
  camera.after(freeze);
  durationField.firstChild.textContent = 'Duration ';
  const nameLabel = panels.get('clip').pane.querySelector('.panel-heading h2');
  const previousInspector = renderInspector;
  renderInspector = () => {
    previousInspector();
    const clip = clips[selected];
    nameLabel.textContent = clip?.name || 'Clip settings';
    nameLabel.title = clip?.name || '';
    clipEffectSection.hidden = !clip;
    noClipEffects.hidden = !!clip;
    clipEffectSummary.textContent = clip ? 'Selected clip · ' + clip.name : 'Selected clip';
    if (clip?.freeze_at != null) freeze.open = true;
  };
  const drawHint = $('drawing-hint');
  const drawToolbar = node('div', 'cg-draw-toolbar');
  const cancelOutline = button('cg-cancel-outline', 'Cancel outline');
  cancelOutline.onclick = () => { if (drawingOutline) $('draw-outline').click(); };
  drawToolbar.hidden = true;
  drawToolbar.append(drawHint, cancelOutline);
  $('stage').after(drawToolbar);
  new MutationObserver(() => { drawToolbar.hidden = drawHint.hidden; })
    .observe(drawHint, {attributes: true, attributeFilter: ['hidden']});

  const actions = document.querySelector('.project-actions');
  const openExport = button('cg-open-export', 'Export');
  openExport.className = 'primary';
  openExport.onclick = () => {
    selectPanel('export');
    $('export-name').focus({preventScroll: true});
  };
  actions.prepend($('new-project'), $('open-project'), $('save-project'));
  actions.append(openExport);
  $('new-project').textContent = 'New';
  $('open-project').textContent = 'Open';
  $('save-project').textContent = 'Save project';
  $('save-project').title = 'Save project (Ctrl+S)';

  const legacyDock = document.querySelector('.desktop-jumps');
  const toggleInspector = legacyDock.querySelector('.desktop-inspector-toggle');
  toggleInspector.id = 'cg-toggle-inspector';
  const toolbar = node('div', 'cg-workspace-actions');
  const toggleBin = button('cg-toggle-bin', 'Project');
  toggleBin.setAttribute('aria-controls', 'cg-library');
  toggleBin.setAttribute('aria-expanded', 'false');
  library.id = 'cg-library';
  toggleBin.onclick = () => showBin(!view.classList.contains('cg-bin-open'));
  function showBin(open) {
    if (open && compact.matches) native.setInspector(false);
    view.classList.toggle('cg-bin-open', open);
    toggleBin.setAttribute('aria-expanded', String(open));
  }
  toggleInspector.addEventListener('click', () => showBin(false));
  const compact = matchMedia('(max-width: 795px)');
  const syncCompact = () => {
    native.setInspector(!compact.matches);
    showBin(false);
  };
  compact.addEventListener('change', syncCompact);
  syncCompact();

  const shortcuts = button('cg-shortcuts', 'Shortcuts');
  toolbar.append(toggleBin, toggleInspector, shortcuts);
  tabs.append(toolbar);
  legacyDock.classList.add('cg-legacy-dock');

  const keys = node('dialog', 'cg-keys');
  keys.id = 'cg-key-guide';
  keys.setAttribute('aria-labelledby', 'cg-keys-title');
  const keyTitle = node('h2', '', 'Editor shortcuts');
  keyTitle.id = 'cg-keys-title';
  const keyList = node('dl');
  for (const [action, input] of [
    ['Open / start a project', 'Ctrl+O / Ctrl+N'],
    ['Play / pause focused monitor', 'Space'], ['Step one frame in focused monitor', 'Left / Right'],
    ['First / last frame of focused monitor', 'Home / End'], ['Mark source in / out', 'I / O'],
    ['Add marked source to timeline', 'Enter in Source'], ['Split clip at playhead', 'S / Ctrl+K'],
    ['Remove selected clip or layer', 'Delete'], ['Nudge focused layer one frame', 'Alt+Left / Alt+Right'],
    ['Bypass snapping during a drag', 'Hold Alt'],
    ['Undo / redo timeline edit', 'Ctrl+Z / Ctrl+Shift+Z'],
    ['Save project', 'Ctrl+S']
  ]) {
    keyList.append(node('dt', '', action), node('dd', '', input));
  }
  const closeHelp = button('cg-close-keys', 'Done');
  closeHelp.onclick = () => keys.close();
  const cliHelp = button('cg-cli-guide', 'CLI guide');
  cliHelp.onclick = () => { keys.close(); $('help').click(); };
  keys.append(keyTitle, keyList, cliHelp, closeHelp);
  document.body.append(keys);
  shortcuts.onclick = () => keys.showModal();

  const footer = program.querySelector('.preview-footer');
  const previewButton = $('preview-button');
  previewButton.textContent = 'Render preview';
  const programControls = node('div', 'cg-program-controls');
  const programBack = button('cg-program-back', '\u22121', 'Step one frame back');
  const programPlay = button('cg-program-play', 'Play', 'Play the timeline (Space)');
  const programForward = button('cg-program-forward', '+1', 'Step one frame forward');
  const programClock = node('output', 'mono cg-program-clock', '00:00.00');
  programClock.id = 'cg-program-clock';
  programControls.append(programBack, programPlay, programForward, programClock);
  footer.prepend(programControls);
  $('preview-label').hidden = true;
  const modeLabel = node('span', 'cg-monitor-mode', 'Edit preview');
  modeLabel.id = 'cg-program-mode';
  const monitorOptions = node('div', 'cg-monitor-options');
  const programMute = button('cg-program-mute', 'Mute', 'Mute or unmute Program playback');
  const programSound = button('cg-program-sound', 'Volume', 'Adjust Program playback volume');
  const soundMenu = node('div', 'cg-monitor-sound-menu');
  soundMenu.id = 'cg-monitor-sound-menu';
  soundMenu.setAttribute('popover', 'auto');
  programSound.setAttribute('popovertarget', soundMenu.id);
  const volumeLabel = node('label', '', 'Playback volume');
  volumeLabel.htmlFor = 'cg-program-volume';
  const volumeField = node('input');
  volumeField.id = 'cg-program-volume';
  volumeField.type = 'range';
  volumeField.min = '0';
  volumeField.max = '100';
  volumeField.value = '100';
  soundMenu.append(volumeLabel, volumeField);
  programSound.addEventListener('click', () => {
    const rect = programSound.getBoundingClientRect();
    soundMenu.style.setProperty('--sound-x', Math.min(rect.left, innerWidth - 180) + 'px');
    soundMenu.style.setProperty('--sound-y', rect.bottom + 5 + 'px');
  });
  const programFullscreen = button('cg-program-fullscreen', 'Full screen');
  programMute.addEventListener('click', () => { $('player').muted = !$('player').muted; });
  programFullscreen.addEventListener('click', async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await program.requestFullscreen();
    } catch (error) {
      notice(error.message, true);
    }
  });
  document.addEventListener('fullscreenchange', () => {
    programFullscreen.textContent = document.fullscreenElement ? 'Exit full screen' : 'Full screen';
  });
  monitorOptions.append(programMute, programSound, programFullscreen, soundMenu);
  program.querySelector('.panel-heading').append(modeLabel, monitorOptions);

  const timelineHead = timeline.querySelector('.panel-heading');
  const timelineTools = node('div', 'cg-timeline-tools');
  timelineTools.setAttribute('role', 'group');
  timelineTools.setAttribute('aria-label', 'Timeline editing tools');
  const split = button('cg-split', 'Split', 'Split selected clip at the playhead (S or Ctrl+K)');
  const trim = button('cg-trim', 'Trim', 'Trim selected clip to the playhead');
  const trimMenu = node('div', 'cg-trim-menu');
  trimMenu.id = 'cg-trim-menu';
  trimMenu.setAttribute('popover', 'auto');
  trim.setAttribute('popovertarget', trimMenu.id);
  trim.setAttribute('aria-haspopup', 'true');
  const trimIn = button('cg-trim-in', 'Trim start to playhead');
  const trimOut = button('cg-trim-out', 'Trim end to playhead');
  trimMenu.append(trimIn, trimOut);
  timelineTools.append(trimMenu);
  const remove = button('cg-delete', 'Remove', 'Remove selected clip (Delete)');
  const earlier = button('cg-move-earlier', '\u2190', 'Move selected clip earlier');
  const later = button('cg-move-later', '\u2192', 'Move selected clip later');
  earlier.setAttribute('aria-label', earlier.title);
  later.setAttribute('aria-label', later.title);
  const undo = button('cg-undo', 'Undo', 'Undo the last timeline edit (Ctrl+Z)');
  const redo = button('cg-redo', 'Redo', 'Redo the last timeline edit (Ctrl+Shift+Z)');
  const addLayerButton = button('cg-add-layer', '+ Layer', 'Add a video, photo, or audio layer at the playhead');
  const addLayerMenu = node('div', 'cg-trim-menu');
  addLayerMenu.id = 'cg-add-layer-menu';
  addLayerMenu.setAttribute('popover', 'auto');
  addLayerMenu.setAttribute('aria-label', 'Add a timeline layer');
  addLayerButton.setAttribute('popovertarget', addLayerMenu.id);
  addLayerButton.setAttribute('aria-haspopup', 'true');
  for (const [collection, name, picker] of [
    ['overlays', 'Video or photo layer', 'media'], ['audio_tracks', 'Audio layer', 'sound']
  ]) {
    const option = button('cg-add-' + collection, name);
    option.onclick = async () => {
      addLayerMenu.hidePopover();
      const expected = revision, frame = timelineFrame();
      try {
        const {paths} = await api('pick', {kind: picker});
        if (!paths.length) return;
        const {items} = await api('import', {paths});
        if (expected !== revision) throw new Error('The project changed. Choose the files again.');
        await addLayers(collection, frame, items);
      } catch (error) {
        status(error.message, true);
      }
    };
    addLayerMenu.append(option);
  }
  addLayerButton.addEventListener('click', () => placeTimelineMenu(addLayerMenu, addLayerButton.getBoundingClientRect()));
  timelineTools.append(split, trim, remove, earlier, later, undo, redo, addLayerButton, addLayerMenu);
  timelineHead.querySelector('h2').after(timelineTools);
  const divider = node('div', 'cg-workspace-divider');
  divider.id = 'cg-timeline-divider';
  divider.tabIndex = 0;
  divider.setAttribute('role', 'separator');
  divider.setAttribute('aria-label', 'Timeline height');
  divider.setAttribute('aria-orientation', 'horizontal');
  divider.title = 'Drag to change timeline height. Double-click to reset.';
  timeline.before(divider);
  let resizing = null;
  let resizeRequest = null;
  const minTimelineHeight = 160;
  function maxTimelineHeight() { return Math.max(minTimelineHeight, view.clientHeight - 185); }
  function dividerValue() {
    divider.setAttribute('aria-valuemin', String(minTimelineHeight));
    divider.setAttribute('aria-valuemax', String(maxTimelineHeight()));
    divider.setAttribute('aria-valuenow', String(timeline.offsetHeight));
    divider.setAttribute('aria-valuetext', timeline.offsetHeight + ' pixels');
  }
  function resizeTimeline(height) {
    const next = Math.max(minTimelineHeight, Math.min(maxTimelineHeight(), Math.round(height)));
    view.style.setProperty('--cg-timeline-height', next + 'px');
    dividerValue();
  }
  divider.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0) return;
    resizing = {y: event.clientY, height: timeline.offsetHeight};
    divider.setPointerCapture(event.pointerId);
    divider.classList.add('cg-resizing');
  });
  divider.addEventListener('pointermove', event => {
    if (!resizing || !divider.hasPointerCapture(event.pointerId)) return;
    const target = resizing.height + resizing.y - event.clientY;
    if (resizeRequest !== null) cancelAnimationFrame(resizeRequest);
    resizeRequest = requestAnimationFrame(() => { resizeRequest = null; resizeTimeline(target); });
  });
  divider.addEventListener('lostpointercapture', () => {
    resizing = null;
    divider.classList.remove('cg-resizing');
  });
  divider.addEventListener('dblclick', () => {
    if (resizeRequest !== null) cancelAnimationFrame(resizeRequest);
    resizeRequest = null;
    view.style.removeProperty('--cg-timeline-height');
    dividerValue();
  });
  divider.addEventListener('keydown', event => {
    if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    const height = timeline.offsetHeight + (event.key === 'ArrowUp' ? 16 : -16);
    resizeTimeline(event.key === 'Home' ? minTimelineHeight : event.key === 'End' ? maxTimelineHeight() : height);
  });
  new ResizeObserver(dividerValue).observe(view);

  const clipMenu = node('div', 'cg-trim-menu cg-clip-menu');
  clipMenu.id = 'cg-clip-menu';
  clipMenu.setAttribute('popover', 'auto');
  clipMenu.setAttribute('aria-label', 'Clip actions');
  timelineTools.append(clipMenu);

  const timelineStatus = node('p', 'cg-timeline-status');
  timelineStatus.id = 'cg-timeline-status';
  timelineStatus.setAttribute('role', 'status');
  timelineStatus.hidden = true;
  timelineHead.after(timelineStatus);

  const globalNotice = $('notice');
  const info = node('output', 'cg-inline-status');
  info.setAttribute('aria-live', 'polite');
  info.hidden = true;
  toolbar.before(info);
  const oldNotice = notice;
  let infoDismiss = null;
  notice = (message, error = false) => {
    oldNotice(error ? message : '', error);
    clearTimeout(infoDismiss);
    info.hidden = error || !message;
    info.value = error ? '' : message;
    if (message && !error) {
      infoDismiss = setTimeout(() => { info.hidden = true; }, 4000);
    }
  };
  const jobs = $('job-panel');
  const activity = node('aside', 'cg-activity');
  activity.id = 'cg-activity';
  activity.setAttribute('aria-label', 'Job progress and results');
  const activityToggle = button('cg-activity-toggle', 'Activity');
  activityToggle.setAttribute('aria-controls', activity.id);
  const activityClose = button('cg-hide-activity', 'Hide activity');
  toolbar.insertBefore(activityToggle, shortcuts);
  activity.append(jobs, globalNotice, activityClose);
  document.body.append(activity);
  let activityOpen = false;
  function positionActivity() {
    if (activity.hidden) return;
    const belowTabs = Math.max(toolbar.getBoundingClientRect().bottom, panelTabs.getBoundingClientRect().bottom);
    activity.style.setProperty('--activity-top', Math.ceil(belowTabs + 6) + 'px');
  }
  function refreshActivity() {
    const available = !jobs.hidden || !globalNotice.hidden;
    activity.hidden = !available || !activityOpen;
    activityToggle.hidden = !available;
    activityToggle.setAttribute('aria-expanded', String(!activity.hidden));
    positionActivity();
  }
  function showActivity() {
    activityOpen = true;
    refreshActivity();
  }
  function hideActivity() {
    activityOpen = false;
    refreshActivity();
  }
  activityToggle.onclick = () => {
    activityOpen = !activityOpen;
    refreshActivity();
  };
  activityClose.onclick = () => {
    hideActivity();
    activityToggle.focus();
  };
  document.addEventListener('pointerdown', event => {
    if (!activity.hidden && !activity.contains(event.target) && !activityToggle.contains(event.target)) hideActivity();
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || activity.hidden || !activity.contains(document.activeElement)) return;
    event.preventDefault();
    hideActivity();
    activityToggle.focus();
  });
  const activityPosition = new ResizeObserver(positionActivity);
  activityPosition.observe(toolbar);
  activityPosition.observe(panelTabs);
  const activityUpdates = new MutationObserver(changes => {
    if (changes.some(change => !change.target.hidden)) activityOpen = true;
    refreshActivity();
  });
  for (const surface of [jobs, globalNotice]) {
    activityUpdates.observe(surface, {attributes: true, attributeFilter: ['hidden']});
  }
  refreshActivity();

  let undoStack = [];
  let redoStack = [];
  let updating = false;
  let checking = false;
  let layerSelection = null;
  let frameLoop = null;
  let clockStart = 0;
  let frameStart = 0;
  let lastLiveFrame = -1;
  let playableAttempt = false;
  let programVolume = 1;
  const player = $('player');
  volumeField.oninput = () => {
    programVolume = Number(volumeField.value) / 100;
    applyProgramVolume();
  };

  function applyProgramVolume() {
    const rendered = renderedRevision === revision && player.dataset.rendered;
    const gain = rendered ? 1 : Math.min(1, clips[selected]?.volume ?? 1);
    const volume = gain * programVolume;
    if (player.volume !== volume) player.volume = volume;
  }
  const limit = 30;

  function status(message = '', error = false) {
    timelineStatus.textContent = message;
    timelineStatus.hidden = !message;
    timelineStatus.classList.toggle('error', error);
  }

  function timelineFrame() { return port.timelineFrame(); }
  function frameCount() { return Math.max(0, clipFrames(total())); }
  function layerItems(collection) {
    return {overlays, audio_tracks: audioTracks, texts, annotations, music: [music]}[collection];
  }
  function selectedLayer() {
    const {collection, index, item} = layerSelection || {};
    return item && layerItems(collection)?.[index] === item ? layerSelection : null;
  }
  function selectLayer(collection, index) {
    const item = layerItems(collection)?.[index];
    layerSelection = item ? {collection, index, item} : null;
    updateTimelineControls();
    window.CutgrainLayerTimeline?.paintSelection();
  }
  const isMediaLayer = collection => collection === 'overlays' || collection === 'audio_tracks';
  $('timeline-track').addEventListener('click', event => {
    if (event.target.closest('.timeline-clip')) selectLayer(null);
  });
  $('media-list').addEventListener('click', event => {
    if (event.target.closest('[data-select]')) selectLayer(null);
  });

  function updateTimelineControls() {
    const clip = clips[selected];
    const layer = selectedLayer();
    const valid = !!clip && !checking && !layer;
    const frame = timelineFrame();
    const offset = valid ? frame - clipFrames(clipTime(selected)) : 0;
    split.disabled = trim.disabled = !valid || offset <= 0 || offset >= clipFrames(clip.duration);
    trimIn.disabled = trimOut.disabled = trim.disabled;
    remove.disabled = !(valid || (!checking && isMediaLayer(layer?.collection)));
    remove.title = layer ? 'Remove selected layer (Delete)' : 'Remove selected clip (Delete)';
    addLayerButton.disabled = checking || !clips.length;
    addLayerButton.title = clips.length ? 'Add a video, photo, or audio layer at the playhead'
      : 'Add a clip to Picture before adding a layer';
    earlier.disabled = !valid || selected <= 0;
    later.disabled = !valid || selected >= clips.length - 1;
    undo.disabled = checking || !undoStack.length;
    redo.disabled = checking || !redoStack.length;
    programPlay.disabled = programBack.disabled = programForward.disabled = !clips.length;
    programMute.disabled = programSound.disabled = programFullscreen.disabled = !clips.length;
    programMute.textContent = player.muted ? 'Unmute' : 'Mute';
    programMute.setAttribute('aria-pressed', String(player.muted));
    $('save-project').disabled = !clips.length;
    openExport.disabled = !clips.length;
    programClock.value = time(frame / canvas.fps);
    programClock.title = 'Frame ' + frame;
    const composed = renderedRevision === revision && !!player.dataset.rendered;
    const playing = frameLoop !== null || (composed && !player.paused);
    programPlay.textContent = playing ? 'Pause' : 'Play';
    programPlay.setAttribute('aria-pressed', String(playing));
    $('preview-label').hidden = !composed;
    modeLabel.hidden = composed;
    modeLabel.title = composed ? 'Composited picture and mixed sound'
      : 'Fast picture, layers, and clip audio. Render preview for transitions, advanced effects, and the full mix.';
    program.classList.toggle('cg-exact', composed);
  }

  function pauseProgram() {
    if (frameLoop !== null) cancelAnimationFrame(frameLoop);
    frameLoop = null;
    player.pause();
    window.CutgrainLiveLayers?.pause();
    updateTimelineControls();
  }

  function seek(frame) {
    pauseProgram();
    port.seek(frame);
    updateTimelineControls();
  }

  function liveStep(now) {
    const last = frameCount() - 1;
    const frame = Math.min(last, frameStart + Math.floor((now - clockStart) * canvas.fps / 1000));
    if (frame !== lastLiveFrame) {
      const clip = clips[selected];
      const next = clips[selected + 1] ? clipFrames(clipTime(selected + 1)) : last + 1;
      if (!clip || frame < clipFrames(clipTime(selected)) || frame >= next) {
        port.seek(frame);
        playableAttempt = false;
      } else {
        port.displayFrame(frame);
      }
      lastLiveFrame = frame;
      renderPreviewLayers(frame / canvas.fps);
    }
    const clip = clips[selected];
    if (!playableAttempt && clip && !clip.image && clip.freeze_at == null &&
        player.readyState >= 2 && !player.seeking) {
      playableAttempt = true;
      player.play().catch(() => {});
    }
    if (frame >= last) {
      pauseProgram();
      return;
    }
    frameLoop = requestAnimationFrame(liveStep);
  }

  async function togglePlay() {
    if (!clips.length) return;
    if (frameLoop !== null || !player.paused) { pauseProgram(); return; }
    window.CutgrainSourceMonitor?.pause();
    if (renderedRevision === revision && player.dataset.rendered) {
      if (player.ended) player.currentTime = 0;
      try { await player.play(); } catch (error) { notice(error.message, true); }
      return;
    }
    frameStart = timelineFrame() >= frameCount() - 1 ? 0 : timelineFrame();
    port.seek(frameStart);
    playableAttempt = false;
    lastLiveFrame = -1;
    clockStart = performance.now();
    frameLoop = requestAnimationFrame(liveStep);
    updateTimelineControls();
  }

  programPlay.onclick = togglePlay;
  programBack.onclick = () => seek(timelineFrame() - 1);
  programForward.onclick = () => seek(timelineFrame() + 1);
  for (const kind of ['play', 'pause', 'ended', 'loadedmetadata', 'volumechange']) {
    player.addEventListener(kind, updateTimelineControls);
  }
  document.addEventListener('cutgrain:frame', updateTimelineControls);

  const updatePreview = renderPreview;
  renderPreview = () => {
    updatePreview();
    // Program has a single transport. Existing range controls remain available during rendered review.
    if (!player.hidden) player.controls = false;
    applyProgramVolume();
    updateTimelineControls();
  };
  const updateSummary = renderSummary;
  renderSummary = () => {
    updateSummary();
    window.CutgrainSourceMonitor?.syncProject();
    updateTimelineControls();
  };
  player.addEventListener('play', () => {
    window.CutgrainSourceMonitor?.pause();
    $('rhythm-audio').pause();
  });
  $('rhythm-audio').addEventListener('play', () => {
    const reviewingProgram = renderedRevision === revision && player.dataset.rendered && rhythm.followVideo;
    if (!reviewingProgram) pauseProgram();
    window.CutgrainSourceMonitor?.pause();
  });
  const previousChanged = changed;
  changed = () => {
    if (!updating) {
      undoStack = [];
      redoStack = [];
      if (frameLoop !== null) pauseProgram();
    }
    previousChanged();
  };

  function checkpoint(label) {
    return {clips: [...clips], overlays: [...overlays], audioTracks: [...audioTracks],
      layer: selectedLayer(), selected, frame: timelineFrame(), label};
  }

  function useCheckpoint(state) {
    updating = true;
    pauseProgram();
    try {
      clips = state.clips;
      selected = state.selected;
      layerSelection = state.layer || null;
      if (state.overlays && !sameLayers(overlays, state.overlays)) {
        overlays = state.overlays;
        renderOverlays();
      }
      if (state.audioTracks && !sameLayers(audioTracks, state.audioTracks)) {
        audioTracks = state.audioTracks;
        renderSounds();
      }
      changed();
      renderMedia();
      renderInspector();
      seek(state.frame);
      renderPreview();
    } finally {
      updating = false;
      updateTimelineControls();
    }
  }

  function sameLayers(current, incoming) {
    return current.length === incoming.length && current.every((item, index) => item === incoming[index]);
  }

  function pushEdit(previous, next, message) {
    undoStack.push(previous);
    if (undoStack.length > limit) undoStack.shift();
    redoStack = [];
    useCheckpoint(next);
    status(message);
  }

  function placeTimelineMenu(menu, bounds) {
    menu.style.setProperty('--trim-left', Math.max(6, Math.min(bounds.left, innerWidth - 205)) + 'px');
    menu.style.setProperty('--trim-bottom', Math.max(6, innerHeight - bounds.top + 4) + 'px');
  }

  async function commitLayer(collection, label, build) {
    if (!config || checking || !clips.length) return false;
    pauseProgram();
    status();
    checking = true;
    updateTimelineControls();
    const expected = revision;
    const before = checkpoint(label);
    try {
      const draft = project();
      const {recipe, origins, index, frame = before.frame} = build(draft, [...layerItems(collection)]);
      if (recipe === draft && index === undefined) return false;
      const {project: accepted} = await api('validate', {project: recipe});
      if (expected !== revision) throw new Error('The project changed. Try this layer edit again.');
      const old = layerItems(collection);
      const inputs = new Map(old.map((item, i) => [item, draft[collection][i]]));
      const replacement = origins.map((origin, i) => recipe[collection][i] === inputs.get(origin)
        ? origin : port.layerWithRecipe(collection, origin, accepted[collection][i]));
      const layer = index >= 0 ? {collection, index, item: replacement[index]} : null;
      const field = collection === 'overlays' ? 'overlays' : 'audioTracks';
      pushEdit(before, {...before, [field]: replacement, frame, layer}, label + '.');
      selectMonitor('program');
      return true;
    } catch (error) {
      status(error.message, true);
      return false;
    } finally {
      checking = false;
      updateTimelineControls();
    }
  }

  function editLayer(collection, index, action, delta) {
    if (!isMediaLayer(collection) || !layerItems(collection)[index]) return false;
    const labels = {move: 'Move layer', 'trim-in': 'Trim layer start', 'trim-out': 'Trim layer end',
      forward: 'Bring layer forward', back: 'Send layer back', remove: 'Remove layer'};
    return commitLayer(collection, labels[action], (draft, origins) => {
      const origin = origins[index];
      const {project: recipe, index: next} = window.CutgrainLayerEdits.edit(
        draft, {collection, index, action, delta},
        {sourceDuration: origin.sourceDuration ?? origin.duration, isImage: origin.image});
      if (recipe === draft) return {recipe};
      if (action === 'remove') origins.splice(index, 1);
      else if (index !== next) [origins[index], origins[next]] = [origins[next], origins[index]];
      return {recipe, origins, index: next};
    });
  }

  function addLayers(collection, frame, items, sourceRange) {
    return commitLayer(collection, items.length === 1 ? 'Add layer' : 'Add layers', (draft, origins) => {
      const visual = collection === 'overlays';
      if (items.some(item => visual ? !item.image && !item.video : !item.audio)) {
        throw new Error(visual ? 'Choose a video or photo.' : 'Choose a file with sound.');
      }
      if (origins.length + items.length > (visual ? 32 : 64)) {
        throw new Error(visual ? 'The timeline can hold 32 video or photo layers.' : 'The timeline can hold 64 audio layers.');
      }
      const start = frame / canvas.fps;
      const rows = items.map(item => {
        const available = visual && item.image ? (sourceRange?.duration ?? 3)
          : (item.sourceDuration ?? item.duration) - (sourceRange?.start ?? 0);
        const requested = sourceRange?.duration ?? (visual ? Math.min(3, available) : available);
        const length = Math.min(total() - start, requested, available);
        if (length < .01) throw new Error('Move the playhead earlier or choose a source with more media.');
        const media = {path: item.path, name: item.name, start, source_start: sourceRange?.start ?? 0};
        return visual ? {...media, end: start + length, width: .38, opacity: 1, x: .57, y: .06, fit: 'contain'}
          : {...media, duration: length, volume: 1, role: 'sfx'};
      });
      return {recipe: {...draft, [collection]: [...draft[collection], ...rows]},
        origins: [...origins, ...items], index: origins.length, frame};
    });
  }

  function undoEdit(direction) {
    if (checking) return;
    const from = direction > 0 ? redoStack : undoStack;
    const to = direction > 0 ? undoStack : redoStack;
    const state = from.pop();
    if (!state) return;
    to.push(checkpoint(state.label));
    useCheckpoint(state);
    status((direction > 0 ? 'Redone' : 'Undone') + ' · ' + state.label);
  }
  undo.onclick = () => undoEdit(-1);
  redo.onclick = () => undoEdit(1);

  async function perform(kind, index, value, delta) {
    if (!config || checking) return false;
    pauseProgram();
    checking = true;
    updateTimelineControls();
    status();
    const expected = revision;
    const labels = {split: 'Split clip', trim: 'Trim clip', move: 'Reorder clip', remove: 'Remove clip',
      append: 'Add clip', insert: 'Insert clip'};
    const label = labels[kind];
    const before = checkpoint(label);
    try {
      const raw = project();
      const origins = [...clips];
      const tools = window.CutgrainTimelineEdits;
      let recipe, next = index, frame = before.frame, added = 0;
      if (kind === 'split') {
        recipe = tools.split(raw, index, value);
        origins.splice(index + 1, 0, origins[index]);
        next = index + 1;
      } else if (kind === 'trim') {
        const edge = value === 'in' ? 'left' : value === 'out' ? 'right' : value;
        recipe = tools.trim(raw, index, edge, delta, origins[index]?.sourceDuration);
      } else if (kind === 'move') {
        recipe = tools.move(raw, index, value);
        origins.splice(value, 0, origins.splice(index, 1)[0]);
        next = value;
      } else if (kind === 'remove') {
        if (!origins[index]) return false;
        recipe = raw;
        recipe.clips.splice(index, 1);
        origins.splice(index, 1);
        next = Math.min(index, origins.length - 1);
      } else if (kind === 'append' || kind === 'insert') {
        const entries = Array.isArray(value) ? value : [value];
        if (!entries.length) return false;
        if (origins.length + entries.length > 128) throw new Error('A project can have up to 128 clips.');
        next = kind === 'append' ? origins.length : index;
        if (!Number.isInteger(next) || next < 0 || next > origins.length) throw new Error('Choose a clip boundary.');
        recipe = raw;
        if (next === origins.length && recipe.clips.length) {
          const last = recipe.clips.at(-1);
          last.transition = {...last.transition, type: 'cut', duration: 0};
        }
        added = entries.length;
        origins.splice(next, 0, ...entries.map(entry => entry.clip));
        recipe.clips.splice(next, 0, ...entries.map(entry => entry.recipe));
      } else {
        return false;
      }
      const newDuration = recipe.clips.reduce((count, item, i) => count + clipFrames(item.duration) -
        (i < recipe.clips.length - 1 && item.transition?.type !== 'cut' ? clipFrames(item.transition?.duration || 0) : 0), 0) / canvas.fps;
      const liveTexts = texts.filter(item => item.text.trim());
      recipe.texts.forEach((text, i) => {
        if (liveTexts[i]?.end == null) text.end = newDuration;
      });
      recipe.overlays.forEach((overlay, i) => {
        if (overlays[i]?.end == null) overlay.end = newDuration;
      });
      const accepted = recipe.clips.length ? (await api('validate', {project: recipe})).project : recipe;
      if (expected !== revision) throw new Error('The project changed. Try this edit again.');
      const replacement = origins.map((origin, i) => {
        const nextClip = accepted.clips[i];
        const changedSpan = kind === 'split' ? i === index || i === index + 1
          : kind === 'trim' ? i === index
          : added && i >= next && i < next + added;
        const transitionType = origin.transition?.type;
        const hasDifferentTransition = transitionType !== nextClip.transition.type ||
          (i < origins.length - 1 && origin.transition?.duration !== nextClip.transition.duration);
        return changedSpan || hasDifferentTransition ? port.clipWithRecipe(origin, nextClip) : origin;
      });
      if (kind === 'move' || kind === 'remove' || added) {
        frame = accepted.clips.slice(0, Math.max(0, next)).reduce((count, item) =>
          count + clipFrames(item.duration) - clipFrames(item.transition?.duration || 0), 0);
      } else if (kind === 'trim' && (value === 'in' || value === 'left')) {
        frame = clipFrames(clipTime(index));
      }
      pushEdit(before, {clips: replacement, selected: next, frame}, label + '.');
      selectMonitor('program');
      return true;
    } catch (error) {
      status(error.message, true);
      return false;
    } finally {
      checking = false;
      updateTimelineControls();
    }
  }

  split.onclick = () => perform('split', selected, timelineFrame() - clipFrames(clipTime(selected)));
  trim.addEventListener('click', () => {
    const rect = trim.getBoundingClientRect();
    trimMenu.style.setProperty('--trim-left', Math.min(rect.left, innerWidth - 184) + 'px');
    trimMenu.style.setProperty('--trim-bottom', Math.max(6, innerHeight - rect.top + 4) + 'px');
  });
  trimIn.onclick = () => {
    trimMenu.hidePopover();
    perform('trim', selected, 'left', timelineFrame() - clipFrames(clipTime(selected)));
  };
  trimOut.onclick = () => {
    trimMenu.hidePopover();
    perform('trim', selected, 'right', timelineFrame() - clipFrames(clipTime(selected)) - clipFrames(clips[selected].duration));
  };
  remove.onclick = () => {
    const layer = selectedLayer();
    if (layer) editLayer(layer.collection, layer.index, 'remove');
    else perform('remove', selected);
  };
  earlier.onclick = () => perform('move', selected, selected - 1);
  later.onclick = () => perform('move', selected, selected + 1);

  $('timeline-track').addEventListener('contextmenu', event => {
    const target = event.target.closest('.timeline-clip');
    const index = Number(target?.dataset.select);
    const clip = clips[index];
    if (!clip || checking) return;
    event.preventDefault();
    selectLayer(null);
    const rect = target.getBoundingClientRect();
    const x = event.clientX || rect.left;
    const y = event.clientY || rect.bottom;
    const offset = timelineFrame() - clipFrames(clipTime(index));
    const totalFrames = clipFrames(clip.duration);
    const atInteriorFrame = offset > 0 && offset < totalFrames;
    const choices = [
      ['Clip settings', true, () => {
        selectClip(index);
        selectPanel('clip');
        $('clip-duration').focus({preventScroll: true});
      }],
      ['Open in Source', true, () => window.CutgrainSourceMonitor?.openSource(clip.path)],
      ['Split at playhead', atInteriorFrame, () => perform('split', index, offset)],
      ['Trim start to playhead', atInteriorFrame, () => perform('trim', index, 'left', offset)],
      ['Trim end to playhead', atInteriorFrame, () => perform('trim', index, 'right', offset - totalFrames)],
      ['Move earlier', index > 0, () => perform('move', index, index - 1)],
      ['Move later', index < clips.length - 1, () => perform('move', index, index + 1)],
      ['Remove clip', true, () => perform('remove', index)]
    ];
    clipMenu.replaceChildren(...choices.map(([label, enabled, action]) => {
      const control = node('button', '', label);
      control.type = 'button';
      control.disabled = !enabled;
      control.onclick = () => { clipMenu.hidePopover(); action(); };
      return control;
    }));
    clipMenu.style.setProperty('--trim-left', Math.min(x, innerWidth - 186) + 'px');
    clipMenu.style.setProperty('--trim-bottom', Math.max(6, innerHeight - y) + 'px');
    clipMenu.showPopover();
    clipMenu.querySelector('button').focus();
  });

  const originalRoll = commitRoll;
  commitRoll = async (index, delta) => {
    const before = checkpoint('Roll cut');
    const beforeRevision = revision;
    updating = true;
    pauseProgram();
    try {
      await originalRoll(index, delta);
      undoStack.push(before);
      if (undoStack.length > limit) undoStack.shift();
      redoStack = [];
    } catch (error) {
      if (revision !== beforeRevision) { undoStack = []; redoStack = []; }
      throw error;
    } finally {
      updating = false;
      updateTimelineControls();
    }
  };

  const originalLoad = loadProject;
  loadProject = async (path, options) => {
    const before = clips;
    const previousOverlays = overlays;
    pauseProgram();
    await originalLoad(path, options);
    if (before === clips) return;
    undoStack = [];
    redoStack = [];
    const sourceBin = window.CutgrainSourceMonitor;
    const savedPath = projectPath;
    if (options?.continueSession) {
      // Saving during a bin restore should not forget sources that are still loading.
      await sourceBin?.waitForRestoredMedia();
      if (projectPath !== savedPath) return;
      sourceBin?.reset(true, [
        ...before.map((media, index) => [media, clips[index]]),
        ...previousOverlays.map((media, index) => [media, overlays[index]])
      ]);
      await sourceBin?.remember(savedPath);
    } else {
      sourceBin?.reset(false);
      if (savedPath) sourceBin?.restore(savedPath);
    }
    status();
    updateTimelineControls();
    selectMonitor('program');
  };
  function onNewProject() {
    undoStack = [];
    redoStack = [];
    pauseProgram();
    selectLayer(null);
    window.VideoToolsRecipe?.clearDraft();
    window.CutgrainSourceMonitor?.reset(false);
    selectMonitor('program');
    selectPanel('clip', {open: false});
    status();
  }
  $('convert-tab').addEventListener('click', () => {
    pauseProgram();
    window.CutgrainSourceMonitor?.pause();
    showBin(false);
  });

  function inspectTransition(index) {
    if (!clips[index]) return;
    selectLayer(null);
    pauseProgram();
    selectClip(index);
    if (index + 1 < clips.length) port.seek(Math.max(0, clipFrames(clipTime(index + 1)) - 1));
    selectPanel('clip');
    $('clip-transition').scrollIntoView({block: 'nearest'});
    $('clip-transition').focus({preventScroll: true});
  }

  function focusLayer(kind, index, focusField = false) {
    const choices = {
      overlays: ['layers', 'overlay-list'],
      texts: ['layers', 'text-list'],
      annotations: ['layers', 'annotation-list'],
      audio_tracks: ['audio', 'sound-list'],
      music: ['audio', 'music-settings']
    };
    const [tab, list] = choices[kind] || [];
    if (!tab) return;
    selectLayer(kind, index);
    selectPanel(tab);
    const parent = $(list);
    const target = kind === 'music' ? parent : parent.children[index];
    if (!target) return;
    target.scrollIntoView({block: 'nearest', inline: 'nearest'});
    if (focusField) target.querySelector('input, select, textarea')?.focus({preventScroll: true});
  }

  function layerOptions(menu, entry, event) {
    const {collection, index, first, last} = entry;
    const frame = timelineFrame();
    const position = event.target.getBoundingClientRect();
    const picture = collection === 'overlays';
    const within = frame > first && frame < last;
    selectLayer(collection, index);
    const items = [
      ['Layer settings', true, () => focusLayer(collection, index, true)],
      ['Move start to playhead', frame !== first && frame + last - first <= frameCount(),
        () => editLayer(collection, index, 'move', frame - first)],
      ['Trim start to playhead', within, () => editLayer(collection, index, 'trim-in', frame - first)],
      ['Trim end to playhead', within, () => editLayer(collection, index, 'trim-out', frame - last)]
    ];
    if (picture) {
      const overlay = overlays[index];
      items.push(
        ['Bring forward', index < overlays.length - 1, () => editLayer(collection, index, 'forward')],
        ['Send back', index > 0, () => editLayer(collection, index, 'back')]);
      if (overlay.audio) items.push(['Add its audio', audioTracks.length < 64, () => {
        addLayers('audio_tracks', first, [overlay],
          {start: overlay.source_start || 0, duration: (overlay.end ?? total()) - overlay.start});
      }]);
    }
    items.push(['Remove layer', true, () => editLayer(collection, index, 'remove')]);
    menu.replaceChildren(...items.map(([name, enabled, action]) => {
      const option = node('button', '', name);
      option.type = 'button';
      option.disabled = !enabled;
      option.onclick = () => { menu.hidePopover(); action(); };
      return option;
    }));
    placeTimelineMenu(menu, {left: event.clientX || position.left, top: event.clientY || position.top});
    menu.showPopover();
    menu.querySelector('button').focus();
  }

  function reveal(target) {
    const pane = target.closest('.cg-pane');
    if (!pane) return;
    selectPanel(pane.id.slice('cg-panel-'.length));
    for (let section = target.closest('details'); section && pane.contains(section);
      section = section.parentElement.closest('details')) section.open = true;
  }

  function showProgram(closeCompactDrawer = false) {
    if (closeCompactDrawer && compact.matches) {
      showBin(false);
      native.setInspector(false);
    }
    selectMonitor('program');
  }

  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && drawingOutline) {
      event.preventDefault();
      $('draw-outline').click();
      return;
    }
    if (event.defaultPrevented || viewsHidden() || event.altKey || event.isComposing ||
        document.querySelector('dialog[open], #desktop-effects-index:popover-open, .cg-trim-menu:popover-open, #cg-monitor-sound-menu:popover-open')) return;
    const key = event.key.toLowerCase();
    const accelerated = event.ctrlKey || event.metaKey;
    if (accelerated && ['s', 'o', 'n'].includes(key)) {
      event.preventDefault();
      const action = $('save-project');
      if (key === 'o') $('open-project').click();
      else if (key === 'n') $('new-project').click();
      else if (!action.disabled) action.click();
      return;
    }
    const editingField = event.target.closest('input:not([type=range]), textarea, select, [contenteditable], [role="tab"]');
    if (editingField || (event.target.matches('input[type=range]') && ['arrowleft', 'arrowright', 'home', 'end'].includes(key))) return;
    const sourceFocused = source.contains(event.target) || event.target === sourceTab ||
      (event.target === document.body && sourcePaneQuery.matches && monitors.dataset.view === 'source');
    if (accelerated) {
      if (!['z', 'y', 'k'].includes(key)) return;
      if (key === 'k' && sourceFocused) return;
      event.preventDefault();
      if (key === 'k') {
        if (!event.repeat && !split.disabled) split.click();
      } else {
        undoEdit(event.shiftKey || key === 'y' ? 1 : -1);
      }
      return;
    }
    if (event.repeat && ['s', 'delete', ' ', 'enter', 'i', 'o'].includes(key)) return;
    const sourceApi = window.CutgrainSourceMonitor;
    if (sourceFocused && ['arrowleft', 'arrowright', 'home', 'end'].includes(key)) {
      event.preventDefault();
      sourceApi?.navigate(key);
      return;
    }
    const actions = {
      s: () => { if (!split.disabled) split.click(); },
      delete: () => { if (!remove.disabled) remove.click(); },
      arrowleft: () => seek(timelineFrame() - 1),
      arrowright: () => seek(timelineFrame() + 1),
      home: () => seek(0),
      end: () => seek(frameCount() - 1)
    };
    if (key === ' ' && !event.target.closest('button, summary, a')) {
      event.preventDefault();
      if (sourceFocused) sourceApi?.togglePlay();
      else togglePlay();
    } else if (sourceFocused && ['i', 'o', 'enter'].includes(key) && !event.target.closest('summary, a') &&
      (key !== 'enter' || !event.target.closest('button'))) {
      event.preventDefault();
      if (key === 'enter') sourceApi?.append();
      else sourceApi?.mark(key === 'i' ? 'in' : 'out');
    } else if (!sourceFocused && Object.hasOwn(actions, key)) {
      event.preventDefault();
      actions[key]();
    }
  });

  function viewsHidden() { return view.hidden || !config; }

  window.CutgrainWorkbench = {
    library, recentClips, source, emptyImport, emptyAdd,
    seek, timelineFrame, perform, addLayers, editLayer, selectLayer, selectedLayer, isMediaLayer, focusLayer, layerOptions, onNewProject,
    inspectTransition, reveal, selectMonitor, showBin, showProgram,
    activePanel: () => panelName,
    isPlayingLive: () => frameLoop !== null,
    pauseProgram, showActivity, hideActivity, applyProgramVolume, latestTimelineStatus: () => timelineStatus.textContent
  };
})();
