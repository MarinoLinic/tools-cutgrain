"""Loopback-only GUI. Shared engine, one owned cancellable job, no telemetry."""
import copy
import hmac
import json
import mimetypes
import os
import re
import secrets
import subprocess
import threading
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from . import engine, __version__
from .cli import read_project, save_project
from .model import TRANSITIONS, SIZES, FORMATS, AUDIO_PRESETS, validate, duration
from .effects import PRESETS
from .graphic_presets import GRAPHIC_PRESETS, stock_graphic
from .impact_transitions import IMPACT_DEFAULTS
from .timed_effects import TIMED_EFFECTS
from .bundle import save_bundle
from . import rust_core
from .templates import EFFECT_TEMPLATES

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
MEDIA_PROBE_WORKERS = 4


class State:
    def __init__(self, initial_project=None):
        self.token = secrets.token_urlsafe(32)
        self.initial_project = str(initial_project) if initial_project else None
        self.files = {}
        self.jobs = {}
        self.lock = threading.Lock()
        self.probe_slots = threading.BoundedSemaphore(MEDIA_PROBE_WORKERS)

    def register(self, path):
        p = Path(path).resolve()
        if not p.is_file():
            raise ValueError(f"File not found: {p}")
        with self.lock:
            for key, value in self.files.items():
                if value == p:
                    return key
            key = uuid.uuid4().hex
            self.files[key] = p
        return key

    def item(self, path):
        with self.probe_slots:
            info = engine.probe(path)
        stream = next((s for s in info["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
        return {"id": self.register(path), "path": str(Path(path).resolve()), "name": Path(path).name,
                "duration": engine.media_duration(info), "image": Path(path).suffix.lower() in engine.IMAGE_EXTENSIONS,
                "video": bool(stream), "width": stream.get("width") if stream else None,
                "height": stream.get("height") if stream else None,
                "audio": any(s["codec_type"] == "audio" for s in info["streams"])}

    def job(self, data):
        with self.lock:
            if any(j["status"] in ("queued", "running") for j in self.jobs.values()):
                raise ValueError("Another export is running. Wait or cancel it first.")
            if len(self.jobs) >= 100:
                raise ValueError("Restart the GUI after 100 jobs to clear in-memory history")
            key = uuid.uuid4().hex
            event = threading.Event()
            self.jobs[key] = {"id": key, "status": "queued", "progress": 0, "phase": "Preparing",
                              "message": "", "cancel": event, "result": None, "error": ""}
        def update(e):
            with self.lock:
                self.jobs[key].update(e)
        def work():
            with self.lock:
                self.jobs[key]["status"] = "running"
            runner = engine.Runner(update, event)
            try:
                kind = data.get("kind", "render")
                if kind == "render":
                    raw = data["project"]
                    if data.get("preview"):
                        raw = copy.deepcopy(raw)
                        canvas = raw["canvas"]
                        scale = 360 / max(canvas["width"], canvas["height"])
                        canvas["width"] = max(64, round(canvas["width"] * scale / 2) * 2)
                        canvas["height"] = max(64, round(canvas["height"] * scale / 2) * 2)
                        for t in raw.get("texts", []):
                            t["size"] = max(8, t.get("size", 30) * scale)
                        output = runner.work / "preview-output.mp4"
                    else:
                        output = data.get("output") or ROOT / "exports" / ("video-" + key[:8] + ".mp4")
                    result = engine.render(raw, output, overwrite=data.get("overwrite", False), runner=runner,
                                           quality=26 if data.get("preview") else int(data.get("quality", 20)),
                                           codec=data.get("codec", "h264"))
                elif kind == "preview":
                    from .review import review_project
                    result = review_project(data["project"], runner.work / "range-preview.mp4",
                                            start=data.get("start"), end=data.get("end"),
                                            marker=data.get("marker"), width=360, runner=runner)
                elif kind == "convert":
                    options = data.get("options", {})
                    allowed = {"start", "end", "width", "height", "fps", "fit", "speed", "volume", "mute", "codec", "quality", "effects"}
                    if set(options) - allowed:
                        raise ValueError("Unknown conversion option")
                    result = engine.convert(data["source"], data["output"], runner=runner,
                                            overwrite=data.get("overwrite", False), **options)
                elif kind == "audio":
                    result = engine.audio(data["source"], data["output"], start=float(data.get("start", 0)),
                                          end=data.get("end"), runner=runner, overwrite=data.get("overwrite", False))
                elif kind == "pauses":
                    from .editing import pauses
                    result = pauses(data["source"],data.get("threshold",-38),data.get("minimum",.45),
                                    data.get("padding",.12),runner,data.get("start",0),data.get("end"))
                    plan = runner.work / "pauses.json"
                    plan.write_text(json.dumps(result,indent=2),encoding="utf-8")
                    result.update(files=[str(plan)],bytes=plan.stat().st_size)
                elif kind == "rhythm":
                    from .rhythm import analyze
                    with self.lock:
                        source = self.files.get(data.get("source_id"))
                    if source is None:
                        raise ValueError("Import a soundtrack before analyzing rhythm")
                    result = analyze(source, start=data.get("start", 0), end=data.get("end"),
                                     offset=data.get("offset", 0), duration=data.get("duration"),
                                     fps=data.get("fps", 30), loop=data.get("loop", False),
                                     sensitivity=data.get("sensitivity", .5), grid=data.get("grid"),
                                     audition=True, runner=runner)
                elif kind == "rhythm-frames":
                    from .rhythm_audit import audit
                    from .rhythm_frames import check_encoded

                    source_id = data.get("source_id")
                    with self.lock:
                        source = self.files.get(source_id)
                    if source is None:
                        raise ValueError("Choose a registered video export before checking its frames")
                    report = check_encoded(source, audit(data["project"]), runner=runner)
                    report_path = runner.work / "decoded-cut-check.json"
                    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                    result = dict(report=report, source_id=source_id, files=[str(report_path)], bytes=report_path.stat().st_size)
                elif kind == "matte":
                    from .matting import matte
                    result = matte(data["source"],runner.work / "mask-output.mp4",
                                   ROOT / ".local/models/rvm_mobilenetv3_fp32.onnx",
                                   start=data.get("start",0),end=data.get("end"),runner=runner)
                else:
                    raise ValueError("Unknown job kind")
                result["id"] = self.register(result["files"][0])
                with self.lock:
                    self.jobs[key].update(status="complete", progress=1, phase="Complete", result=result)
            except engine.Cancelled as e:
                with self.lock:
                    self.jobs[key].update(status="cancelled", error=str(e), phase="Cancelled")
            except Exception as e:
                with self.lock:
                    self.jobs[key].update(status="failed", error=str(e), phase="Failed")
        threading.Thread(target=work, daemon=True).start()
        return {"id": key}

    def snapshot(self, key):
        with self.lock:
            j = self.jobs.get(key)
            if not j:
                raise ValueError("Job not found")
            return {k: v for k, v in j.items() if k != "cancel"}


def picker(kind):
    # Isolate Tk in its own main thread/process; never run Tk on HTTP threads.
    script = ROOT / "scripts/pick.py"
    result = subprocess.run([os.sys.executable, "-X", "utf8", str(script), kind], capture_output=True,
                            text=True, encoding="utf-8", creationflags=engine.HIDDEN)
    if result.returncode:
        raise ValueError("File chooser could not open. Paste local paths instead.")
    return json.loads(result.stdout)


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Tokens and local filenames must not appear in access logs.

        def headers_base(self):
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'")

        def json(self, data, status=200):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.headers_base()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def authorized(self, query):
            host = f"127.0.0.1:{self.server.server_port}"
            token = self.headers.get("X-VT-Token", "") or query.get("token", [""])[0]
            origin = self.headers.get("Origin")
            return (self.headers.get("Host") == host and hmac.compare_digest(token, state.token) and
                    (not origin or origin == "http://" + host))

        def do_GET(self):
            route = urlparse(self.path)
            query = parse_qs(route.query)
            if route.path in ("/", "/app.js", "/style.css"):
                if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                    return self.json({"error": "Invalid host"}, 403)
                name = "index.html" if route.path == "/" else route.path[1:]
                body = (WEB / name).read_bytes()
                self.send_response(200)
                self.headers_base()
                self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if not self.authorized(query):
                return self.json({"error": "Invalid session"}, 403)
            try:
                if route.path == "/api/config":
                    return self.json({"transitions": TRANSITIONS, "transition_defaults": IMPACT_DEFAULTS,
                                      "graphic_presets": GRAPHIC_PRESETS, "effects": PRESETS, "audio_presets": AUDIO_PRESETS,
                                      "timed_effects": TIMED_EFFECTS, "effect_templates": EFFECT_TEMPLATES,
                                      "shared_edits": rust_core.available(),
                                      "sizes": SIZES, "formats": FORMATS,
                                      "initial_project": state.initial_project,
                                      "example_available": (ROOT / "projects/halloween-candy/project.json").is_file(),
                                      "projects": str(ROOT / "projects"), "exports": str(ROOT / "projects/untitled/exports"), "version": __version__})
                if route.path == "/api/job":
                    return self.json(state.snapshot(query.get("id", [""])[0]))
                if route.path == "/media":
                    key = query.get("id", [""])[0]
                    p = state.files.get(key)
                    if not p:
                        return self.json({"error": "Media not found"}, 404)
                    size = p.stat().st_size
                    start, end = 0, size - 1
                    range_header = self.headers.get("Range")
                    if range_header:
                        m = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header)
                        if not m or not any(m.groups()):
                            return self.json({"error": "Invalid range"}, 416)
                        if m[1]:
                            start = int(m[1])
                            end = min(end, int(m[2])) if m[2] else end
                        else:
                            start = max(0, size - int(m[2]))
                        if start > end or start >= size:
                            return self.json({"error": "Range outside file"}, 416)
                    self.send_response(206 if range_header else 200)
                    self.headers_base()
                    self.send_header("Content-Type", mimetypes.guess_type(p.name)[0] or "application/octet-stream")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(end - start + 1))
                    if range_header:
                        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    if query.get("download"):
                        from urllib.parse import quote
                        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(p.name))
                    self.end_headers()
                    with p.open("rb") as f:
                        f.seek(start)
                        left = end - start + 1
                        while left:
                            chunk = f.read(min(left, 256 * 1024))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            left -= len(chunk)
                    return
                self.json({"error": "Not found"}, 404)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            except Exception as e:
                self.json({"error": str(e)}, 400)

        def do_POST(self):
            route = urlparse(self.path)
            if not self.authorized(parse_qs(route.query)):
                return self.json({"error": "Invalid session"}, 403)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 4 * 1024 * 1024:
                    raise ValueError("Request must be between 1 byte and 4 MB; select large media by local path")
                data = json.loads(self.rfile.read(size).decode("utf-8"))
                if route.path == "/api/import":
                    paths = data.get("paths", [])
                    if not isinstance(paths, list) or not 1 <= len(paths) <= 128:
                        raise ValueError("Choose 1 to 128 local files")
                    return self.json({"items": [state.item(path) for path in paths]})
                if route.path == "/api/pick":
                    kind = data.get("kind", "media")
                    if kind not in ("media", "audio", "sound", "project", "folder"):
                        raise ValueError("Invalid chooser kind")
                    return self.json({"paths": picker(kind)})
                if route.path == "/api/load":
                    path = data["path"]
                    raw, base = read_project(path)
                    p = validate(raw, base)
                    records = p["clips"] + p["overlays"] + p["audio_tracks"]
                    if p.get("music"):
                        records.append(p["music"])
                    # A montage can reuse one source many times. Probe each
                    # distinct file once per open, and refresh it on every open.
                    sources = dict.fromkeys(record["path"] for record in records)
                    with ThreadPoolExecutor(max_workers=MEDIA_PROBE_WORKERS) as probes:
                        items = dict(zip(sources, probes.map(state.item, sources)))
                    return self.json({"project": p, "items": [items[c["path"]] for c in p["clips"]],
                                      "overlays": [items[o["path"]] for o in p["overlays"]],
                                      "audio_tracks": [items[a["path"]] for a in p["audio_tracks"]],
                                      "music": items[p["music"]["path"]] if p.get("music") else None,
                                      "path": str(Path(path).resolve())})
                if route.path == "/api/captions":
                    from .editing import captions
                    return self.json({"texts": captions(data["text"],data.get("size",34),
                                                        style=data.get("style"),canvas_width=data.get("canvas_width"))})
                if route.path == "/api/save-bundle":
                    return self.json(save_bundle(data["project"], data["folder"], overwrite=data.get("overwrite", False)))
                if route.path == "/api/save":
                    return self.json(save_project(data["project"], data["path"], data.get("overwrite", False)))
                if route.path == "/api/validate":
                    p = validate(data["project"])
                    return self.json({"duration": duration(p), "project": p})
                if route.path == "/api/edit-draft":
                    operation = data["operation"]
                    if not isinstance(operation, dict) or operation.get("op") not in ("roll_cut", "set_effects"):
                        raise ValueError("Choose a supported timeline or effect edit")
                    raw = data["project"]
                    if operation["op"] == "roll_cut":
                        with state.lock:
                            registered = set(state.files.values())
                        if any(Path(clip["path"]).resolve() not in registered for clip in raw["clips"]):
                            raise ValueError("Open or import the clip media before rolling a cut")
                    with state.probe_slots:
                        result = rust_core.call("edit_project", project=raw,
                                                plan={"operations": [operation]}, base=str(Path.cwd()))
                    if rust_core.legacy_needed(result):
                        raise ValueError("Install the Cutgrain Rust core to use shared edits")
                    return self.json(result)
                if route.path == "/api/clip-motion":
                    from .recipes import apply_recipe

                    name = data.get("recipe")
                    if name not in ("beat-punch-in", "beat-punch-out", "zoom-into-cut"):
                        raise ValueError("Choose a clip motion preset")
                    clip = {"duration": data.get("duration")}
                    options = {"fps": data.get("fps")} if name == "zoom-into-cut" else {}
                    result = apply_recipe(clip, "clips", name, options)
                    return self.json({"keyframes": result["keyframes"]})
                if route.path == "/api/rhythm-audit":
                    from .rhythm import MAX_DURATION
                    from .rhythm_audit import audit

                    p = validate(data["project"])
                    key = data.get("analysis_id")
                    with state.lock:
                        analysis = next((j["result"] for j in state.jobs.values() if j["status"] == "complete"
                                         and (j["result"] or {}).get("id") == key
                                         and "hierarchy" in j["result"]), None)
                    music = p.get("music")
                    if (analysis is None or music is None or analysis["source"] != music["path"]
                            or analysis["start"] != music["start"] or analysis["loop"] != music["loop"]
                            or analysis["grid"] != p.get("rhythm_grid")
                            or abs(analysis["duration"] - min(MAX_DURATION, duration(p))) > 1e-6):
                        raise ValueError("Analyze the current soundtrack before evaluating cuts")
                    return self.json(audit(p, analysis))
                if route.path == "/api/graphic-preset":
                    overlays = stock_graphic(data.get("preset"), at=data.get("at"),
                                             duration=data.get("duration"), fps=data.get("fps", 30))
                    return self.json({"overlays": overlays, "items": [state.item(x["path"]) for x in overlays]})
                if route.path == "/api/start":
                    return self.json(state.job(data))
                if route.path == "/api/cancel":
                    with state.lock:
                        j = state.jobs.get(data["id"])
                        if j:
                            j["cancel"].set()
                    return self.json({"cancelled": bool(j)})
                if route.path == "/api/example":
                    return self.json({"path": str(ROOT / "projects/halloween-candy/project.json")})
                if route.path == "/api/shutdown":
                    with state.lock:
                        for j in state.jobs.values():
                            j["cancel"].set()
                    self.json({"closed": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return
                self.json({"error": "Not found"}, 404)
            except Exception as e:
                self.json({"error": str(e)}, 400)
    return Handler


def serve(port=0, open_browser=True, initial_project=None):
    state = State(initial_project)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_port}/#{state.token}"
    print(f"Cutgrain: {url}", file=os.sys.stderr, flush=True)
    print("Files stay local. Close the server with Quit in the app or Ctrl+C here.", file=os.sys.stderr, flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for j in state.jobs.values():
            j["cancel"].set()
        server.server_close()
