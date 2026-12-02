"""Build an offline Natural Earth basemap without extracting the source TIFF to disk."""

import argparse
import hashlib
import io
import json
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCRATCH = Path(tempfile.gettempdir()) / 'video-tools/maps-basemap'
RASTER_URL = 'https://naciscdn.org/naturalearth/50m/raster/NE2_50M_SR.zip'
RASTER_BYTES = 41_618_548
RASTER_SHA256 = '0e9838cb3acb10ce4674b74a8f79bd5aae02e4b715185d54f018afaf4d9451f4'
VECTOR_ROOT = 'https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson'
VECTORS = {
    'land': ('ne_50m_land', 1_636_166,
             'e874b27a51d146452be360cafb3cc50c86001074a67d534113e6534682f9826b', ()),
    'lakes': ('ne_50m_lakes', 876_018,
              'd350b75978b26fe839b797c2c529b2fb8f47fb3983c03f4964e36d5df9378a52', ('name',)),
    'countries': ('ne_50m_admin_0_countries', 3_083_490,
                  '3e458fc036ad0a66411f2c1e6cac49c5d7bfb81cb1123bc513b22511a2b7fdeb',
                  ('NAME', 'ISO_A3', 'ADM0_A3')),
}


def download(url: str, expected_bytes: int, expected_hash: str) -> bytes:
    print(f'Fetching {url} ({expected_bytes:,} bytes)', flush=True)
    with urllib.request.urlopen(url, timeout=30) as response:
        content_length = response.getheader('Content-Length')
        if response.url != url or content_length not in (None, str(expected_bytes)):
            raise ValueError(f'Unexpected download URL or length for {url}')
        content = response.read(expected_bytes + 1)
    if len(content) != expected_bytes or hashlib.sha256(content).hexdigest() != expected_hash:
        raise ValueError(f'Unexpected download size or checksum for {url}')
    return content


def create_terrain(scratch: Path, output: Path) -> None:
    archive_path = scratch / 'NE2_50M_SR-v3.2.0.zip'
    if archive_path.exists():
        if archive_path.stat().st_size != RASTER_BYTES:
            raise ValueError(f'Unexpected archive size at {archive_path}')
        content = archive_path.read_bytes()
        if hashlib.sha256(content).hexdigest() != RASTER_SHA256:
            raise ValueError(f'Unexpected archive checksum at {archive_path}')
    else:
        content = download(RASTER_URL, RASTER_BYTES, RASTER_SHA256)
        with archive_path.open('xb') as archive_file:
            archive_file.write(content)

    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        member, = (item for item in archive.infolist() if Path(item.filename).name == 'NE2_50M_SR.tif')
        if member.file_size > 256 * 1024 * 1024:
            raise ValueError('Unexpected Natural Earth TIFF size')
        with Image.open(io.BytesIO(archive.read(member))) as terrain:
            if terrain.format != 'TIFF' or terrain.size != (10_800, 5_400) or terrain.mode != 'RGB':
                raise ValueError('Unexpected Natural Earth TIFF format, size, or color mode')
            terrain.resize((5_400, 2_700), Image.Resampling.LANCZOS).save(output, quality=88)


def create_vector(output: Path, layer: str, expected_bytes: int, expected_hash: str,
                  fields: tuple[str, ...]) -> None:
    data = json.loads(download(f'{VECTOR_ROOT}/{layer}.geojson', expected_bytes, expected_hash))
    if data.get('type') != 'FeatureCollection' or not data.get('features'):
        raise ValueError(f'Invalid Natural Earth feature collection for {layer}')
    features = []
    for feature in data['features']:
        geometry = feature['geometry']
        if geometry['type'] not in ('Polygon', 'MultiPolygon'):
            raise ValueError(f'Unexpected geometry type in {layer}')
        properties = feature['properties']
        features.append({'type': 'Feature', 'geometry': geometry,
                         'properties': {field: properties[field] for field in fields}})
    slim = {'type': 'FeatureCollection', 'features': features}
    output.write_text(json.dumps(slim, separators=(',', ':'), ensure_ascii=False) + '\n', encoding='utf-8')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / '.local/maps',
                        help='new directory for offline map assets (default: .local/maps)')
    parser.add_argument('--scratch', type=Path, default=DEFAULT_SCRATCH,
                        help='directory retaining the verified 42 MB source archive')
    args = parser.parse_args()
    output = args.output.resolve()
    scratch = args.scratch.resolve()
    if output.exists():
        parser.exit(1, f'Map asset directory already exists: {output}\n')
    staged = None
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        scratch.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(scratch).free < 50_000_000 or shutil.disk_usage(output.parent).free < 60_000_000:
            raise ValueError('Map setup needs 60 MB of free disk space')
        staged = Path(tempfile.mkdtemp(prefix=f'.{output.name}.pending-', dir=output.parent))
        create_terrain(scratch, staged / 'terrain.jpg')
        for name, (layer, expected_bytes, expected_hash, fields) in VECTORS.items():
            create_vector(staged / f'{name}.geojson', layer, expected_bytes, expected_hash, fields)
        if output.exists():
            raise FileExistsError(f'Map asset directory already exists: {output}')
        staged.rename(output)
    except (OSError, RuntimeError, ValueError, KeyError, zipfile.BadZipFile) as error:
        if staged is not None:
            print(f'Partial map assets retained at {staged}', flush=True)
        parser.exit(1, f'Map setup failed: {error}\n')
    print(f'Map assets: {output}')
    print(f'Source archive: {scratch / "NE2_50M_SR-v3.2.0.zip"}')


if __name__ == '__main__':
    main()
