"""Optional local CPU person matting, streaming frames without image sequences."""
import json
import subprocess
import threading
from pathlib import Path
from . import engine
from .model import number


def matte(source, target, model, start=0, end=None, height=480, fps=30, overwrite=False, runner=None):
    try:
        import numpy as np
        import onnxruntime as ort
    except ImportError:
        raise ValueError("Person matting needs optional dependencies. Run scripts/setup-matting.ps1; see AI_USAGE.md") from None
    model = Path(model).resolve()
    if not model.is_file():
        raise ValueError("RVM model not found. Run scripts/setup-matting.ps1 or supply --model")
    info = engine.probe(source)
    stream = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    if not stream:
        raise ValueError("Matting needs a video")
    length = engine.media_duration(info)
    start = number(start,"matte start",0,length)
    end = number(end if end is not None else length,"matte end",start+.01,length)
    fps = number(fps,"matte fps",1,60)
    height = int(number(height,"matte height",64,1080)) // 2 * 2
    # Match FFmpeg autorotation so portrait phone footage keeps its actual orientation.
    rotated = any(abs(float(s.get("rotation", 0))) % 180 > 1 for s in stream.get("side_data_list", []))
    sw,sh = (stream["height"],stream["width"]) if rotated else (stream["width"],stream["height"])
    h = min(height, sh) // 2 * 2
    w = max(2,round(sw/sh*h/2)*2)
    if w > 1920:
        h = max(2,round(h*1920/w/2)*2); w = 1920
    frames = max(1,round((end-start)*fps))
    expected = frames/fps
    target = engine.ensure_target(target,overwrite,[source,model])
    if target.suffix.lower() != ".mp4":
        raise ValueError("Mask output must be .mp4; use it as an overlay mask, not a transparent video")
    runner = runner or engine.Runner()
    opts = ort.SessionOptions(); opts.intra_op_num_threads=2; opts.inter_op_num_threads=1
    try:
        session = ort.InferenceSession(str(model),sess_options=opts,providers=["CPUExecutionProvider"])
    except Exception as e:
        raise ValueError(f"Cannot load the local RVM model: {e}") from e
    if session.get_inputs()[0].type != "tensor(float)":
        raise ValueError("Use rvm_mobilenetv3_fp32.onnx")
    final = runner.work / "person-mask.mp4"
    common = [engine.executable("ffmpeg"),"-hide_banner","-loglevel","error","-nostdin","-threads","2","-filter_threads","1"]
    decode = common + ["-ss",str(start),"-i",str(Path(source).resolve()),"-vf",f"scale={w}:{h},fps={fps}","-frames:v",str(frames),"-f","rawvideo","-pix_fmt","rgb24","pipe:1"]
    encode = common + ["-f","rawvideo","-pix_fmt","gray","-s",f"{w}x{h}","-r",str(fps),"-i","pipe:0","-an","-c:v","libx264","-crf","16","-preset","veryfast","-pix_fmt","yuv420p","-threads","2",str(final)]
    (runner.work/"matting-commands.json").write_text(json.dumps([decode,encode],indent=2),encoding="utf-8")
    processes, done = [], threading.Event()
    def watch():
        while not done.wait(.1):
            if runner.cancel.is_set():
                for process in processes:
                    engine.terminate_owned(process)
                return
    watcher = threading.Thread(target=watch,daemon=True)
    with (runner.work/"decode.log").open("wb") as dl, (runner.work/"encode.log").open("wb") as el:
        try:
            if runner.cancel.is_set():
                raise engine.Cancelled("Cancelled")
            decoder = subprocess.Popen(decode,stdout=subprocess.PIPE,stderr=dl,creationflags=engine.HIDDEN)
            processes.append(decoder)
            encoder = subprocess.Popen(encode,stdin=subprocess.PIPE,stderr=el,creationflags=engine.HIDDEN)
            processes.append(encoder); watcher.start()
            rec = [np.zeros((1,1,1,1),np.float32) for _ in range(4)]
            ratio = np.array([min(1,384/max(w,h))],dtype=np.float32)
            count = 0
            for i in range(frames):
                if runner.cancel.is_set():
                    raise engine.Cancelled("Cancelled; partial mask retained")
                data = decoder.stdout.read(w*h*3)
                if not data:
                    break
                if len(data) != w*h*3:
                    raise ValueError("Incomplete decoded frame")
                src = np.frombuffer(data,np.uint8).reshape(h,w,3).transpose(2,0,1)[None].astype(np.float32)/255
                try:
                    _,alpha,*rec = session.run(None,{"src":src,**{f"r{j+1}i":r for j,r in enumerate(rec)},"downsample_ratio":ratio})
                except Exception as e:
                    raise ValueError(f"Local matting inference failed; work retained at {runner.work}: {e}") from e
                encoder.stdin.write((np.clip(alpha[0,0],0,1)*255).astype(np.uint8).tobytes())
                count += 1
                runner.emit("Removing background",count/frames,f"Person mask: {count}/{frames} frames")
            decoder.stdout.close(); encoder.stdin.close()
            if decoder.wait(timeout=30) or encoder.wait(timeout=30):
                raise ValueError(f"Matting FFmpeg failed; logs: {runner.work}")
            if count != frames:
                raise ValueError("Source ended before the selected mask duration; shorten --end")
        except (BrokenPipeError,OSError) as e:
            if runner.cancel.is_set():
                raise engine.Cancelled("Cancelled; partial mask retained") from e
            raise ValueError(f"Matting pipeline failed; logs: {runner.work}") from e
        finally:
            done.set()
            for process in processes:
                engine.terminate_owned(process)
                for pipe in (process.stdin,process.stdout):
                    if pipe and not pipe.closed:
                        pipe.close()
            if watcher.ident:
                watcher.join(timeout=10)
    result = engine.publish(final,target,overwrite,expected,cancel=runner.cancel)
    result.update(work_directory=str(runner.work),source_start=start,frames=count,
                  note="White is foreground, black is background. Attach as overlay.mask with mask_start=0.")
    return result
