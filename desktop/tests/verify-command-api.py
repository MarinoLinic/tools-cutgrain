"""Small isolated smoke test for every desktop tool-job command."""

from hashlib import sha256
from pathlib import Path
import json
import os
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw

BASE = Path(sys.argv[1]).resolve(strict=True)
QA = Path(sys.argv[2]).resolve(strict=True)
PROOF = QA / "fixture"
PROOF.mkdir()
OUTPUT = PROOF / "outputs"
OUTPUT.mkdir()
WORK = QA / "job-cache"
DATA = QA / "user-data"
ENGINE = BASE.parent
sys.path.insert(0, str(ENGINE))
from video_tools import engine
from video_tools.model import validate

def dump(name, data):
    path = PROOF / name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return str(path)

def out(name):
    return str(OUTPUT / name)

def ffmpeg(*args):
    subprocess.run([engine.executable("ffmpeg"), "-v", "error", "-nostdin",
                    "-filter_threads", "1", *args], check=True, capture_output=True,
                   creationflags=engine.HIDDEN, timeout=30)

def deadline(duration, description):
    limit = time.monotonic() + duration
    while time.monotonic() < limit:
        yield
        time.sleep(.075)
    raise RuntimeError(f"Timed out: {description}")

source = str(PROOF / "Source – tide shot.mp4")
ffmpeg("-f", "lavfi", "-i", "testsrc2=size=128x72:rate=12:duration=2.75",
       "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2.75",
       "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "-n", source)
sound = str(PROOF / "Soundtrack.wav")
ffmpeg("-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=3",
       "-af", "volume='if(lt(mod(t,0.5),0.18),0.8,0.05)':eval=frame",
       "-n", sound)
artwork = str(PROOF / "Harbor night.png")
plate = Image.new("RGB", (128, 72), (19,42,71))
paint = ImageDraw.Draw(plate)
paint.ellipse((41, 12, 72, 43), fill=(240,193,113))
paint.rectangle((0, 52, 127, 71), fill=(32,96,98))
plate.save(artwork)
mask = str(PROOF / "Focus matte.png")
silhouette = Image.new("L", plate.size)
ImageDraw.Draw(silhouette).ellipse((41, 12, 72, 43), fill=255)
silhouette.save(mask)
subtitles = PROOF / "Captions.srt"
subtitles.write_text("1\n00:00:00,000 --> 00:00:01,000\nFollow the evening tide.\n", encoding="utf-8")
timeline = {
    "version": 1,
    "canvas": {"width": 128, "height": 72, "fps": 12, "fit": "contain"},
    "clips": [
        {"path": Path(source).name, "duration": 1, "transition": {"type": "cut"}, "effects": {"preset": "warm"}},
        {"path": Path(artwork).name, "duration": 1, "transition": {"type": "cut"}},
    ],
    "music": {"path": Path(sound).name, "start": 0, "volume": .45, "loop": False},
}
motion = dump("Landmarks.json", {
    "tracks": {"tide": [{"frame": frame, "point": [frame, frame]} for frame in range(1, 5)]},
    "checks": [{"kind": "step", "track": "tide", "first": 1, "last": 4, "limit": 4}],
})
audio_plan = dump("Audio plan.json", {"segments": [
    {"path": Path(sound).name, "start": 0, "source_start": .1, "duration": .5},
    {"path": Path(sound).name, "start": .65, "source_start": .8, "duration": .4},
], "duration": 1.15})
land = {
    "type": "Feature", "properties": {"ADM0_A3": "SEA"},
    "geometry": {"type": "Polygon", "coordinates": [
        [[169, -11], [-169, -11], [-169, 11], [169, 11], [169, -11]],
    ]},
}
dump("Land.geojson", land)
view = {"lon": 179, "lat": 0, "distance": .55, "pitch": 12, "roll": 4}
map_scene = dump("Synthetic map.json", {
    "title": "Coastal passage", "width": 320, "height": 180, "fps": 8, "duration": 1,
    "base": {"land": "Land.geojson"},
    "layers": [{"id": "reef", "source": "Land.geojson", "feature": "SEA", "color": "#efb45d"}],
    "chapters": [
        {"at": 0, "title": "Departure", "camera": [{"at": 0, **view}]},
        {"at": .5, "title": "Arrival", "camera": [{"at": .5, **view}], "layers": ["reef"], "blend": 0},
    ],
})

started = time.monotonic()
backend_log = QA / "host-stderr.log"
with backend_log.open("wb") as error_log:
    host = subprocess.Popen(
        [sys.executable, "-B", "-X", "utf8", str(BASE / "desktop_runtime/bootstrap.py"),
         "--engine", str(ENGINE), "--web", str(BASE / "desktop_web"), "--work", str(WORK), "--data", str(DATA), "--isolated"],
        stdout=subprocess.PIPE, stderr=error_log, stdin=subprocess.DEVNULL,
        text=True, encoding="utf-8", cwd=BASE, creationflags=engine.HIDDEN,
    )

address = None
receipt = {"commands": {}, "boundary_cases": {}}
def call(route, data=None, *, auth=True, status=200):
    headers = {"Origin": address}
    if auth:
        headers["X-VT-Token"] = token
    payload = None
    if data is not None:
        payload = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(address + route, payload, headers)
    try:
        with urlopen(req, timeout=8) as response:
            assert response.status == status
            return json.load(response)
    except HTTPError as error:
        if error.code == status:
            return json.load(error)
        raise AssertionError(f"{route} returned {error.code}, expected {status}: {error.read().decode()}") from error

def begin(command, values):
    return call("/api/desktop/tool-job", {"command": command, "values": values})["id"]

def command(command_name, values, *, expected="complete", timeout=45):
    start = time.monotonic()
    key = begin(command_name, values)
    for _ in deadline(timeout, command_name):
        result = call("/api/desktop/tool-job?id=" + key)
        if result["status"] in {"complete", "failed", "cancelled"}:
            break
    report = result["report"]
    actual_status = result["status"]
    if actual_status != expected:
        notes = [] if not report else [row.get("error", row.get("status", "")) for row in report.get("results", [])]
        raise AssertionError(f"{command_name}: status {actual_status} instead of {expected}. {notes!r} {result['error']} {result['stderr'][-400:]}")
    rows = report["results"]
    if command_name not in receipt["commands"]:
        receipt["commands"][command_name] = {
            "status": actual_status, "result_statuses": [row.get("status") for row in rows],
            "files": [Path(name).name for row in rows for name in row.get("files", [])],
            "seconds": round(time.monotonic() - start, 3),
        }
        print(f"{command_name}: {actual_status}", flush=True)
    for row in rows:
        for name in row.get("files", []):
            path = Path(name)
            assert path.resolve().is_relative_to(QA), f"{command_name} created a file outside QA"
            assert path.is_file(), f"{command_name} reported a missing file"
    return rows

try:
    line = host.stdout.readline()
    assert line, backend_log.read_text(encoding="utf-8")
    handshake = json.loads(line)
    address = f"http://127.0.0.1:{handshake['port']}"
    token = handshake["token"]
    assert call("/api/desktop/tools", auth=False, status=403)["error"] == "Invalid session"
    receipt["boundary_cases"]["catalog_refuses_missing_token"] = True
    menu = call("/api/desktop/tools")
    catalog = {item["id"] for group in menu["groups"] for item in group["commands"]}
    assert "gui" not in catalog
    assert "error" in call("/api/desktop/tool-job", {"command": "gui", "values": {}}, status=400)
    receipt["boundary_cases"]["gui_cannot_run_as_subprocess_tool"] = True
    command("doctor", {})
    assert command("probe", {"input": source})[0]["media"]["streams"][0]["width"] == 128
    choices, = command("transitions", {})
    assert len(choices["transitions"]) == 43
    effects, = command("effects", {})
    assert len(effects["presets"]) == 15 and len(effects["timed_effects"]) == 13
    recipes, = command("presets", {})
    assert len(recipes["presets"]) == 19
    graphic, = command("graphic", {"preset": "prismatic-ring", "duration": 2, "at": .5, "fps": 12})
    assert graphic["overlays"] and all(Path(item["path"]).is_file() for item in graphic["overlays"])
    timeline["overlays"] = graphic["overlays"]
    project = dump("Current edit.json", timeline)

    command("project", {"inputs": [source, artwork], "output": out("Assembled.json"),
                        "seconds": 1, "transition": "cut", "text": "Harbor at dusk"})
    assert command("validate", {"project": project})[0]["duration"] == 2
    inspection, = command("inspect", {"project": project, "at": ".5"})
    assert inspection["manifest_sha256"] == sha256(Path(project).read_bytes()).hexdigest()
    command("captions", {"subtitles": str(subtitles), "project": project,
                          "style": "storybook-reading", "output": out("Captioned.json")})
    captioned = out("Captioned.json")
    original_captioned = Path(captioned).read_bytes()
    command("frame", {"project": captioned, "at": ".5", "width": 128, "output": out("Scene.png")})
    command("preview", {"project": captioned, "start": ".25", "end": ".75", "width": 128,
                        "output": out("Preview.mp4")})
    command("render", {"project": captioned, "output": out("Full edit.mp4")})
    streams = engine.probe(out("Full edit.mp4"))["streams"]
    assert {stream["codec_type"] for stream in streams} == {"video", "audio"}
    assert int(next(stream for stream in streams if stream["codec_type"] == "video")["nb_frames"]) == 24
    receipt["boundary_cases"]["decoded_full_edit"] = {"video_frames": 24, "audio": True,
                                                     "includes_prismatic_graphic_and_caption": True}
    command("review-media", {"input": out("Full edit.mp4"), "output": out("Encoded review"),
                             "frame": [3, 10, 15], "range": [[".25", ".75"]],
                             "guide_x": [.25, .75], "region": [.1, .1, .4, .4]})
    command("motion-check", {"plan": motion, "output": out("Motion report.json")})
    command("focus-plate", {"input": artwork, "matte": mask, "radius": 4, "output": out("Defocused.png")})

    plan = dump("Edit plan.json", {
        "version": 1, "label": "Resolve caption movement",
        "expected_sha256": sha256(original_captioned).hexdigest(),
        "operations": [{"op": "apply_preset", "target": {"collection": "texts", "index": 1},
                        "preset": "label-exit-right"}],
    })
    dry_run, = command("apply", {"project": captioned, "plan": plan, "in_place": True, "dry_run": True})
    assert Path(captioned).read_bytes() == original_captioned
    applied, = command("apply", {"project": captioned, "plan": plan, "in_place": True})
    revised = Path(captioned).read_bytes()
    assert revised != original_captioned and Path(applied["backup"]).read_bytes() == original_captioned
    command("restore", {"project": captioned, "backup": applied["backup"],
                        "expected_sha256": sha256(revised).hexdigest()})
    restored = validate(json.loads(Path(captioned).read_bytes()), Path(captioned).parent)
    assert restored.pop("_revision")["label"].startswith("Restore ")
    assert restored == validate(json.loads(original_captioned), Path(captioned).parent)
    receipt["boundary_cases"]["dry_run_edit_backup_restore"] = True

    command("map-render", {"scene": map_scene, "at": ".6", "output": out("Map frame.png")})
    command("pack", {"project": captioned, "output": out("Portable edit")})
    command("convert", {"inputs": [source], "output": out("Resized.mp4"), "width": 96, "height": 64,
                        "effect": "warm", "gamma": 1.2, "hue_speed": 5, "start": ".1", "end": ".8"})
    command("audio", {"input": source, "output": out("Voice.wav"), "format": "wav",
                      "start": ".25", "end": ".75", "volume": .75})
    command("audio-cuts", {"plan": audio_plan, "output": out("Sound stem.wav")})
    command("pauses", {"input": source, "output": out("Pause plan.json"), "start": ".1", "end": "1.5"})
    command("rhythm", {"input": sound, "duration": 2, "output": out("Rhythm report.json"),
                       "bpm": 120, "downbeat": 0, "beats_per_bar": 4})
    command("rhythm-audit", {"project": captioned, "encoded": out("Full edit.mp4"),
                             "output": out("Rhythm audit.json")})
    command("thumbnail", {"input": source, "at": ".4", "width": 128, "output": out("Source frame.png")})
    command("matte", {"input": source, "height": 64, "fps": 8, "start": ".1", "end": ".6",
                      "output": out("Person mask.mp4")}, timeout=70)

    target = out("Canceled conversion.mp4")
    key = begin("convert", {"inputs": [source], "output": target, "width": 1920, "height": 1080, "blur": 7})
    for _ in deadline(12, "wait for active conversion"):
        if call("/api/desktop/tool-job?id=" + key)["status"] == "running":
            break
    time.sleep(.2)
    assert call("/api/desktop/tool-cancel", {"id": key})["status"] == "cancelling"
    for _ in deadline(12, "cancel active conversion"):
        result = call("/api/desktop/tool-job?id=" + key)
        if result["status"] in {"complete", "failed", "cancelled"}:
            break
    assert result["status"] == "cancelled" and not Path(target).exists(), result
    assert command("doctor", {})[0]["status"] == "ready"
    default_output, = command("thumbnail", {"input": source, "at": ".25", "width": 128})
    path, = default_output["files"]
    assert Path(path).parent == DATA / "tool-outputs"
    receipt["boundary_cases"]["default_export_uses_desktop_data_output_folder"] = True
    receipt["boundary_cases"]["canceled_running_conversion_and_reopened_job_lane"] = True
    verified, = command("verify", {"input": source, "require_audio": True})
    assert verified["status"] == "verified"
    fragmented = str(PROOF / "Fragmented.mp4")
    ffmpeg("-i", source, "-c", "copy", "-movflags",
           "+frag_keyframe+empty_moov+default_base_moof", "-n", fragmented)
    recovered = out("Recovered.mp4")
    fragment_hash = sha256(Path(fragmented).read_bytes()).digest()
    result, = command("recover", {"input": fragmented, "output": recovered, "require_audio": True})
    assert result["status"] == "saved"
    assert sha256(Path(fragmented).read_bytes()).digest() == fragment_hash
    if "review-delivery" in catalog:
        sys.path.insert(0, str(ENGINE / "tests"))
        from test_delivery_review import DeliveryReviewTests
        delivery_root = QA / "Delivery fixture"
        delivery_root.mkdir()
        plan, _ = DeliveryReviewTests().fixture(delivery_root)
        result, = command("review-delivery", {
            "plan": str(plan), "encoded": str(delivery_root / "movie.mp4"),
            "output": str(delivery_root / "Checked delivery.json"),
        })
        assert result["status"] == "passed" and result["decoded_frames"] == 30
    assert catalog == set(receipt["commands"]), sorted(catalog - set(receipt["commands"]))
    receipt["covered_commands"] = len(catalog)
finally:
    if address is not None:
        try:
            assert call("/api/shutdown", {})["closed"]
        except Exception as error:
            print(f"Shutdown error: {error}", file=sys.stderr)
    try:
        host.wait(timeout=15)
    except subprocess.TimeoutExpired:
        host.terminate()
        host.wait(timeout=6)
    receipt["owned_host_exit_code"] = host.returncode
    receipt["seconds"] = round(time.monotonic() - started, 3)
    (QA / "command-api-verification.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
