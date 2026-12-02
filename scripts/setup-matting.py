"""Explicit optional download; ordinary rendering never fetches a model."""
import hashlib
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

root = Path(__file__).resolve().parents[1]
folder = root / '.local/models'
folder.mkdir(parents=True,exist_ok=True)
target = folder / 'rvm_mobilenetv3_fp32.onnx'
url = 'https://github.com/PeterL1n/RobustVideoMatting/releases/download/v1.0.0/rvm_mobilenetv3_fp32.onnx'
if not target.exists():
    if shutil.disk_usage(folder).free < 500_000_000:
        raise SystemExit('Keep at least 500 MB free before installing the matting model')
    partial = target.with_suffix('.download')
    if partial.exists():
        raise SystemExit(f'Previous partial download retained: {partial}. Move it aside before retrying.')
    # Windows curl uses the OS certificate store, including locally installed issuers.
    # Keep certificate verification enabled. Never use --insecure or modify trust settings.
    if shutil.which('curl.exe'):
        subprocess.run(['curl.exe','--fail','--location','--silent','--show-error','--max-time','120',
                        '--max-filesize','25000000','--output',str(partial),url],check=True)
    else:
        with urllib.request.urlopen(url,timeout=60) as source, partial.open('xb') as dest:
            total=0
            while block := source.read(1024*1024):
                total += len(block)
                if total > 25_000_000:
                    raise SystemExit('Unexpected model size; partial download retained')
                dest.write(block)
    import onnxruntime as ort
    ort.InferenceSession(str(partial),providers=['CPUExecutionProvider'])
    partial.rename(target)
    provenance={'source':url,'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),
                'license':'GPL-3.0: https://github.com/PeterL1n/RobustVideoMatting/blob/master/LICENSE'}
    target.with_suffix('.source.json').write_text(json.dumps(provenance,indent=2),encoding='utf-8')
print(target)
