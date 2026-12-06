'use strict';
(() => {
  const tabs = document.querySelector('.tabs');
  const top = document.querySelector('.topbar');
  const editorTab = $('edit-tab');
  const converterTab = $('convert-tab');
  const motionQuery = () => api('desktop/motion');
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let motionRecipes;
  let activeTool = false;
  let restoreFocus = null;
  let actionIndex = [];

  window.VideoToolsDesktop = {
    request(path, body) {
      if (!path.startsWith('/api/')) throw new Error('Choose a local Cutgrain API route.');
      return api(path.slice('/api/'.length), body);
    },
    currentProject: () => projectPath,
    setInspector,
    async openProject(path) {
      const previousClips = clips;
      await loadProject(path);
      if (clips === previousClips) return false;
      editorTab.click();
      return true;
    },
    setToolActive(value) {
      activeTool = Boolean(value);
    },
    close() {
      if (window.VideoToolsRecipe && !window.VideoToolsRecipe.confirmDiscard()) return true;
      if (activeTool && !confirm('Cancel the running tool and close Cutgrain?')) return true;
      if (currentJob && !confirm('Cancel the running export and close Cutgrain?')) return true;
      if (dirty && !confirm('Close Cutgrain with unsaved project edits?')) return true;
      api('shutdown', {}).then(() => { dirty = false; }).catch(error => notice(error.message, true));
      return true;
    },
  };

  function element(tag, classes, text) {
    const node = document.createElement(tag);
    if (classes) node.className = classes;
    if (text) node.textContent = text;
    return node;
  }

  const effectButton = element('button', 'tab desktop-effects-trigger', 'Effects');
  effectButton.id = 'desktop-effects-button';
  effectButton.type = 'button';
  effectButton.setAttribute('aria-haspopup', 'dialog');
  effectButton.setAttribute('aria-expanded', 'false');
  effectButton.setAttribute('aria-keyshortcuts', 'Control+Shift+E');
  tabs.insertBefore(effectButton, $('summary'));

  const dock = element('nav', 'desktop-jumps');
  dock.setAttribute('aria-label', 'Editor panels');
  $('editor').before(dock);
  const inspector = document.querySelector('.inspector');
  inspector.id = 'desktop-inspector';
  const dockLinks = [
    ['Timeline', '.timeline', '#timeline-track'],
    ['Rhythm', '#rhythm-review', '#rhythm-add-music'],
    ['Layers', '.overlays-panel', '#add-overlay'],
    ['Export', '.export', '#export-name'],
  ];
  for (const [label, target, focus] of dockLinks) {
    const button = element('button', 'quiet', label);
    button.type = 'button';
    button.addEventListener('click', () => jump({target, focus}));
    dock.append(button);
  }
  const inspectorToggle = element('button', 'quiet desktop-inspector-toggle', 'Inspector');
  inspectorToggle.type = 'button';
  inspectorToggle.setAttribute('aria-controls', inspector.id);
  inspectorToggle.setAttribute('aria-pressed', 'true');
  dock.append(inspectorToggle);
  let inspectorOpen = true;
  function setInspector(open) {
    if (inspectorOpen === open) return;
    inspectorOpen = open;
    $('editor').classList.toggle('desktop-inspector-closed', !open);
    inspectorToggle.setAttribute('aria-pressed', String(open));
    if (!open && inspector.contains(document.activeElement)) inspectorToggle.focus();
    inspector.inert = !open;
  }
  inspectorToggle.addEventListener('click', () => setInspector(!inspectorOpen));
  let previewResize = null;
  new ResizeObserver(() => {
    if (previewResize !== null) cancelAnimationFrame(previewResize);
    previewResize = requestAnimationFrame(() => { previewResize = null; renderPreview(); });
  }).observe($('stage'));
  editorTab.addEventListener('click', () => { dock.hidden = false; });
  converterTab.addEventListener('click', () => { dock.hidden = true; });
  const converterEffects = $('convert-effects').closest('details');
  const converterIsAudio = () => $('convert-kind').value === 'audio';
  $('convert-kind').addEventListener('change', () => { converterEffects.hidden = converterIsAudio(); });

  const dashboard = element('section', 'desktop-effects');
  dashboard.id = 'desktop-effects-index';
  dashboard.setAttribute('role', 'dialog');
  dashboard.setAttribute('aria-labelledby', 'desktop-effects-title');
  dashboard.setAttribute('popover', 'auto');
  effectButton.setAttribute('aria-controls', dashboard.id);
  document.body.append(dashboard);

  const head = element('header', 'desktop-fx-head');
  const title = element('h2', '', 'Effects');
  title.id = 'desktop-effects-title';
  const dismiss = element('button', 'quiet desktop-icon-button', '×');
  dismiss.type = 'button';
  dismiss.setAttribute('aria-label', 'Close effects');
  dismiss.addEventListener('click', closeIndex);
  head.append(title, dismiss);
  const search = element('input', 'desktop-fx-search');
  search.type = 'search';
  search.placeholder = 'Find effects or controls';
  search.setAttribute('aria-label', search.placeholder);
  const groups = element('div', 'desktop-fx-groups');
  const noMatches = element('p', 'desktop-fx-empty', 'No matching effects or controls.');
  noMatches.hidden = true;
  dashboard.append(head, search, groups, noMatches);

  const actions = [
    ['Clip', 'Color & looks', '#clip-effects', '[data-fx=preset]', {clip: true}],
    ['Clip', 'Timed effects', '#clip-effects .timed-effects', '[data-accent-preset]', {clip: true}],
    ['Clip', 'Speed & timing', '#clip-speed', null, {clip: true, keywords: 'velocity playback rate retime'}],
    ['Clip', 'Transitions', '#clip-transition', null, {clip: true}],
    ['Clip', 'Voice & fades', '#clip-audio-preset', null, {clip: true}],
    ['Timeline', 'Roll cut', '#cut-trim', '#cut-review', {clip: true, keywords: 'trim boundary one frame'}],
    ['Movie', 'Effect recipes', '#effect-recipes', '#recipe-template', {keywords: 'editable template manual preset JSON'}],
    ['Movie', 'Color & looks', '#global-effects', '[data-fx=preset]'],
    ['Movie', 'Timed effects', '#global-effects .timed-effects', '[data-accent-preset]'],
    ['Converter', 'Converter effects', '#convert-effects', '[data-fx=preset]', {converter: true}],
    ['Layers', 'Stock graphics', '#graphic-shelf', '#graphic-preset', {clip: true}],
    ['Layers', 'Caption styles', '.titles', '#desktop-caption-style'],
    ['Layers', 'Picture & video overlays', '.overlays-panel', '#add-overlay'],
    ['Layers', 'Object highlights', '.annotations-panel', '#draw-outline'],
  ];

  function openAncestors(node) {
    for (let parent = node; parent; parent = parent.parentElement) {
      if (parent.tagName === 'DETAILS') parent.open = true;
    }
  }

  function jump(action, option) {
    (action.converter ? converterTab : editorTab).click();
    const target = document.querySelector(action.target);
    if (target) window.CutgrainWorkbench?.reveal(target);
    if (!target || target.closest('[hidden]')) {
      notice(action.clip ? 'Add and select a clip to use those controls.' : 'These controls are unavailable for the current edit.', true);
      ($('cg-import') || $('add-media')).focus();
      return;
    }
    if (inspector.contains(target)) setInspector(true);
    const focus = (action.focus ? target.querySelector(action.focus) : target) || target;
    openAncestors(focus);
    if (option && focus instanceof HTMLSelectElement) {
      const match = [...focus.options].find(item => item.value === option);
      if (match && !match.disabled && focus.value !== option) {
        focus.value = option;
        focus.dispatchEvent(new Event('input', {bubbles: true}));
        focus.dispatchEvent(new Event('change', {bubbles: true}));
      }
    }
    target.scrollIntoView({block: 'nearest', behavior: reducedMotion.matches ? 'instant' : 'smooth'});
    const focusable = focus.matches('button, input, select, summary, textarea, a[href], [tabindex]');
    if (!focusable) focus.tabIndex = -1;
    focus.focus({preventScroll: true});
  }

  function closeIndex() {
    if (dashboard.matches(':popover-open')) dashboard.hidePopover();
  }

  function positionIndex() {
    const anchor = effectButton.getBoundingClientRect();
    const rightEdge = Math.max(12, window.innerWidth - dashboard.offsetWidth - 12);
    dashboard.style.setProperty('--fx-left', Math.min(rightEdge, anchor.left) + 'px');
    dashboard.style.setProperty('--fx-top', (anchor.bottom + 5) + 'px');
  }

  function allKnownSelects(action) {
    const parent = document.querySelector(action.target);
    if (!parent) return [];
    const select = action.focus ? parent.querySelector(action.focus) : parent;
    if (!(select instanceof HTMLSelectElement)) return [];
    return [...select.options].filter(option => option.value && !option.disabled)
      .map(option => ({label: option.textContent.trim(), value: option.value}));
  }

  function actionButton(label, detail, action, list) {
    const button = element('button', 'desktop-fx-action');
    button.type = 'button';
    button.append(element('strong', '', label), element('small', '', detail));
    button.addEventListener('click', () => {
      restoreFocus = null;
      closeIndex();
      action();
    });
    list.append(button);
    return button;
  }

  function drawIndex() {
    const query = search.value.trim().toLowerCase();
    groups.replaceChildren();
    const sections = new Map();
    function listFor(label) {
      if (!sections.has(label)) {
        const section = element('section', 'desktop-fx-section');
        section.append(element('h3', '', label));
        groups.append(section);
        sections.set(label, section);
      }
      return sections.get(label);
    }
    if (!query || 'motion presets keyframes zoom slide impulse freeze'.includes(query)) {
      actionButton('Motion presets', 'Clips, captions and overlays', () => openMotion(), listFor('Motion'));
    }
    for (const action of actionIndex) {
      const defaultMatch = [action.group, action.label, action.keywords].join(' ').toLowerCase().includes(query);
      if (!query || defaultMatch) {
        const detail = action.clip && selected < 0 ? 'Select a clip first' : action.detail;
        const unavailable = action.converter && converterIsAudio();
        const button = actionButton(action.label, unavailable ? 'Switch Converter to Video / GIF' : detail, () => jump(action), listFor(action.group));
        button.disabled = (action.clip && selected < 0) || unavailable;
      }
      if (!query || defaultMatch) continue;
      for (const item of allKnownSelects(action)) {
        if (!item.label.toLowerCase().includes(query) && !item.value.includes(query)) continue;
        const button = actionButton(item.label, action.group + ' · ' + action.label, () => {
          // A color look changes immediately when its real control changes. An effect or stock
          // graphic stays selected in its control until its Add button is pressed.
          jump(action, item.value);
        }, listFor(action.group));
        button.disabled = (action.clip && selected < 0) || (action.converter && converterIsAudio());
      }
    }
    for (const [name, spec] of Object.entries(motionRecipes || {})) {
      if (!query || (!name.includes(query) && !motionLabel(name).toLowerCase().includes(query))) continue;
      actionButton(motionLabel(name), spec.targets.map(layerLabel).join(' / '), () => openMotion(name), listFor('Motion presets'));
    }
    noMatches.hidden = !!sections.size;
  }

  const descriptions = {
    'Color & looks': 'Presets and adjustments',
    'Timed effects': 'Place an effect on the timeline',
    'Speed & timing': 'Set playback rate for the selected clip',
    'Transitions': 'Cuts, fades and impact transitions',
    'Voice & fades': 'Voice cleanup and fades',
    'Converter effects': 'Style a conversion',
    'Stock graphics': 'Add a bundled overlay',
    'Caption styles': 'Apply a look to existing text',
    'Picture & video overlays': 'Layer, mask and animate',
    'Object highlights': 'Draw an outline on the preview',
  };
  actionIndex = actions.map(([group, label, target, focus, extra]) => ({
    group, label, target, focus, detail: descriptions[label], ...extra,
  }));

  async function showIndex() {
    if (dashboard.matches(':popover-open')) { closeIndex(); return; }
    search.value = '';
    restoreFocus = document.activeElement;
    drawIndex();
    dashboard.showPopover();
    positionIndex();
    search.focus();
    if (!motionRecipes) {
      try { motionRecipes = (await motionQuery()).recipes; }
      catch (error) { notice(error.message, true); }
      if (dashboard.matches(':popover-open')) drawIndex();
    }
  }
  dashboard.addEventListener('toggle', event => {
    const open = event.newState === 'open';
    effectButton.setAttribute('aria-expanded', String(open));
    if (!open && restoreFocus) {
      restoreFocus.focus({preventScroll: true});
      restoreFocus = null;
    }
  });
  effectButton.addEventListener('click', showIndex);
  search.addEventListener('input', drawIndex);
  window.addEventListener('resize', () => {
    if (dashboard.matches(':popover-open')) positionIndex();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && dashboard.matches(':popover-open')) {
      event.preventDefault();
      closeIndex();
      return;
    }
    if (event.ctrlKey && event.shiftKey && event.code === 'KeyE' && !document.querySelector('dialog[open]')) {
      event.preventDefault();
      showIndex();
    }
    if (event.key === 'ArrowDown' && event.target === search) {
      const option = groups.querySelector('button:not(:disabled)');
      if (option) { event.preventDefault(); option.focus(); }
    }
  });

  function layerLabel(id) {
    return {clips: 'Clip', texts: 'Caption', overlays: 'Overlay'}[id] || id;
  }
  function motionLabel(name) {
    const title = name.replaceAll('-', ' ').replace(/^./, c => c.toUpperCase());
    return title.startsWith('Impulse ') ? title.replace(/^Impulse /, 'Impulse Note · ') : title;
  }

  const recipeDialog = element('dialog', 'desktop-motion-dialog');
  recipeDialog.id = 'desktop-motion-dialog';
  recipeDialog.setAttribute('aria-labelledby', 'desktop-motion-title');
  const motionHead = element('div', 'panel-heading');
  const motionTitle = element('h2', '', 'Motion presets');
  motionTitle.id = 'desktop-motion-title';
  const motionClose = element('button', 'quiet desktop-icon-button', '×');
  motionClose.type = 'button';
  motionClose.setAttribute('aria-label', 'Close motion presets');
  motionClose.addEventListener('click', () => recipeDialog.close());
  motionHead.append(motionTitle, motionClose);
  const targetSelect = document.createElement('select');
  targetSelect.id = 'desktop-motion-target';
  const recipeSelect = document.createElement('select');
  recipeSelect.id = 'desktop-motion-recipe';
  const options = element('div', 'desktop-motion-options');
  const recipeStatus = element('p', 'hint desktop-motion-status');
  recipeStatus.setAttribute('role', 'status');
  const motionApply = element('button', 'primary', 'Apply motion');
  motionApply.type = 'button';
  motionApply.id = 'desktop-motion-apply';

  function labelFor(title, field) {
    const label = element('label', '', title);
    label.append(field);
    return label;
  }

  recipeDialog.append(motionHead, labelFor('Layer', targetSelect), labelFor('Preset', recipeSelect),
    options, recipeStatus, motionApply);
  document.body.append(recipeDialog);
  recipeDialog.addEventListener('close', () => effectButton.focus({preventScroll: true}));

  function availableLayers() {
    return {
      clips: clips.map((ref, index) => ({ref, index, label: (index + 1) + '. ' + ref.name})),
      texts: texts.filter(value => value.text.trim())
        .map((ref, index) => ({ref, index, label: ref.text.trim().replace(/\s+/g, ' ').slice(0, 60)})),
      overlays: overlays.map((ref, index) => ({ref, index, label: (index + 1) + '. ' + ref.name})),
    };
  }
  function readLayer() {
    const [collection, index] = targetSelect.value.split(':');
    return [collection, availableLayers()[collection]?.[Number(index)]];
  }

  function motionFields() {
    const name = recipeSelect.value;
    const spec = motionRecipes?.[name];
    options.replaceChildren();
    motionApply.disabled = !spec;
    if (!spec) return;
    let fields;
    if ('attack' in spec) {
      fields = [['zoom', 'Zoom', 1, 8, spec.zoom], ['attack', 'Attack (s)', .01, 2, spec.attack],
        ['release', 'Release (s)', .01, 2, spec.release], ['x', 'Horizontal center', 0, 1, .5], ['y', 'Vertical center', 0, 1, .5]];
    } else if (name === 'zoom-into-cut') {
      fields = [['zoom', 'Zoom', 1, 8, spec.zoom], ['duration', 'Movement (s)', .01, 2, spec.duration],
        ['x', 'Horizontal center', 0, 1, .5], ['y', 'Vertical center', 0, 1, .5]];
    } else if ('zoom' in spec) {
      fields = [['zoom', 'Zoom', 1, 8, spec.zoom]];
    } else {
      fields = [['duration', 'Movement (s)', .01, 10, spec.duration]];
    }
    for (const [name, label, min, max, value] of fields) {
      const input = document.createElement('input');
      input.name = name;
      input.type = 'number';
      input.step = 'any';
      input.min = min;
      input.max = max;
      input.value = Number(value.toFixed(7));
      options.append(labelFor(label, input));
    }
  }

  function updateRecipes(preferred) {
    const [collection] = readLayer();
    const valid = Object.entries(motionRecipes || {}).filter(([, spec]) => spec.targets.includes(collection));
    recipeSelect.replaceChildren(...valid.map(([name]) => new Option(motionLabel(name), name)));
    if (valid.some(([name]) => preferred === name)) recipeSelect.value = preferred;
    motionFields();
  }

  async function openMotion(preferred) {
    try {
      if (!motionRecipes) motionRecipes = (await motionQuery()).recipes;
      const available = availableLayers();
      targetSelect.replaceChildren();
      for (const [collection, entries] of Object.entries(available)) {
        if (!entries.length) continue;
        const group = document.createElement('optgroup');
        group.label = layerLabel(collection);
        group.append(...entries.map(entry => new Option(entry.label, collection + ':' + entry.index)));
        targetSelect.append(group);
      }
      const compatible = motionRecipes[preferred]?.targets;
      if ((!compatible || compatible.includes('clips')) && selected >= 0) {
        targetSelect.value = 'clips:' + selected;
      } else if (compatible) {
        const target = compatible.find(collection => available[collection].length);
        if (target) targetSelect.value = target + ':0';
      }
      recipeStatus.textContent = targetSelect.options.length
        ? 'This preset updates the layer’s motion or reveal.'
        : 'Add a clip, caption, or overlay first.';
      updateRecipes(preferred);
      if (!recipeDialog.open) recipeDialog.showModal();
      targetSelect.focus();
    } catch (error) {
      notice(error.message, true);
    }
  }
  targetSelect.addEventListener('change', () => updateRecipes(recipeSelect.value));
  recipeSelect.addEventListener('change', motionFields);
  motionApply.addEventListener('click', async () => {
    const [collection, layer] = readLayer();
    if (!layer) return;
    const inputs = [...options.querySelectorAll('input')];
    if (inputs.some(input => !input.reportValidity())) return;
    const recipe = recipeSelect.value;
    const version = revision;
    motionApply.disabled = true;
    recipeStatus.textContent = 'Applying motion…';
    try {
      const response = await api('desktop/motion', {
        collection, index: layer.index, name: recipe, project: project(),
        options: Object.fromEntries(inputs.filter(input => input.value).map(input => [input.name, Number(input.value)])),
      });
      const current = availableLayers()[collection]?.[layer.index];
      if (!recipeDialog.open || version !== revision || current?.ref !== layer.ref) {
        recipeStatus.textContent = 'The edit changed. Select the layer and try again.';
        return;
      }
      for (const key of ['motion', 'keyframes', 'entrance', 'exit', 'fade_in', 'reveal']) {
        if (Object.hasOwn(response.layer, key)) layer.ref[key] = response.layer[key];
      }
      changed();
      if (collection === 'clips') renderInspector();
      if (collection === 'texts') renderTexts();
      if (collection === 'overlays') renderOverlays();
      recipeStatus.textContent = motionLabel(recipe) + ' applied.';
    } catch (error) {
      recipeStatus.textContent = error.message;
    } finally {
      motionApply.disabled = false;
    }
  });

  const captionBar = element('div', 'desktop-caption-tools');
  const captionStyle = document.createElement('select');
  captionStyle.id = 'desktop-caption-style';
  captionStyle.add(new Option('Choose a style', ''));
  for (const option of $('caption-style').options) if (option.value) captionStyle.add(option.cloneNode(true));
  const styleTarget = document.createElement('select');
  styleTarget.id = 'desktop-caption-target';
  const styleApply = element('button', '', 'Apply style');
  styleApply.type = 'button';
  styleApply.id = 'desktop-caption-apply';
  const captionNote = element('p', 'hint desktop-caption-status');
  captionNote.setAttribute('role', 'status');
  function updateCaptionTargets() {
    const current = styleTarget.value;
    styleTarget.replaceChildren(new Option('All captions', '*'));
    for (const {index, label} of availableLayers().texts) styleTarget.add(new Option(label, index));
    if ([...styleTarget.options].some(option => option.value === current)) styleTarget.value = current;
    styleApply.disabled = !texts.some(value => value.text.trim()) || !captionStyle.value;
  }
  captionBar.append(labelFor('Caption style', captionStyle), labelFor('Apply to', styleTarget), styleApply, captionNote);
  $('text-list').before(captionBar);
  captionStyle.addEventListener('change', updateCaptionTargets);
  styleTarget.addEventListener('focus', updateCaptionTargets);
  new MutationObserver(updateCaptionTargets).observe($('text-list'), {childList: true});
  updateCaptionTargets();
  styleApply.addEventListener('click', async () => {
    const candidates = availableLayers().texts;
    const layers = styleTarget.value === '*' ? candidates : candidates.filter(entry => String(entry.index) === styleTarget.value);
    const version = revision;
    styleApply.disabled = true;
    captionNote.textContent = 'Applying caption style…';
    try {
      const response = await api('desktop/caption-style', {
        name: captionStyle.value, project: project(), indices: layers.map(layer => layer.index),
      });
      if (version !== revision) { captionNote.textContent = 'The edit changed. Apply the style again.'; return; }
      layers.forEach((layer, i) => Object.assign(layer.ref, response.styles[i]));
      changed();
      renderTexts();
      captionNote.textContent = layers.length === 1 ? 'Caption styled.' : layers.length + ' captions styled.';
    } catch (error) {
      captionNote.textContent = error.message;
    } finally {
      updateCaptionTargets();
    }
  });

  // Preserve the original Quit handler and its project/active-render prompts.
  top.addEventListener('click', event => {
    if (event.target.closest('#quit') && window.VideoToolsRecipe &&
        !window.VideoToolsRecipe.confirmDiscard()) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    if (event.target.closest('#quit') && activeTool) {
      if (!confirm('Cancel the running tool and close Cutgrain?')) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }
  }, {capture: true});
})();
