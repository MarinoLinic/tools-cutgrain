'use strict';
(() => {
  function make(tag, label, css) {
    const node = document.createElement(tag);
    if (label) node.textContent = label;
    if (css) node.className = css;
    return node;
  }
  const launcher = make('button', 'Recipe', 'quiet');
  launcher.id = 'desktop-recipe-button';
  launcher.type = 'button';
  launcher.setAttribute('aria-haspopup', 'dialog');
  document.querySelector('.project-actions').append(launcher);

  const dialog = make('dialog', '', 'desktop-recipe');
  dialog.id = 'desktop-recipe-dialog';
  dialog.setAttribute('aria-labelledby', 'desktop-recipe-title');
  const head = make('div', '', 'panel-heading');
  const title = make('h2', 'Project recipe');
  title.id = 'desktop-recipe-title';
  const close = make('button', '×', 'quiet desktop-icon-button');
  close.type = 'button';
  close.setAttribute('aria-label', 'Close project recipe');
  close.addEventListener('click', () => dialog.close());
  head.append(title, close);
  const draft = make('textarea', '', 'desktop-recipe-json');
  draft.id = 'desktop-recipe-json';
  draft.setAttribute('aria-label', 'Project recipe JSON');
  draft.wrap = 'off';
  draft.spellcheck = false;
  const actions = make('div', '', 'desktop-recipe-actions');
  const validate = make('button', 'Validate');
  validate.type = 'button';
  validate.id = 'desktop-recipe-validate';
  const copy = make('button', 'Copy JSON');
  copy.type = 'button';
  const reset = make('button', 'Reset draft', 'quiet');
  reset.type = 'button';
  actions.append(validate, copy, reset);

  const save = make('div', '', 'desktop-recipe-save');
  const path = make('input');
  path.id = 'desktop-recipe-path';
  path.type = 'text';
  path.placeholder = String.raw`C:\Videos\edit-copy.json`;
  path.setAttribute('aria-label', 'Path for the new project JSON');
  const choose = make('button', 'Choose folder');
  choose.type = 'button';
  const write = make('button', 'Save JSON copy', 'primary');
  write.type = 'button';
  write.id = 'desktop-recipe-save';
  const adopt = make('button', 'Open saved copy');
  adopt.type = 'button';
  adopt.hidden = true;
  save.append(path, choose, write, adopt);
  const status = make('p', '', 'hint desktop-recipe-status');
  status.setAttribute('role', 'status');
  dialog.append(head, draft, actions, save, status);
  document.body.append(dialog);

  dialog.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault();
      event.stopPropagation();
      if (!write.disabled) write.click();
    }
  });

  let contextPath;
  let contextRevision;
  let hasDraft = false;
  let running = false;
  let savedPath = null;
  window.VideoToolsRecipe = {
    hasDraft: () => hasDraft,
    confirmDiscard: () => !hasDraft || confirm('Discard the unsaved recipe draft?'),
    clearDraft() {
      hasDraft = false;
      savedPath = null;
      adopt.hidden = true;
      if (dialog.open) dialog.close();
    },
  };
  $('new-project').addEventListener('click', event => {
    if (!window.VideoToolsRecipe.confirmDiscard()) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    const previousClips = clips;
    queueMicrotask(() => {
      if (clips !== previousClips) window.VideoToolsRecipe.clearDraft();
    });
  }, {capture: true});
  function show(message, error = false) {
    status.textContent = message;
    status.classList.toggle('error', error);
  }
  function loadDraft() {
    contextPath = projectPath;
    contextRevision = revision;
    draft.value = JSON.stringify(project(), null, 2);
    hasDraft = false;
    savedPath = null;
    adopt.hidden = true;
    show('');
  }
  launcher.addEventListener('click', () => {
    if (!clips.length) {
      notice('Add or open a clip to inspect its project recipe.', true);
      $('add-media').focus();
      return;
    }
    if (!hasDraft || projectPath !== contextPath) loadDraft();
    if (hasDraft && revision !== contextRevision) show('This draft predates changes in the editor. Reset draft to start from the current edit.');
    if (!dialog.open) dialog.showModal();
    draft.focus();
  });
  draft.addEventListener('input', () => {
    hasDraft = true;
    savedPath = null;
    adopt.hidden = true;
  });

  function object() {
    const value = JSON.parse(draft.value);
    if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('The recipe must be a JSON object.');
    return value;
  }
  async function handle(operation) {
    if (running) return;
    running = true;
    [validate, choose, write, adopt, reset].forEach(button => { button.disabled = true; });
    try { await operation(); }
    catch (error) { show(error.message, true); }
    finally {
      running = false;
      [validate, choose, write, adopt, reset].forEach(button => { button.disabled = false; });
    }
  }
  validate.addEventListener('click', () => handle(async () => {
    const result = await api('validate', {project: object()});
    show('Valid project · ' + result.duration.toFixed(3) + ' seconds.');
  }));
  copy.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(draft.value); show('Recipe copied.'); }
    catch (error) { show(error.message, true); }
  });
  reset.addEventListener('click', () => {
    if (!hasDraft || confirm('Replace this recipe draft with the current edit?')) loadDraft();
  });
  choose.addEventListener('click', () => handle(async () => {
    const result = await api('pick', {kind: 'folder'});
    if (result.paths[0]) path.value = outputPath(result.paths[0], 'edit-copy.json');
  }));
  write.addEventListener('click', () => handle(async () => {
    const destination = path.value.trim().replace(/^"|"$/g, '');
    if (!destination) throw new Error('Choose a path for the new project JSON.');
    const recipe = object();
    const result = await api('save', {project: recipe, path: destination, overwrite: false});
    savedPath = result.files[0];
    hasDraft = false;
    adopt.hidden = false;
    show('Saved ' + savedPath + '.');
  }));
  adopt.addEventListener('click', () => handle(async () => {
    if (!savedPath) return;
    if (await window.VideoToolsDesktop.openProject(savedPath)) {
      loadDraft();
      dialog.close();
    }
  }));
})();
