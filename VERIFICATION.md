# Verification

The shared engine suite passed 115 checks on Windows, including real encodes for every transition, recovery of fragmented recordings, and composed frame and audio comparisons. The desktop adapter passed 13 tests and its authenticated job API executed all 31 non-GUI CLI commands.

A native edit saved and reopened custom rates of 1.23x and 0.83x, a directional shutter smear, and an RGB tear transition. The desktop preview and CLI render matched across all decoded video frames and audio samples at the same render settings. In the local compatibility audit, 55 valid existing projects round-tripped identically without changing any source manifests. Two already-invalid recipes were identified by the baseline validator.

## Repeat the checks

From the repository folder, use a configured Python environment with FFmpeg on PATH. The optional person-matting check requires the installed model and its local dependencies.

```powershell
$python = '.\.venv\Scripts\python.exe'
$env:VT_TEST_DIR = (New-Item -ItemType Directory -Force .local/test-fixtures).FullName
$env:VT_WORK_DIR = (New-Item -ItemType Directory -Force .local/test-work).FullName
$env:VT_RUNTIME_TEST_WORK = (New-Item -ItemType Directory -Force .local/runtime-tests).FullName
$env:PYTHONPATH = "$PWD;$PWD/desktop"
& $python -B -m unittest discover -s tests -v
& $python -B -m unittest discover -s desktop/tests -p 'test_*.py' -v
node --check web/app.js
git diff --check
```

With a built Windows desktop app and Playwright installed, run the native checks using isolated review profiles. Set `VT_PLAYWRIGHT` to an installed Playwright module if it is outside Node's module path.

```powershell
$exe = '.\.local\desktop\video-tools.exe'
node desktop/tests/native-effects.cjs .local/effects-check $exe
node desktop/tests/native-shell.cjs $exe .local/shell-check
```

`desktop/tests/verify-command-api.py desktop PATH` exercises the desktop job API using a synthetic fixture. Provide an empty scratch directory and the optional matting model for full coverage. `desktop/tests/native-projects.cjs` compares read-only project round-trips with a baseline produced by `desktop/tests/prepare-project-parity.py`. Keep actual project paths and receipts outside Git.

An editable JSON project round-trip proves preservation of the saved settings. Composed playback and decoded frame/audio review establish what reaches the output. Source preview approximates the eventual export.
