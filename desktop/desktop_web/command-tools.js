(() => {
  "use strict";

  function element(tag, className = "", text) {
    const node = document.createElement(tag);
    node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(text, className = "") {
    const node = element("button", className, text);
    node.type = "button";
    return node;
  }

  async function request(route, body) {
    const bridge = window.VideoToolsDesktop;
    if (!bridge?.request) throw new Error("The desktop tools are unavailable.");
    return bridge.request(route, body);
  }

  function message(error) {
    return error instanceof Error ? error.message : String(error);
  }

  const nav = document.querySelector("nav.tabs");
  if (!nav) return;

  const launcher = button("Tools", "tab vt-tools-launcher");
  launcher.id = "desktop-tools-tab";
  launcher.setAttribute("aria-haspopup", "dialog");
  launcher.setAttribute("aria-expanded", "false");
  launcher.setAttribute("aria-controls", "desktop-tools");
  nav.insertBefore(launcher, nav.querySelector("#summary"));

  const dialog = element("dialog", "vt-tools-dialog");
  dialog.id = "desktop-tools";
  dialog.setAttribute("aria-labelledby", "desktop-tools-title");
  const header = element("header", "vt-tools-header");
  const title = element("h2", "", "Tools");
  title.id = "desktop-tools-title";
  const narrow = window.matchMedia("(max-width: 650px)");
  const compactTools = button("Hide list", "vt-tool-secondary vt-tools-compact-list");
  compactTools.setAttribute("aria-controls", "desktop-tools-rail");
  compactTools.setAttribute("aria-expanded", "true");
  const close = button("Close", "vt-tool-secondary");
  close.addEventListener("click", () => dialog.close());
  const headerActions = element("div", "vt-tools-header-actions");
  headerActions.append(compactTools, close);
  header.append(title, headerActions);

  const body = element("div", "vt-tools-body");
  const rail = element("section", "vt-tools-rail");
  rail.id = "desktop-tools-rail";
  rail.setAttribute("aria-label", "Find a tool");
  const filter = element("input", "vt-tools-search");
  filter.type = "search";
  filter.placeholder = "Find a tool";
  filter.setAttribute("aria-label", "Find a tool");
  const commandList = element("nav", "vt-tools-list");
  commandList.setAttribute("aria-label", "Commands");
  rail.append(filter, commandList);

  const details = element("section", "vt-tool-details");
  const detailScroll = element("div", "vt-tool-scroll");
  const currentForm = element("div");
  const receipt = element("div", "vt-tool-receipt");
  receipt.tabIndex = -1;
  receipt.setAttribute("aria-label", "Tool result");
  detailScroll.append(currentForm, receipt);
  const footer = element("footer", "vt-tools-footer");
  const status = element("p", "vt-tool-status");
  status.setAttribute("role", "status");
  const actions = element("div", "vt-tool-footer-actions");
  const lastResult = button("View result", "vt-tool-secondary");
  const cancel = button("Cancel", "vt-tool-secondary");
  const run = button("Run tool", "vt-tool-run");
  run.type = "submit";
  actions.append(lastResult, cancel, run);
  footer.append(status, actions);
  details.append(detailScroll, footer);
  body.append(rail, details);
  dialog.append(header, body);
  document.body.append(dialog);

  let groups = [];
  let activeCommand;
  let loadCatalog;
  let job;
  let statusTimer;
  let displayedReceipt;
  const forms = new Map();
  const runningStates = new Set(["starting", "queued", "running", "cancelling", "canceling"]);
  const projectTools = new Set(["project", "pack", "captions", "apply", "restore"]);
  const doneStates = new Set(["complete", "completed", "succeeded", "success", "failed", "error", "cancelled", "canceled"]);

  function isBusy() {
    return Boolean(job && (runningStates.has(job.status) || job.disconnected));
  }

  function setStatus(text, error = false) {
    status.textContent = text;
    status.classList.toggle("vt-tool-error", error);
  }

  function findCommand(id) {
    return groups.flatMap(group => group.commands).find(command => command.id === id);
  }

  function optionLabel(value) {
    if (typeof value !== "string") return String(value);
    return value.replace(/[-_]/g, " ").replace(/^\w/, first => first.toUpperCase());
  }

  function showToolList(open) {
    dialog.classList.toggle("vt-tools-list-collapsed", !open);
    compactTools.setAttribute("aria-expanded", String(open));
    compactTools.textContent = open ? "Hide list" : "Find a tool";
  }

  compactTools.addEventListener("click", () => {
    const open = compactTools.getAttribute("aria-expanded") !== "true";
    showToolList(open);
    if (open) filter.focus();
  });

  function renderList() {
    commandList.replaceChildren();
    const words = filter.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let matches = 0;
    for (const group of groups) {
      const shown = group.commands.filter(command => {
        const search = [group.label, command.id, command.label, command.help].join(" ").toLowerCase();
        return words.every(word => search.includes(word));
      });
      if (!shown.length) continue;
      matches += shown.length;
      const section = element("section", "vt-tools-menu-group");
      section.append(element("h3", "", group.label));
      for (const command of shown) {
        const item = button(command.label, "vt-tool-choice");
        item.dataset.command = command.id;
        item.setAttribute("aria-current", command.id === activeCommand ? "true" : "false");
        item.addEventListener("click", () => {
          switchTo(command.id);
          if (narrow.matches) {
            showToolList(false);
            currentForm.querySelector("h3").focus({ preventScroll: true });
          }
        });
        section.append(item);
      }
      commandList.append(section);
    }
    if (!matches && groups.length) {
      commandList.append(element("p", "vt-tool-muted vt-tool-menu-empty", "No matching tools."));
    }
  }

  function switchTo(id) {
    const command = findCommand(id);
    if (!command) return;
    if (!forms.has(id)) forms.set(id, createForm(command));
    activeCommand = id;
    currentForm.replaceChildren(forms.get(id).form);
    run.setAttribute("form", forms.get(id).form.id);
    detailScroll.scrollTop = 0;
    for (const item of commandList.querySelectorAll("[data-command]")) {
      item.setAttribute("aria-current", item.dataset.command === id ? "true" : "false");
    }
    refreshJob();
  }

  function makeInput(field, label) {
    let input;
    if (field.kind === "select") {
      input = element("select");
      let first = "Choose an option";
      if (!field.required) {
        first = field.default === null ? "Use default" : "Default (" + optionLabel(field.default) + ")";
      }
      input.append(new Option(first, ""));
      field.choices.forEach((value, index) => input.append(new Option(optionLabel(value), String(index))));
    } else if (field.multiline) {
      input = element("textarea");
      input.rows = 3;
    } else {
      input = element("input");
      input.type = field.kind === "number" ? "number" : "text";
      if (field.kind === "number") {
        input.step = field.integer ? "1" : "any";
        if (field.min !== undefined) input.min = String(field.min);
        if (field.max !== undefined) input.max = String(field.max);
      }
      if (field.default !== null && field.default !== "" && !Array.isArray(field.default)) {
        input.placeholder = String(field.default);
      }
    }
    input.setAttribute("aria-label", label);
    return input;
  }

  function readInput(definition, input) {
    if (input.value === "") return undefined;
    if (definition.kind === "number") return input.valueAsNumber;
    if (definition.kind === "select") return definition.choices[Number(input.value)];
    return input.value;
  }

  function createField(command, definition) {
    const field = element("div", "vt-tool-field");
    const id = "tool-" + command.id + "-" + definition.id;
    field.dataset.field = definition.id;
    const label = element("label", "vt-tool-label", definition.label);
    label.htmlFor = id;
    const guide = definition.help ? element("span", "vt-tool-help", definition.help) : null;
    if (guide) guide.id = id + "-help";
    const rows = [];
    let enabled = true;
    let required = definition.required;

    if (definition.kind === "checkbox") {
      field.classList.add("vt-tool-boolean");
      const check = element("input");
      check.type = "checkbox";
      check.id = id;
      check.checked = definition.default === true;
      if (guide) check.setAttribute("aria-describedby", guide.id);
      field.append(check, label);
      if (guide) field.append(guide);
      return {
        field,
        read() { return enabled ? check.checked : undefined; },
        setEnabled(value) {
          enabled = value;
          field.hidden = !value;
          check.disabled = !value;
        },
      };
    }

    const values = element("div", "vt-tool-values");
    field.append(label, values);
    if (guide) field.append(guide);

    function syncRows() {
      field.toggleAttribute("data-required", enabled && required);
      rows.forEach((entry, index) => {
        entry.inputs.forEach((input, slot) => {
          input.disabled = !enabled;
          input.required = enabled && required && index === 0;
          input.id = index === 0 && slot === 0 ? id : id + "-" + index + "-" + slot;
          if (definition.repeat && definition.arity < 2) {
            input.setAttribute("aria-label", definition.label + " " + (index + 1));
          }
        });
        if (entry.remove) entry.remove.disabled = required && rows.length === 1;
      });
    }

    function appendRow(prefill = "") {
      const row = element("div", "vt-tool-value-row");
      const tuple = element("div", "vt-tool-value-inputs");
      const inputs = [];
      for (let slot = 0; slot < definition.arity; slot++) {
        const name = definition.metavar?.[slot];
        const controlLabel = name ? definition.label + " " + optionLabel(name) : definition.label;
        const input = makeInput(definition, controlLabel);
        if (guide) input.setAttribute("aria-describedby", guide.id);
        if (name) input.placeholder = optionLabel(name);
        if (slot === 0 && prefill) input.value = prefill;
        inputs.push(input);
        tuple.append(input);
      }
      row.append(tuple);
      const extras = element("div", "vt-tool-field-actions");
      if (definition.chooser) {
        const browse = button("Browse", "vt-tool-secondary");
        browse.setAttribute("aria-label", "Browse for " + definition.label.toLowerCase());
        browse.dataset.kind = definition.chooser;
        browse.addEventListener("click", async () => {
          browse.disabled = true;
          try {
            const response = await request("/api/pick", { kind: definition.chooser });
            if (response.paths?.length && field.isConnected) {
              if (!definition.repeat && response.paths.length > 1) {
                throw new Error("Choose one file for " + definition.label.toLowerCase() + ".");
              }
              inputs[0].value = response.paths[0];
              if (definition.repeat && definition.arity === 1) {
                for (const path of response.paths.slice(1)) appendRow(path);
              }
            }
          } catch (error) {
            if (field.isConnected) setStatus(message(error), true);
          } finally {
            browse.disabled = false;
          }
        });
        extras.append(browse);
      }
      if (definition.isCurrentProject && window.VideoToolsDesktop?.currentProject) {
        const current = button("Use saved project", "vt-tool-secondary");
        current.addEventListener("click", () => {
          const path = window.VideoToolsDesktop.currentProject();
          if (path) inputs[0].value = path;
          else setStatus("Open or save a project first.", true);
        });
        extras.append(current);
      }
      const entry = { row, inputs, remove: null };
      if (definition.repeat) {
        const remove = button("Remove", "vt-tool-secondary");
        remove.setAttribute("aria-label", "Remove " + definition.label.toLowerCase() + " row");
        remove.addEventListener("click", () => {
          const focusIndex = rows.indexOf(entry);
          rows.splice(focusIndex, 1);
          row.remove();
          syncRows();
          if (rows.length) rows[Math.min(focusIndex, rows.length - 1)].inputs[0].focus();
          else add.focus();
        });
        extras.append(remove);
        entry.remove = remove;
      }
      if (extras.childElementCount) row.append(extras);
      values.append(row);
      rows.push(entry);
      syncRows();
      return inputs[0];
    }

    const add = definition.repeat ? button("Add another", "vt-tool-secondary vt-tool-add-row") : null;
    if (add) {
      add.setAttribute("aria-label", "Add another " + definition.label.toLowerCase());
      add.addEventListener("click", () => appendRow().focus());
      field.append(add);
    }
    appendRow();

    function readRows() {
      const valid = [];
      for (const entry of rows) {
        const row = entry.inputs.map(input => readInput(definition, input));
        if (row.every(value => value === undefined)) continue;
        if (row.includes(undefined)) {
          entry.inputs[row.indexOf(undefined)].focus();
          throw new Error("Complete all " + definition.label.toLowerCase() + " values in this row.");
        }
        valid.push(definition.arity === 1 ? row[0] : row);
      }
      return valid;
    }

    return {
      field,
      read() {
        if (!enabled) return undefined;
        const rows = readRows();
        if (!rows.length) return undefined;
        return definition.repeat ? rows : rows[0];
      },
      setEnabled(value, needsValue = definition.required) {
        enabled = value;
        required = needsValue;
        field.hidden = !value;
        syncRows();
      },
    };
  }

  function createForm(command) {
    const form = element("form", "vt-tool-form");
    form.id = "desktop-tool-form-" + command.id;
    const heading = element("h3", "", command.label);
    heading.tabIndex = -1;
    form.append(heading);
    if (command.help) form.append(element("p", "vt-tool-description", command.help));
    const grid = element("div", "vt-tool-fields");
    const fields = new Map(command.fields.map(field => [field.id, createField(command, field)]));
    const skip = new Set();
    const groupStarts = new Map();

    command.exclusiveGroups.forEach((group, index) => {
      const fieldset = element("fieldset", "vt-tool-exclusive");
      fieldset.append(element("legend", "", command.id === "preview" ? "Range location" : "Input source"));
      const toggles = element("div", "vt-tool-mode-options");
      const choices = group.fields.map(key => ({
        key,
        label: command.id === "preview" && key === "start"
          ? "Start and end times"
          : command.fields.find(field => field.id === key).label,
      }));
      if (!group.required) choices.unshift({ key: "", label: "No selection" });

      function select(key) {
        group.fields.forEach(field => fields.get(field).setEnabled(field === key, group.required));
        if (command.id === "preview" && fields.has("end")) {
          fields.get("end").setEnabled(key === "start", key === "start");
        }
      }

      choices.forEach((choice, position) => {
        const label = element("label", "vt-tool-mode-option");
        const radio = element("input");
        radio.type = "radio";
        radio.name = command.id + "-mode-" + index;
        radio.value = choice.key;
        radio.checked = position === 0;
        radio.addEventListener("change", () => {
          if (radio.checked) select(choice.key);
        });
        label.append(radio, document.createTextNode(choice.label));
        toggles.append(label);
      });
      fieldset.append(toggles);
      group.fields.forEach(key => fieldset.append(fields.get(key).field));
      if (command.id === "preview" && fields.has("end")) {
        fieldset.append(fields.get("end").field);
        skip.add("end");
      }
      select(choices[0].key);
      groupStarts.set(group.fields[0], fieldset);
      group.fields.forEach(key => skip.add(key));
    });

    for (const [key, entry] of fields) {
      if (groupStarts.has(key)) grid.append(groupStarts.get(key));
      else if (!skip.has(key)) grid.append(entry.field);
    }
    if (grid.childElementCount) form.append(grid);
    form.addEventListener("submit", event => {
      event.preventDefault();
      startJob(command, fields);
    });
    return { form };
  }

  function renderReceipt() {
    const available = job && job.command === activeCommand && !isBusy() && (job.report || job.stderr || job.error) ? job : null;
    if (displayedReceipt === available) return;
    displayedReceipt = available;
    receipt.replaceChildren();
    if (!available) return;
    receipt.append(element("h4", "", "Result"));
    const results = Array.isArray(job.report?.results) ? job.report.results : [];
    const filesByPath = new Map();
    results.forEach((result, index) => {
      if (!Array.isArray(result.files)) return;
      const writesProject = projectTools.has(job.command)
        || job.command === "pauses" && index === 0 && results.length > 1;
      for (const path of result.files) {
        if (typeof path !== "string") continue;
        filesByPath.set(path, {
          planned: result.status === "planned",
          project: writesProject && result.status === "saved" && /[.]json$/i.test(path),
        });
      }
    });
    for (const reason of results.map(result => result.error).filter(Boolean)) {
      receipt.append(element("p", "vt-tool-error", reason));
    }
    if (job.error && !results.some(result => result.error === job.error)) {
      receipt.append(element("p", "vt-tool-error", job.error));
    }
    if (filesByPath.size) {
      const files = element("ul", "vt-tool-result-files");
      for (const [path, output] of filesByPath) {
        const item = element("li");
        const code = element("code", "", path);
        const copyPath = button("Copy path", "vt-tool-secondary");
        copyPath.setAttribute("aria-label", "Copy path to " + path);
        copyPath.addEventListener("click", () => copyText(path, "Path copied."));
        const fileActions = element("div", "vt-tool-result-actions");
        if (output.planned) {
          code.append(element("span", "vt-tool-planned-output", "Planned path"));
        }
        if (output.project && window.VideoToolsDesktop?.openProject) {
          const openProject = button("Open project", "vt-tool-secondary");
          openProject.addEventListener("click", async () => {
            openProject.disabled = true;
            try {
              if (await window.VideoToolsDesktop.openProject(path)) dialog.close();
            } catch (error) {
              setStatus(message(error), true);
            } finally {
              openProject.disabled = false;
            }
          });
          fileActions.append(openProject);
        }
        fileActions.append(copyPath);
        item.append(code, fileActions);
        files.append(item);
      }
      receipt.append(files);
    }
    if (job.report) {
      const report = typeof job.report === "string" ? job.report : JSON.stringify(job.report, null, 2);
      const disclosure = element("details", "vt-tool-json");
      disclosure.append(element("summary", "", "Report"));
      const copyReport = button("Copy full report", "vt-tool-secondary");
      copyReport.addEventListener("click", () => copyText(report, "Report copied."));
      disclosure.append(copyReport, element("pre", "", limitText(report)));
      disclosure.open = !filesByPath.size && report.length < 20_000;
      receipt.append(disclosure);
    }
    if (job.stderr?.trim()) {
      const disclosure = element("details", "vt-tool-json");
      disclosure.append(element("summary", "", "Tool log"), element("pre", "", limitText(job.stderr)));
      receipt.append(disclosure);
    }
  }

  function limitText(value) {
    return value.length > 100_000 ? value.slice(0, 100_000) + "\n… display shortened" : value;
  }

  async function copyText(value, success) {
    try {
      await navigator.clipboard.writeText(value);
      setStatus(success);
    } catch (error) {
      setStatus("Clipboard unavailable. Select and copy the text directly.", true);
    }
  }

  function refreshJob() {
    const busy = isBusy();
    window.VideoToolsDesktop?.setToolActive?.(busy);
    const tool = job && findCommand(job.command);
    launcher.classList.toggle("vt-tool-running", busy);
    launcher.title = busy ? "Running “" + tool.label + "”" : "";
    run.disabled = busy || !activeCommand;
    cancel.hidden = !busy || !job.id;
    cancel.disabled = job?.waitingToCancel || job?.disconnected || false;
    lastResult.hidden = !job || busy && job.command === activeCommand;
    lastResult.textContent = busy ? "View running tool" : "View result";
    if (!job) setStatus("");
    else if (job.disconnected) setStatus("Lost contact with the tool. Retrying…", true);
    else if (job.status === "starting") setStatus("Starting “" + tool.label + "”…");
    else if (job.waitingToCancel || ["cancelling", "canceling"].includes(job.status)) setStatus("Canceling “" + tool.label + "”…");
    else if (busy) setStatus("Running “" + tool.label + "”…");
    else if (["cancelled", "canceled"].includes(job.status)) setStatus("Canceled “" + tool.label + "”.");
    else if (["failed", "error"].includes(job.status) || job.report?.exit_code > 0) setStatus("“" + tool.label + "” finished with errors.", true);
    else setStatus("Finished “" + tool.label + "”.");
    renderReceipt();
  }

  function queuePoll(target, delay) {
    clearTimeout(statusTimer);
    statusTimer = setTimeout(() => pollJob(target), delay);
  }

  async function pollJob(target) {
    if (job !== target || !target.id) return;
    try {
      const result = await request("/api/desktop/tool-job?id=" + encodeURIComponent(target.id));
      if (job !== target) return;
      if (!runningStates.has(result.status) && !doneStates.has(result.status)) {
        throw new Error("Unknown tool status.");
      }
      Object.assign(target, result, { disconnected: false });
      if (doneStates.has(target.status)) target.waitingToCancel = false;
      refreshJob();
      if (isBusy()) queuePoll(target, dialog.open ? 350 : 800);
    } catch (error) {
      if (job !== target) return;
      target.disconnected = true;
      refreshJob();
      queuePoll(target, 1_500);
    }
  }

  async function startJob(command, fields) {
    if (isBusy()) return;
    const values = {};
    try {
      for (const [key, field] of fields) {
        const value = field.read();
        if (value !== undefined) values[key] = value;
      }
    } catch (error) {
      setStatus(message(error), true);
      return;
    }
    const target = { command: command.id, status: "starting" };
    job = target;
    refreshJob();
    try {
      const response = await request("/api/desktop/tool-job", { command: command.id, values });
      if (!response.id) throw new Error("The tool did not return a job ID.");
      Object.assign(target, { id: response.id, status: "queued" });
      refreshJob();
      queuePoll(target, 100);
    } catch (error) {
      target.status = "failed";
      target.error = message(error);
      refreshJob();
    }
  }

  lastResult.addEventListener("click", () => {
    if (!job) return;
    // The selected result must also be visible in the command list.
    if (activeCommand !== job.command) {
      filter.value = "";
      renderList();
      switchTo(job.command);
    }
    if (!isBusy() && receipt.childElementCount) receipt.focus();
  });

  cancel.addEventListener("click", async () => {
    if (!job?.id || !isBusy()) return;
    const target = job;
    target.waitingToCancel = true;
    refreshJob();
    try {
      await request("/api/desktop/tool-cancel", { id: target.id });
    } catch (error) {
      if (job === target) {
        target.waitingToCancel = false;
        refreshJob();
        setStatus(message(error), true);
      }
    }
  });

  async function openTools() {
    if (!dialog.open) {
      showToolList(true);
      dialog.showModal();
    }
    launcher.setAttribute("aria-expanded", "true");
    filter.focus();
    if (!loadCatalog) {
      currentForm.replaceChildren(element("p", "vt-tool-muted", "Loading tools…"));
      loadCatalog = request("/api/desktop/tools");
      try {
        const response = await loadCatalog;
        if (!Array.isArray(response.groups)) throw new Error("The tool catalog did not load.");
        groups = response.groups;
        renderList();
        const first = findCommand("inspect") || groups[0]?.commands[0];
        if (first) switchTo(first.id);
      } catch (error) {
        loadCatalog = null;
        const retry = button("Retry", "vt-tool-secondary");
        retry.addEventListener("click", openTools);
        currentForm.replaceChildren(element("p", "vt-tool-error", message(error)), retry);
      }
    }
    refreshJob();
  }

  filter.addEventListener("input", renderList);
  filter.addEventListener("keydown", event => {
    if (event.key !== "ArrowDown" && event.key !== "Enter") return;
    const first = commandList.querySelector("[data-command]");
    if (first) {
      event.preventDefault();
      if (event.key === "Enter") first.click();
      else first.focus();
    }
  });
  dialog.addEventListener("keydown", event => {
    if (!(event.ctrlKey || event.metaKey)) return;
    const key = event.key.toLowerCase();
    if (key === "s" || key === "o" || key === "e" && event.shiftKey) {
      event.preventDefault();
      event.stopPropagation();
    }
  });
  launcher.addEventListener("click", openTools);
  dialog.addEventListener("close", () => {
    launcher.setAttribute("aria-expanded", "false");
    launcher.focus();
  });
  window.VideoToolsCommandTools = { open: openTools, isBusy };
  refreshJob();
})();
