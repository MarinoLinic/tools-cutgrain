"""Run a private copy of the full Cutgrain editor inside the Rust desktop window."""
import argparse
import copy
from http.server import ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse
import uuid


class ToolJobs:
    """One tool command at a time, sharing the editor's FFmpeg job budget."""
    def __init__(self, state, renderer, catalog, work, output):
        self.state = state
        self.renderer = renderer
        self.catalog = catalog
        self.work = work
        self.output = output
        self.items = {}
        self.closing = False

    def start(self, data):
        args = self.catalog.argv(data)
        with self.state.lock:
            if self.closing:
                raise ValueError("Cutgrain is closing.")
            if self.busy() or any(job["status"] in ("queued", "running") for job in self.state.jobs.values()):
                raise ValueError("A render or tool is running. Finish or cancel it first.")
            if len(self.items) >= 30:
                for key in list(self.items)[:-10]:
                    self.items.pop(key)
            key = uuid.uuid4().hex
            self.items[key] = {"id": key, "status": "queued", "error": "", "stderr": "",
                               "report": None, "event": threading.Event()}
        try:
            threading.Thread(target=self.run, args=(key, args), daemon=True).start()
        except Exception:
            with self.state.lock:
                self.items.pop(key, None)
            raise
        return {"id": key}

    def busy(self):
        return any(item["status"] in ("queued", "running") for item in self.items.values())

    def update(self, key, **values):
        with self.state.lock:
            self.items[key].update(values)

    def tail(self, path, limit=32000):
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - limit))
            return stream.read(limit).decode("utf-8", "replace")

    def run(self, key, args):
        job = self.items[key]
        event = job["event"]
        command_dir = self.work / "tool-commands" / key
        stdout = command_dir / "report.json"
        stderr = command_dir / "progress.log"
        proc = None
        try:
            self.update(key, status="running")
            command_dir.mkdir(parents=True)
            if event.is_set():
                self.update(key, status="cancelled")
                return
            root = self.renderer.ROOT
            native = root / ".local/rust/vt.exe"
            env = os.environ.copy()
            if native.is_file() and env.get("VT_RUST_CORE_DISABLE") != "1":
                argv = [str(native), *args]
                env.update(VT_COMPAT_ROOT=str(root), VT_COMPAT_PYTHON=sys.executable)
            else:
                argv = [sys.executable, "-B", "-X", "utf8", str(root / "vt.py"), *args]
            with stdout.open("wb") as out, stderr.open("wb") as err:
                proc = subprocess.Popen(
                    argv, cwd=self.output, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                    creationflags=self.renderer.engine.HIDDEN, env=env,
                )
                while proc.poll() is None:
                    if event.wait(.12):
                        self.renderer.engine.terminate_owned(proc)
                        break
            diagnostics = self.tail(stderr)
            if event.is_set():
                self.update(key, status="cancelled", stderr=diagnostics)
                return
            report = None
            if stdout.stat().st_size <= 16 * 1024 * 1024:
                try:
                    report = json.loads(stdout.read_text(encoding="utf-8"))
                except (UnicodeError, ValueError):
                    report = {"output": self.tail(stdout)}
            else:
                report = {"report_file": str(stdout), "message": "The full output is available in this report file."}
            status = "complete" if proc.returncode == 0 else "failed"
            if proc.returncode == 130:
                status = "cancelled"
            error = "" if status != "failed" else f"Cutgrain exited with status {proc.returncode}."
            self.update(key, status=status, report=report, error=error, stderr=diagnostics)
        except Exception as error:
            message = str(error)
            try:
                if proc is not None and proc.poll() is None:
                    self.renderer.engine.terminate_owned(proc)
            except Exception as cleanup_error:
                message += f" Cleanup failed: {cleanup_error}"
            finally:
                self.update(key, status="failed", error=message)

    def status(self, key):
        with self.state.lock:
            item = self.items.get(key)
            if item is None:
                raise ValueError("Tool job not found")
            return {k: v for k, v in item.items() if k != "event"}

    def cancel(self, key):
        with self.state.lock:
            if key not in self.items:
                raise ValueError("Tool job not found")
            self.items[key]["event"].set()
        return {"status": "cancelling"}

    def close(self):
        with self.state.lock:
            self.closing = True
            for item in self.items.values():
                item["event"].set()


def shell_handler(state, renderer, tool_jobs, command_catalog, recipes, caption_styles, model, web, projects, baseline_ui, data):
    if __package__:
        from .project_media import read_bin, write_bin
    else:
        from project_media import read_bin, write_bin

    media_bins = data / "project-media"
    inherited = renderer.make_handler(state)
    extra_files = {
        "/desktop.css": "desktop.css", "/desktop.js": "desktop.js",
        "/editor-retention.js": "editor-retention.js", "/recipe.js": "recipe.js",
        "/command-tools.css": "command-tools.css", "/command-tools.js": "command-tools.js",
        "/workbench.css": "workbench.css", "/workbench.js": "workbench.js",
        "/source-monitor.js": "source-monitor.js", "/timeline-edits.js": "timeline-edits.js",
        "/layer-edits.js": "layer-edits.js",
        "/live-layers.js": "live-layers.js",
        "/timeline-workbench.css": "timeline-workbench.css", "/timeline-workbench.js": "timeline-workbench.js",
    }
    injections = (
        '<link rel="stylesheet" href="/desktop.css">'
        '<link rel="stylesheet" href="/command-tools.css">'
        '<script src="/desktop.js" defer></script>'
        '<script src="/editor-retention.js" defer></script>'
        '<script src="/recipe.js" defer></script>'
        '<script src="/command-tools.js" defer></script>'
        '<link rel="stylesheet" href="/workbench.css">'
        '<link rel="stylesheet" href="/timeline-workbench.css">'
        '<script src="/timeline-edits.js" defer></script>'
        '<script src="/layer-edits.js" defer></script>'
        '<script src="/live-layers.js" defer></script>'
        '<script src="/workbench.js" defer></script>'
        '<script src="/source-monitor.js" defer></script>'
        '<script src="/timeline-workbench.js" defer></script>'
    )

    class DesktopHandler(inherited):
        def json(self, payload, status=200):
            if status == 200 and urlparse(self.path).path == "/api/config":
                payload = {**payload, "projects": str(projects),
                           "exports": str(projects / "untitled/exports")}
            return super().json(payload, status)

        def do_GET(self):
            route = urlparse(self.path)
            query = parse_qs(route.query)
            if (route.path == "/" and not baseline_ui) or route.path in extra_files:
                if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                    return self.json({"error": "Invalid host"}, 403)
                if route.path == "/":
                    body = (renderer.WEB / "index.html").read_text(encoding="utf-8")
                    body = body.replace("</head>", injections + "</head>", 1).encode("utf-8")
                    kind = "text/html"
                else:
                    name = extra_files[route.path]
                    body = (web / name).read_bytes()
                    kind = mimetypes.guess_type(name)[0] or "text/plain"
                self.send_response(200)
                self.headers_base()
                self.send_header("Content-Type", f"{kind}; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if not route.path.startswith("/api/desktop/"):
                return super().do_GET()
            if not self.authorized(query):
                return self.json({"error": "Invalid session"}, 403)
            try:
                if route.path == "/api/desktop/tools":
                    return self.json(command_catalog.catalog())
                if route.path == "/api/desktop/tool-job":
                    return self.json(tool_jobs.status(query.get("id", [""])[0]))
                if route.path == "/api/desktop/motion":
                    return self.json({"recipes": recipes.RECIPES})
                return self.json({"error": "Not found"}, 404)
            except Exception as error:
                return self.json({"error": str(error)}, 400)

        def do_POST(self):
            route = urlparse(self.path)
            if not route.path.startswith("/api/desktop/"):
                return super().do_POST()
            if not self.authorized(parse_qs(route.query)):
                return self.json({"error": "Invalid session"}, 403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8 * 1024 * 1024:
                    raise ValueError("Choose a request between 1 byte and 8 MiB")
                data = json.loads(self.rfile.read(size))
                if route.path == "/api/desktop/media-bin":
                    project = data["project"]
                    if "entries" not in data:
                        return self.json({"entries": read_bin(media_bins, project)})
                    with state.lock:
                        registered = set(state.files.values())
                    write_bin(media_bins, project, data["entries"], registered)
                    return self.json({"saved": True})
                if route.path == "/api/desktop/tool-job":
                    return self.json(tool_jobs.start(data))
                if route.path == "/api/desktop/tool-cancel":
                    return self.json(tool_jobs.cancel(data["id"]))
                if route.path == "/api/desktop/motion":
                    collection, index = data["collection"], data["index"]
                    if collection not in ("clips", "texts", "overlays"):
                        raise ValueError("Choose a clip, caption, or overlay")
                    project = data["project"]
                    if type(index) is not int or not 0 <= index < len(project.get(collection, [])):
                        raise ValueError("Choose a layer to apply the motion preset")
                    options = dict(data.get("options", {}))
                    if data["name"] == "zoom-into-cut":
                        options["fps"] = project["canvas"]["fps"]
                    candidate = copy.deepcopy(project)
                    layer = recipes.apply_recipe(project[collection][index], collection, data["name"], options)
                    candidate[collection][index] = layer
                    model.validate(candidate)
                    return self.json({"layer": layer})
                if route.path == "/api/desktop/caption-style":
                    candidate = copy.deepcopy(data["project"])
                    width = candidate["canvas"]["width"]
                    styles = []
                    for index in data["indices"]:
                        if type(index) is not int or not 0 <= index < len(candidate["texts"]):
                            raise ValueError("Choose a caption to style")
                        caption = candidate["texts"][index]
                        style = caption_styles.caption_defaults(data["name"], width, caption["end"] - caption["start"])
                        caption.update(style)
                        styles.append(style)
                    model.validate(candidate)
                    return self.json({"styles": styles})
                return self.json({"error": "Not found"}, 404)
            except Exception as error:
                return self.json({"error": str(error)}, 400)

    return DesktopHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--web", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--baseline-ui", action="store_true")
    parser.add_argument("--isolated", action="store_true")
    parser.add_argument("--desktop-handshake", action="store_true")
    parser.add_argument("--project", type=Path)
    args = parser.parse_args()
    args.work.mkdir(exist_ok=True, parents=True)
    data = args.data.resolve() if args.data else args.work.resolve() / "data"
    projects = (data if args.isolated else args.engine.resolve()) / "projects"
    (projects / "untitled/exports").mkdir(exist_ok=True, parents=True)
    output = data / "tool-outputs"
    output.mkdir(exist_ok=True, parents=True)
    os.environ["VT_WORK_DIR"] = str(args.work.resolve())
    os.environ["TEMP"] = str(args.work.resolve())
    os.environ["TMP"] = str(args.work.resolve())
    sys.path.insert(0, str(args.engine.resolve()))
    from video_tools import server as renderer, caption_styles, model, recipes
    import command_tools

    project = args.project.resolve(strict=True) if args.project else None
    state = renderer.State(project)
    state.lock = threading.RLock()
    tools = ToolJobs(state, renderer, command_tools, args.work.resolve(), output)
    upstream_job = state.job

    def editor_job(data):
        with state.lock:
            if tools.closing:
                raise ValueError("Cutgrain is closing.")
            if tools.busy():
                raise ValueError("A tool is running. Finish or cancel it first.")
            existing_jobs = set(state.jobs)
            try:
                return upstream_job(data)
            except Exception:
                for key in state.jobs.keys() - existing_jobs:
                    if state.jobs[key]["status"] == "queued":
                        state.jobs.pop(key)
                raise

    state.job = editor_job
    handler = shell_handler(state, renderer, tools, command_tools, recipes, caption_styles, model,
                            args.web.resolve(), projects, args.baseline_ui, data)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        server.daemon_threads = True
        print(json.dumps({"pid": os.getpid(), "port": server.server_port, "token": state.token}), flush=True)
        if args.desktop_handshake and sys.stdin.readline(32).strip() != "attached":
            return
        try:
            server.serve_forever()
        finally:
            tools.close()
            for item in state.jobs.values():
                item["cancel"].set()
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                with state.lock:
                    busy = tools.busy() or any(item["status"] in ("queued", "running") for item in state.jobs.values())
                if not busy:
                    break
                time.sleep(.1)


if __name__ == "__main__":
    main()
