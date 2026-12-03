import argparse
import json
import math
import signal
import subprocess
import sys
import threading
from pathlib import Path
from . import __version__
from . import engine
from .model import FORMATS, SIZES, TRANSITIONS, project_from_files, validate, duration
from .impact_transitions import IMPACT_DEFAULTS
from .effects import PRESETS
from .bundle import save_bundle, default_output


def seconds(value):
    try:
        chunks = value.split(":")
        if len(chunks) > 3:
            raise ValueError()
        v = sum(float(n) * 60 ** i for i, n in enumerate(reversed(chunks)))
        if not math.isfinite(v) or v < 0:
            raise ValueError()
        return v
    except (ValueError, AttributeError):
        raise argparse.ArgumentTypeError("Use nonnegative seconds, MM:SS or HH:MM:SS") from None


def bounded(low, high, integer=False):
    def parse(value):
        try:
            n = float(value)
            if not math.isfinite(n) or not low <= n <= high or integer and not n.is_integer():
                raise ValueError()
            return int(n) if integer else n
        except ValueError:
            raise argparse.ArgumentTypeError(f"Expected {'integer' if integer else 'number'} between {low} and {high}") from None
    return parse


def common(parser, output=True):
    if output:
        parser.add_argument("-o", "--output", help="Output file or folder; default is caller's current folder")
        parser.add_argument("--overwrite", action="store_true", help="Replace output, preserving previous file as a backup")
    parser.add_argument("--print-json", action="store_true", help="One result object on stdout; progress goes to stderr")


def parser():
    root = argparse.ArgumentParser(prog="vt", description="Local video conversion and simple editing, for people and AI.")
    root.add_argument("--version", action="version", version=f"Cutgrain {__version__}")
    sub = root.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor", help="Check FFmpeg, FFprobe, fonts and runtime")
    common(doctor, False)
    probe = sub.add_parser("probe", help="Inspect local media; ffprobe streams and metadata")
    probe.add_argument("input")
    common(probe, False)
    verify = sub.add_parser("verify", help="Strictly decode every video and audio track in a finished file")
    verify.add_argument("input")
    verify.add_argument("--require-audio", action="store_true", help="Fail if the recording has no audio track")
    common(verify, False)
    recover = sub.add_parser("recover", help="Recover complete fragmented-MP4 units to a new verified file")
    recover.add_argument("input", help="Stopped or interrupted fragmented MP4; original stays in place")
    recover.add_argument("-o", "--output", required=True, help="New MP4 destination; existing files fail")
    recover.add_argument("--require-audio", action="store_true", help="Fail if the recovered recording has no audio")
    common(recover, False)
    trans = sub.add_parser("transitions", help="List supported transition names")
    common(trans, False)
    fx = sub.add_parser("effects", help="List effect presets and adjustment ranges")
    common(fx, False)
    recipes = sub.add_parser("presets", help="List named motion recipes and their timing anchors")
    common(recipes, False)
    graphic = sub.add_parser("graphic", help="Expand a stock effect into timed overlay objects")
    from .graphic_presets import GRAPHIC_PRESETS
    graphic.add_argument("preset", choices=GRAPHIC_PRESETS)
    graphic.add_argument("--duration", type=seconds, required=True, help="Full output timeline duration")
    graphic.add_argument("--at", type=seconds, help="Output time of the accent or start of the letterbox opening")
    graphic.add_argument("--fps", type=bounded(1, 60), default=30)
    common(graphic, False)
    atlas = sub.add_parser("map-render", help="Render an offline globe recipe to MP4 or inspect a PNG frame")
    atlas.add_argument("scene")
    common(atlas)
    atlas.add_argument("--at", type=seconds, help="Render one PNG at this time")
    atlas.add_argument("--start", type=seconds, help="Start an MP4 range at this time")
    atlas.add_argument("--end", type=seconds, help="End an MP4 range at this time")
    atlas.add_argument("--width", type=bounded(320, 1920, True), help="Override output width for review")
    atlas.add_argument("--audio", help="Use an existing audio track timed from scene zero")
    atlas.add_argument("--quality", type=bounded(0, 40, True), default=21)
    for name, help_text in (("frame", "Render one composed project frame as PNG"),
                            ("preview", "Render a composed timeline range as a small MP4")):
        review = sub.add_parser(name, help=help_text)
        review.add_argument("project")
        common(review)
        review.add_argument("--width", type=bounded(64, 3840, True), default=640)
        review.add_argument("--dry-run", action="store_true")
        if name == "frame":
            review.add_argument("--at", type=seconds, required=True)
        else:
            location = review.add_mutually_exclusive_group(required=True)
            location.add_argument("--start", type=seconds, help="Start time; requires --end")
            location.add_argument("--marker", type=int, help="One-based marker index from vt inspect")
            review.add_argument("--end", type=seconds)
    media_review = sub.add_parser("review-media", help="Sample finished video frames and prepare narrated comparisons")
    media_review.add_argument("input", help="Current encoded video")
    media_review.add_argument("-o", "--output", required=True, help="New folder for contact sheets and review clips")
    media_review.add_argument("--against", help="Earlier video, shown on the left")
    media_review.add_argument("--at", action="append", type=seconds, default=[], help="Sample at a time, repeatable")
    media_review.add_argument("--frame", action="append", type=int, default=[], help="Exact one-based frame, repeatable")
    media_review.add_argument("--cut-frame", action="append", type=int, default=[],
                              help="First frame after a cut; sample two frames on each side")
    media_review.add_argument("--interval", type=seconds, help="Sample across the video at this interval")
    media_review.add_argument("--range", nargs=2, metavar=("START","END"), type=seconds, action="append",
                              default=[], help="Create a sounded motion excerpt, repeatable")
    media_review.add_argument("--width", type=bounded(96,768,integer=True), default=360,
                              help="Width in pixels of each picture")
    media_review.add_argument("--guide-x", action="append", type=bounded(0,1), default=[],
                              help="Vertical guide on stills at a fraction of picture width")
    media_review.add_argument("--guide-y", action="append", type=bounded(0,1), default=[],
                              help="Horizontal guide on stills at a fraction of picture height")
    media_review.add_argument("--region", nargs=4, type=bounded(0,1), metavar=("X","Y","WIDTH","HEIGHT"),
                              help="Mark a normalized region and measure its luminance before drawing guides")
    common(media_review, output=False)
    delivery = sub.add_parser("review-delivery", help="Check decoded frame count and narrated export audio alignment")
    delivery.add_argument("plan", help="JSON expected clock, aligned voice stem, and review windows")
    delivery.add_argument("--encoded", required=True, help="Finished video with mixed audio")
    delivery.add_argument("-o", "--output", help="New JSON evidence report")
    common(delivery, output=False)
    motion_check = sub.add_parser("motion-check", help="Check authored motion and contact tracks frame by frame")
    motion_check.add_argument("plan", help="JSON with named landmark tracks and expected behavior")
    motion_check.add_argument("-o", "--output", help="Write the inspection report to a new JSON file")
    common(motion_check, output=False)
    focus_plate = sub.add_parser("focus-plate", help="Defocus a still by a registered foreground matte or softness map")
    focus_plate.add_argument("input", help="Source artwork or still")
    focus_mask = focus_plate.add_mutually_exclusive_group(required=True)
    focus_mask.add_argument("--matte", help="White keeps a foreground object sharp; black marks the background")
    focus_mask.add_argument("--softness", help="Black stays sharp; white applies the full blur radius")
    focus_plate.add_argument("--radius", type=bounded(0,80), required=True, help="Blur radius in source pixels")
    focus_plate.add_argument("-o", "--output", required=True, help="New PNG")
    common(focus_plate, output=False)
    edit = sub.add_parser("apply", help="Validate and apply one guarded multi-operation edit plan")
    edit.add_argument("project")
    edit.add_argument("plan")
    common(edit)
    edit.add_argument("--in-place", action="store_true", help="Revise the source manifest with a retained backup")
    edit.add_argument("--dry-run", action="store_true")
    restore = sub.add_parser("restore", help="Restore a project backup as one guarded revision")
    restore.add_argument("project")
    restore.add_argument("--backup", required=True)
    restore.add_argument("--expected-sha256", required=True)
    restore.add_argument("--dry-run", action="store_true")
    common(restore, False)
    pauses = sub.add_parser("pauses", help="Analyze quiet spans and save a reviewable cut plan; does not edit media")
    pauses.add_argument("input")
    common(pauses)
    pauses.add_argument("--threshold", type=bounded(-80,-10), default=-38)
    pauses.add_argument("--minimum", type=bounded(.1,10), default=.45)
    pauses.add_argument("--padding", type=bounded(0,1), default=.12)
    pauses.add_argument("--start", type=seconds, default=0)
    pauses.add_argument("--end", type=seconds)
    pauses.add_argument("--project", help="Also write an editable video project using the suggested cuts")
    rhythm = sub.add_parser("rhythm", help="Inspect soundtrack waveform, attacks and suggested beats on the timeline")
    common(rhythm, False)
    rhythm.add_argument("input")
    rhythm.add_argument("-o", "--output", help="Optionally save the analysis to a JSON report")
    rhythm.add_argument("--overwrite", action="store_true", help="Replace the report, preserving its previous version")
    rhythm.add_argument("--start", type=seconds, default=0, help="Source start time")
    rhythm.add_argument("--end", type=seconds, help="Absolute source end time")
    rhythm.add_argument("--offset", type=seconds, default=0, help="Where the selected soundtrack starts on the output timeline")
    rhythm.add_argument("--duration", type=seconds, help="Analyze this many seconds after the offset, up to ten minutes")
    rhythm.add_argument("--fps", type=bounded(1, 60), default=30, help="Output frames per second for snap suggestions")
    rhythm.add_argument("--sensitivity", type=bounded(0, 1), default=.5, help="Higher values retain quieter attacks")
    rhythm.add_argument("--loop", action="store_true", help="Repeat to fill --duration")
    rhythm.add_argument("--bpm", type=bounded(50, 240), help="Override the suggested pulse tempo")
    rhythm.add_argument("--downbeat", type=seconds, help="A known bar start on the output clock")
    rhythm.add_argument("--beats-per-bar", type=int, default=4)
    rhythm_audit = sub.add_parser("rhythm-audit", help="Evaluate cuts and marked rhythm cues in a project")
    common(rhythm_audit, False)
    rhythm_audit.add_argument("project")
    rhythm_audit.add_argument("-o", "--output", help="Save the cut and cue evaluation as JSON")
    rhythm_audit.add_argument("--encoded", help="Also inspect picture changes in a rendered video")
    rhythm_audit.add_argument("--overwrite", action="store_true", help="Replace the report, preserving its previous version")
    cuts = sub.add_parser("audio-cuts", help="Render a reviewed keep list or a stem from timed audio segments")
    cuts.add_argument("plan")
    common(cuts)
    caps = sub.add_parser("captions", help="Import timed SRT/WebVTT captions into a new project JSON")
    caps.add_argument("subtitles")
    caps.add_argument("--project", required=True)
    from .caption_styles import CAPTION_STYLES
    caps.add_argument("--style", choices=CAPTION_STYLES, help="Use an editable portrait caption treatment")
    common(caps)
    mat = sub.add_parser("matte", help="Create a local person mask using optional RVM; never downloads models implicitly")
    mat.add_argument("input")
    common(mat)
    mat.add_argument("--model",default=str(Path(__file__).resolve().parents[1]/".local/models/rvm_mobilenetv3_fp32.onnx"))
    mat.add_argument("--start",type=seconds,default=0)
    mat.add_argument("--end",type=seconds)
    mat.add_argument("--height",type=bounded(64,1080,True),default=480)
    mat.add_argument("--fps",type=bounded(1,60),default=30)
    pack = sub.add_parser("pack", help="Save a portable project folder with copied assets and exports")
    pack.add_argument("project")
    common(pack)
    gui = sub.add_parser("gui", help="Open the Cutgrain editor")
    gui.add_argument("--port", type=int, default=0, help="0 chooses a free loopback port")
    gui.add_argument("--no-open", action="store_true", help="Serve the editor over loopback without opening a window")
    gui.add_argument("--project", help="Open an existing project in the editor")
    conv = sub.add_parser("convert", help="Convert or batch-convert, resize, trim and change speed")
    conv.add_argument("inputs", nargs="+")
    common(conv)
    conv.add_argument("--format", choices=FORMATS, default="mp4")
    conv.add_argument("--codec", choices=("h264", "h265", "vp9"), default="h264")
    conv.add_argument("--quality", type=bounded(0, 40, True), default=20, help="CRF quality; lower is better/larger")
    conv.add_argument("--start", type=seconds, default=0)
    conv.add_argument("--end", type=seconds, help="Absolute source end time")
    conv.add_argument("--width", type=bounded(64, 3840, True))
    conv.add_argument("--height", type=bounded(64, 3840, True))
    conv.add_argument("--fps", type=bounded(1, 60))
    conv.add_argument("--fit", choices=("cover", "contain"), default="contain")
    conv.add_argument("--speed", type=bounded(.25, 4), default=1)
    conv.add_argument("--volume", type=bounded(0, 4), default=1)
    conv.add_argument("--mute", action="store_true")
    conv.add_argument("--dry-run", action="store_true")
    conv.add_argument("--effect", choices=PRESETS, default="none")
    conv.add_argument("--brightness", type=bounded(-1, 1), default=0)
    conv.add_argument("--gamma", type=bounded(.3, 3), default=1, help="Lift or lower midtones")
    conv.add_argument("--contrast", type=bounded(.1, 3), default=1)
    conv.add_argument("--saturation", type=bounded(0, 3), default=1)
    conv.add_argument("--hue", type=bounded(-180, 180), default=0)
    conv.add_argument("--grain", type=bounded(0, 40), default=0)
    conv.add_argument("--vignette", type=bounded(0, 1), default=0)
    conv.add_argument("--blur", type=bounded(0, 10), default=0)
    conv.add_argument("--sharpen", type=bounded(0, 2), default=0)
    conv.add_argument("--rgb-split", type=bounded(0, 20), default=0)
    conv.add_argument("--hue-speed", type=bounded(-720, 720), default=0, help="Hue rotation in degrees per output second")
    render = sub.add_parser("render", help="Render an editable JSON timeline project")
    render.add_argument("project")
    common(render)
    render.add_argument("--format", choices=FORMATS)
    render.add_argument("--codec", choices=("h264", "h265", "vp9"))
    render.add_argument("--quality", type=bounded(0, 40, True))
    render.add_argument("--dry-run", action="store_true")
    check = sub.add_parser("validate", help="Validate a JSON project without rendering")
    check.add_argument("project")
    common(check, False)
    inspect = sub.add_parser("inspect", help="Read-only timeline spans, source ranges, transitions and active layers at a time")
    inspect.add_argument("project")
    inspect.add_argument("--at",type=seconds,help="Output timeline time to inspect; seconds or HH:MM:SS")
    common(inspect,False)
    project = sub.add_parser("project", help="Create a slideshow/join project from ordered images or videos")
    project.add_argument("inputs", nargs="+")
    common(project)
    project.add_argument("--seconds", type=bounded(.1, 86400), default=3, help="Timeline duration per clip")
    project.add_argument("--transition", choices=TRANSITIONS, default="fade")
    project.add_argument("--overlap", type=bounded(0, 10), help="Override the transition's default duration")
    project.add_argument("--size", choices=SIZES, default="landscape-480")
    project.add_argument("--fps", type=bounded(1, 60), default=30)
    project.add_argument("--text", default="")
    project.add_argument("--music")
    project.add_argument("--folder", help="Create a portable project folder instead of a loose JSON file")
    au = sub.add_parser("audio", help="Extract or convert audio: MP3, M4A, WAV, FLAC, Opus")
    au.add_argument("input")
    common(au)
    au.add_argument("--format", choices=("mp3", "m4a", "wav", "flac", "opus"), default="mp3")
    au.add_argument("--start", type=seconds, default=0)
    au.add_argument("--end", type=seconds)
    au.add_argument("--volume", type=bounded(0, 4), default=1)
    thumb = sub.add_parser("thumbnail", help="Export a still frame")
    thumb.add_argument("input")
    common(thumb)
    thumb.add_argument("--at", type=seconds, default=0)
    thumb.add_argument("--width", type=bounded(64, 3840, True), default=640)
    return root


def read_project(path):
    p = Path(path).resolve()
    return json.loads(p.read_text(encoding="utf-8-sig")), p.parent


def save_project(raw, target, overwrite=False):
    from .manifests import write_manifest
    return write_manifest(validate(raw), target, overwrite=overwrite)


def progress(event):
    if event["message"]:
        print(event["message"], file=sys.stderr, flush=True)


def main(argv=None):
    root = parser()
    if argv is None and len(sys.argv) == 1:
        root.print_help()
        return 0
    args = root.parse_args(argv)
    if args.command == "preview" and (args.start is None) != (args.end is None):
        root.error("preview requires either --start and --end together or --marker by itself")
    if args.command == "gui":
        initial_project = Path(args.project).expanduser().resolve() if args.project else None
        if initial_project and (initial_project.suffix.lower() != ".json" or not initial_project.is_file()):
            root.error("gui --project needs an existing project JSON file")
        if sys.platform == "win32" and not args.no_open and args.port == 0:
            executable = Path(__file__).resolve().parents[1] / ".local/desktop/cutgrain.exe"
            if not executable.is_file():
                root.error("Run Setup Desktop.cmd to install the Windows editor.")
            command = [str(executable)]
            if initial_project:
                command.extend(("--project", str(initial_project)))
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return 0
        from .server import serve
        serve(args.port, not args.no_open, initial_project)
        return 0
    results = []
    code = 0
    cancel = threading.Event()
    old = signal.signal(signal.SIGINT, lambda *_: cancel.set())
    try:
        if args.command == "doctor":
            from .text import font_path
            from PIL import __version__ as pillow_version
            checks = {}
            for name in ("ffmpeg", "ffprobe"):
                try:
                    checks[name] = engine.executable(name)
                except ValueError as e:
                    checks[name] = str(e)
                    code = 2
            checks.update(python=sys.version.split()[0], pillow=pillow_version, font=font_path(), version=__version__)
            results = [{"status": "failed" if code else "ready", "checks": checks}]
        elif args.command == "probe":
            results = [{"status": "inspected", "media": engine.probe(args.input)}]
        elif args.command in ("verify", "recover"):
            from .recovery import recover_media, verify_media
            runner = engine.Runner(progress, cancel)
            try:
                if args.command == "verify":
                    result = verify_media(args.input, require_audio=args.require_audio, runner=runner)
                else:
                    result = recover_media(args.input, args.output, require_audio=args.require_audio, runner=runner)
                results = [result]
            except (ValueError, OSError, TimeoutError, subprocess.SubprocessError) as error:
                code = 1
                results = [{"status": "failed", "source": str(Path(args.input).expanduser().resolve()),
                            "files": [], "error": str(error), "work_directory": str(runner.work)}]
        elif args.command == "transitions":
            results = [{"status": "inspected", "transitions": TRANSITIONS, "default_durations": IMPACT_DEFAULTS}]
        elif args.command == "graphic":
            from .graphic_presets import stock_graphic
            results = [{"status": "prepared", "preset": args.preset,
                        "overlays": stock_graphic(args.preset, at=args.at, duration=args.duration, fps=args.fps)}]
        elif args.command == "effects":
            from .timed_effects import TIMED_EFFECTS
            from .templates import EFFECT_TEMPLATES
            results = [{"status": "inspected", "presets": PRESETS, "timed_effects": TIMED_EFFECTS,
                        "templates": EFFECT_TEMPLATES,
                        "adjustments": {"brightness": [-1, 1], "gamma": [.3, 3], "contrast": [.1, 3], "saturation": [0, 3],
                                        "hue": [-180, 180], "hue_speed": [-720, 720], "grain": [0, 40],
                                        "vignette": [0, 1], "blur": [0, 10], "sharpen": [0, 2], "rgb_split": [0, 20]}}]
        elif args.command == "presets":
            from .recipes import RECIPES
            results = [{"status": "inspected", "presets": RECIPES}]
        elif args.command == "map-render":
            from .map_render import render_map
            if args.at is not None and (args.start is not None or args.end is not None):
                raise ValueError("Choose either one map frame or a video range")
            suffix = "-map.png" if args.at is not None else ".mp4"
            target = args.output or Path.cwd() / (Path(args.scene).stem + suffix)
            results = [render_map(args.scene, target, at=args.at, start=args.start or 0, end=args.end,
                                  width=args.width, audio=args.audio, quality=args.quality,
                                  overwrite=args.overwrite, runner=engine.Runner(progress, cancel))]
        elif args.command in ("frame", "preview"):
            from .review import review_project
            raw, base = read_project(args.project)
            still = args.command == "frame"
            target = args.output or Path.cwd() / (Path(args.project).stem + ("-frame.png" if still else "-preview.mp4"))
            if Path(target).resolve() == Path(args.project).resolve():
                raise ValueError("Review output must not replace its project")
            results = [review_project(raw, target, base, start=args.at if still else args.start,
                                      end=None if still else args.end, marker=None if still else args.marker,
                                      width=args.width, still=still,
                                      overwrite=args.overwrite, dry_run=args.dry_run,
                                      runner=None if args.dry_run else engine.Runner(progress, cancel))]
        elif args.command == "review-media":
            from .media_review import review_media
            results = [review_media(
                args.input, args.output, against=args.against, at=args.at, frames=args.frame,
                cuts=args.cut_frame, ranges=args.range, interval=args.interval, width=args.width,
                guide_x=args.guide_x, guide_y=args.guide_y, region=args.region,
                runner=engine.Runner(progress,cancel),
            )]
        elif args.command == "review-delivery":
            from .delivery_review import review_delivery
            result = review_delivery(args.plan, args.encoded, args.output, runner=engine.Runner(progress,cancel))
            results = [result]
            code = int(result["status"] == "violations")
        elif args.command == "motion-check":
            from .motion_checks import motion_check
            result = motion_check(args.plan, args.output)
            results = [result]
            code = int(result["status"] == "violations")
        elif args.command == "focus-plate":
            from .depth_planes import focus_plate
            results = [focus_plate(args.input,args.matte or args.softness,args.output,args.radius,bool(args.matte))]
        elif args.command == "apply":
            from .plans import apply_plan
            plan_path = Path(args.plan).expanduser().resolve()
            candidate_output = Path(args.project) if args.in_place else Path(args.output or Path.cwd() / f"{Path(args.project).stem}-edited.json")
            if candidate_output.resolve() == plan_path:
                raise ValueError("Output must not replace the edit plan")
            if plan_path == Path(args.project).resolve():
                raise ValueError("Project and edit plan must be different files")
            plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
            results = [apply_plan(args.project, plan, args.output, in_place=args.in_place,
                                  overwrite=args.overwrite, dry_run=args.dry_run)]
        elif args.command == "restore":
            from .plans import restore_project
            results = [restore_project(args.project, args.backup, args.expected_sha256, args.dry_run)]
        elif args.command == "pack":
            raw, base = read_project(args.project)
            results = [save_bundle(raw, args.output or Path.cwd() / Path(args.project).stem, base, args.overwrite)]
        elif args.command == "pauses":
            from .editing import pauses, pause_project
            report = pauses(args.input,args.threshold,args.minimum,args.padding,engine.Runner(progress,cancel),args.start,args.end)
            target = engine.ensure_target(args.output or Path.cwd() / (Path(args.input).stem+"-pauses.json"),args.overwrite,[args.input])
            if target.suffix.lower() != ".json":
                raise ValueError("Pause plan output must end in .json")
            if args.project:
                if Path(args.project).resolve() == target:
                    raise ValueError("Use different filenames for the pause report and video project")
                results.append(save_project(pause_project(report),args.project,args.overwrite))
            if target.exists():
                import uuid
                target.rename(target.with_name(target.name+".backup-"+uuid.uuid4().hex[:8]))
            target.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            results.append({**report,"status":"saved","files":[str(target)]})
        elif args.command in ("rhythm", "rhythm-audit"):
            from .manifests import publish_json_bytes
            from .rhythm import MAX_DURATION, analyze
            from .rhythm_audit import audit
            runner = engine.Runner(progress, cancel)
            if args.command == "rhythm-audit":
                p, base = read_project(args.project)
                p = validate(p, base)
                music = p.get("music")
                if not music:
                    raise ValueError("The project needs a soundtrack for rhythm evaluation")
                report_source = music["path"]
                protected = [Path(args.project), Path(report_source)]
                report = audit(p, analyze(report_source, start=music["start"], loop=music["loop"],
                                          duration=min(MAX_DURATION, duration(p)), fps=p['canvas']['fps'],
                                          grid=p.get('rhythm_grid'), runner=runner))
                if args.encoded:
                    from .rhythm_frames import check_encoded
                    protected.append(Path(args.encoded))
                    report['encoded'] = check_encoded(args.encoded, report, runner=runner)
                report.update(status="inspected", source=report_source, work_directory=str(runner.work))
            else:
                protected = [Path(args.input).expanduser()]
                report = analyze(args.input, start=args.start, end=args.end, offset=args.offset,
                                 duration=args.duration, fps=args.fps, loop=args.loop, sensitivity=args.sensitivity,
                                 grid={'bpm': args.bpm, 'downbeat': args.downbeat, 'beats_per_bar': args.beats_per_bar},
                                 runner=runner)
            target = None
            if args.output:
                target = Path(args.output).expanduser().resolve()
                if target.suffix.lower() != ".json":
                    raise ValueError("Rhythm report output must end in .json")
                target = engine.ensure_target(target, args.overwrite, protected)
            if target:
                data = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
                if cancel.is_set():
                    raise engine.Cancelled("Cancelled before publishing the rhythm report")
                backup = publish_json_bytes(data, target, args.overwrite)
                report.update(status="saved", files=[str(target)], backup=str(backup) if backup else None)
            results = [report]
        elif args.command == "matte":
            from .matting import matte
            results = [matte(args.input,args.output or Path.cwd()/(Path(args.input).stem+"-mask.mp4"),args.model,
                             args.start,args.end,args.height,args.fps,args.overwrite,engine.Runner(progress,cancel))]
        elif args.command == "audio-cuts":
            from .editing import audio_cuts
            plan_path = Path(args.plan).resolve()
            report = json.loads(plan_path.read_text(encoding="utf-8-sig"))
            if not isinstance(report, dict):
                raise ValueError("Audio edit plan must be an object")
            stem = (Path(report["source"]).stem if isinstance(report.get("source"), str)
                    else plan_path.stem)
            target = args.output or Path.cwd() / (stem+"-edited.wav")
            if Path(target).resolve() == plan_path:
                raise ValueError("Output must not replace the edit plan")
            results = [audio_cuts(report,target,args.overwrite,engine.Runner(progress,cancel),base=plan_path.parent)]
        elif args.command == "captions":
            from .editing import captions
            raw,base = read_project(args.project)
            raw = validate(raw,base)
            width = raw["canvas"]["width"]
            raw["texts"] += captions(Path(args.subtitles).read_text(encoding="utf-8-sig"),width/14,
                                     style=args.style,canvas_width=width)
            target = args.output or Path.cwd() / (Path(args.project).stem+"-captioned.json")
            if Path(target).resolve() in {Path(args.project).resolve(),Path(args.subtitles).resolve()}:
                raise ValueError("Caption import needs a new output JSON")
            results = [save_project(raw,target,args.overwrite)]
        elif args.command == "project":
            raw = project_from_files(args.inputs, args.seconds, args.transition, args.overlap, args.size, args.fps, args.text, args.music)
            if args.folder and args.output:
                raise ValueError("Choose --folder or --output, not both")
            results = [save_bundle(raw, args.folder, overwrite=args.overwrite) if args.folder else save_project(raw, args.output or Path.cwd() / "project.json", args.overwrite)]
        elif args.command == "inspect":
            from .inspect import inspect_timeline
            from .manifests import digest
            project_path = Path(args.project).resolve()
            contents = project_path.read_bytes()
            raw = json.loads(contents.decode("utf-8-sig"))
            result=inspect_timeline(raw,project_path.parent,args.at)
            result.update(project=str(project_path),manifest_sha256=digest(contents))
            results=[result]
        elif args.command in ("render", "validate"):
            raw, base = read_project(args.project)
            if args.command == "validate":
                p = validate(raw, base)
                results = [{"status": "valid", "duration": duration(p), "project": p}]
            else:
                p = validate(raw, base)
                target = args.output or (default_output(p, base, args.format) if p.get("managed") else Path.cwd() / (Path(args.project).stem + "." + (args.format or "mp4")))
                results = [engine.render(raw, target, base, args.overwrite,
                                         runner=None if args.dry_run else engine.Runner(progress, cancel),
                                         quality=args.quality if args.quality is not None else p["export"]["quality"], codec=args.codec or p["export"]["codec"], dry_run=args.dry_run)]
        elif args.command == "convert":
            if args.output and Path(args.output).suffix.lower().lstrip(".") in FORMATS:
                if len(args.inputs) != 1:
                    raise ValueError("Batch output must be a folder, not a filename")
                targets = [Path(args.output)]
            else:
                folder = Path(args.output or Path.cwd())
                targets = [folder / (Path(source).stem + "-converted." + args.format) for source in args.inputs]
            input_paths = {str(Path(source).expanduser().resolve()).casefold() for source in args.inputs}
            if any(str(target.expanduser().resolve()).casefold() in input_paths for target in targets):
                raise ValueError("Batch output must not overwrite an input file")
            if len({str(t.resolve()).casefold() for t in targets}) != len(targets):
                raise ValueError("Inputs have duplicate output names; convert them separately with explicit filenames")
            for source, target in zip(args.inputs, targets):
                if cancel.is_set():
                    raise engine.Cancelled("Cancelled")
                try:
                    r = engine.convert(source, target, start=args.start, end=args.end, width=args.width, height=args.height,
                                       fps=args.fps, fit=args.fit, speed=args.speed, volume=args.volume, mute=args.mute,
                                       codec=args.codec, quality=args.quality, overwrite=args.overwrite,
                                       effects={"preset": args.effect, **{k: getattr(args, k) for k in ("brightness", "gamma", "contrast", "saturation", "hue", "hue_speed", "grain", "vignette", "blur", "sharpen", "rgb_split")}},
                                       runner=None if args.dry_run else engine.Runner(progress, cancel), dry_run=args.dry_run)
                    r["input"] = str(Path(source).resolve())
                    results.append(r)
                except (ValueError, OSError, TimeoutError, subprocess.SubprocessError) as e:
                    results.append({"status": "failed", "input": str(source), "files": [], "error": str(e)})
                    code = 1
        elif args.command == "audio":
            target = args.output or Path.cwd() / (Path(args.input).stem + "." + args.format)
            results = [engine.audio(args.input, target, args.start, args.end, args.volume, args.overwrite, engine.Runner(progress, cancel))]
        elif args.command == "thumbnail":
            target = args.output or Path.cwd() / (Path(args.input).stem + "-frame.png")
            results = [engine.thumbnail(args.input, target, args.at, args.width, args.overwrite, engine.Runner(progress, cancel))]
    except (engine.Cancelled, KeyboardInterrupt):
        cancel.set()
        code = 130
        results.append({"status": "cancelled", "files": [], "error": "Cancelled; work files retained"})
    except (ValueError, OSError, TimeoutError, KeyError, TypeError, subprocess.SubprocessError) as e:
        code = 1
        results.append({"status": "failed", "files": [], "error": str(e)})
    finally:
        signal.signal(signal.SIGINT, old)
    summary = {"version": __version__, "exit_code": code, "cancelled": cancel.is_set(), "results": results}
    if getattr(args, "print_json", False):
        print(json.dumps(summary, ensure_ascii=False))
    else:
        for r in results:
            if r.get("error"):
                print(r["error"], file=sys.stderr)
            elif r.get("files"):
                print(f"{r['status'].capitalize()}: " + ", ".join(r["files"]))
            else:
                print(json.dumps(r, ensure_ascii=False, indent=2))
    return code
