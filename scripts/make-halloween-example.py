"""Recreate the local demo using attributed photos and the existing YouTube tool."""
import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from video_tools import engine

PHOTO_IDS = [5420824, 5744302, 5477530, 5420820, 34665948]
SONG = 'https://www.youtube.com/watch?v=v45YO1zepHg'


def download_picture(identifier, target):
    if target.exists():
        with Image.open(target) as image:
            image.verify()
        return
    url = f'https://images.pexels.com/photos/{identifier}/pexels-photo-{identifier}.jpeg?auto=compress&cs=tinysrgb&w=1200'
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': '*/*'})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise ValueError('Photo exceeds the 10 MB download limit')
    import io
    with Image.open(io.BytesIO(data)) as image:
        image.verify()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('xb') as f:
        f.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--youtube-project', type=Path, default=ROOT.parent / 'youtube_tools')
    parser.add_argument('--output', type=Path, default=ROOT / 'examples/halloween/halloween-candy.mp4')
    parser.add_argument('--landscape', action='store_true', help='854 × 480 rather than vertical 480 × 854')
    args = parser.parse_args()
    folder = ROOT / 'examples/halloween'
    assets = folder / 'assets'
    assets.mkdir(parents=True, exist_ok=True)
    sources = []
    for identifier in PHOTO_IDS:
        target = assets / f'candy-{identifier}.jpg'
        download_picture(identifier, target)
        sources.append({'file': target.name, 'url': f'https://www.pexels.com/photo/{identifier}/',
                        'license': 'https://www.pexels.com/license/'})
    (assets / 'sources.json').write_text(json.dumps(sources, indent=2), encoding='utf-8')
    music = next(assets.glob('*v45YO1zepHg*6s-16s*.mp3'), None)
    if music is None:
        youtube = args.youtube_project.resolve()
        python = youtube / '.venv/Scripts/python.exe'
        if not python.is_file():
            raise ValueError(f'Set up the existing YouTube tool first: {youtube}')
        cmd = [str(python), '-X', 'utf8', str(youtube / 'yt.py'), 'audio', SONG,
               '--start', '6', '--end', '16', '-o', str(assets), '--print-json']
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', creationflags=engine.HIDDEN)
        print(result.stderr, file=sys.stderr)
        report = json.loads(result.stdout)
        if result.returncode or not report.get('results') or report['results'][0]['status'] not in ('saved', 'skipped'):
            raise ValueError('YouTube download failed: ' + str(report))
        music = Path(report['results'][0]['files'][0])
    caption = 'Thinking about all the cool\nHalloween candy you could\nhave bought for me if I was\nyour boy (guy, friend)\n💔'
    project = {'version': 1, 'canvas': {'width': 854 if args.landscape else 480,
                                      'height': 480 if args.landscape else 854, 'fps': 30, 'fit': 'cover'},
               'clips': [{'path': f'assets/candy-{identifier}.jpg', 'duration': 2.4,
                          'motion': 'zoom-in' if index % 2 == 0 else 'zoom-out',
                          'transition': {'type': ['circleopen','wipeleft','pixelize','radial','cut'][index], 'duration': .5}}
                         for index, identifier in enumerate(PHOTO_IDS)],
               'texts': [{'text': caption, 'size': 30, 'y': .5, 'width': .92, 'start': 0, 'end': 10, 'box': False}],
               'music': {'path': f'assets/{music.name}', 'volume': .85, 'start': 0, 'loop': True, 'fade_in': .1, 'fade_out': .35}}
    manifest = folder / ('project.landscape.local.json' if args.landscape else 'project.local.json')
    # Preserve an already edited manifest. Choose a new name for a fresh recipe.
    if manifest.exists():
        saved = json.loads(manifest.read_text(encoding='utf-8-sig'))
        if saved != project:
            manifest = folder / ('project.recipe-landscape.local.json' if args.landscape else 'project.recipe.local.json')
    if not manifest.exists():
        with manifest.open('x', encoding='utf-8') as f:
            json.dump(project, f, ensure_ascii=False, indent=2)
            f.write('\n')
    if args.output.exists():
        print(json.dumps({'status': 'kept', 'files': [str(args.output.resolve())],
                          'message': 'Existing output preserved; choose --output for another render.'}))
        return
    print(json.dumps(engine.render(project, args.output, base=folder), ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        print(str(e), file=sys.stderr)
        raise SystemExit(1)
