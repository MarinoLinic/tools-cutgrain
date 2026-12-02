# Animated maps

Video Tools renders offline globe shots for documentaries and explainers. A map recipe describes the geography, camera, and chapter timing. Export a still for review or an MP4 for the regular Video Tools editor.

## Approach

The reference clip flies toward Croatia with an oblique camera and geographically anchored country fills and labels. GEOlayers uses a similar coordinate-based camera workflow. An offline sphere gives us a continuous horizon, real perspective, and a common projection for the terrain, borders, and annotations. NumPy handles the projection, Pillow draws the map and titles, and FFmpeg streams the frames directly into an MP4.

| Approach | Tradeoff |
| --- | --- |
| Raster pan and zoom | Cheap to render. Suitable for flat shots with baked geography. |
| Live tile engine | Useful for detailed street-level work. Requires managing tile providers, caches, and a separate render runtime. |
| 3D suite | Supports terrain meshes, atmosphere, and advanced lighting. Adds scene and rendering dependencies for shots that need them. |
| Offline globe | Supports regional descents, orbiting, and dated vector overlays with a small cache and a single render command. |

The 3D surface is spherical. Relief comes from a shaded texture. Regional detail increases vector sampling density within an optional geographic window. Terrain resolution still depends on the source raster. The first release uses JSON for authoring and the existing editor for assembled footage. Interactive map authoring, local elevation meshes, and street zoom are possible follow-up work.

## Setup and render

Use the project's Python environment. Matting-enabled installs may already have NumPy. The setup command verifies pinned Natural Earth inputs, retains the approximately 42 MB compressed relief source in scratch, and writes an offline cache of about 5.8 MB. You can place the cache anywhere and point recipes at it. Rendering uses those files directly.

```powershell
.\.venv\Scripts\python.exe -c "import numpy; print(numpy.__version__)"
# If needed in this venv
.\.venv\Scripts\python.exe -m pip install "numpy==2.5.4"
.\.venv\Scripts\python.exe scripts/setup-maps.py --output examples/maps/assets/world

.\bin\vt.cmd map-render examples/maps/croatia.json --at 8.5 -o croatia-frame.png --print-json
.\bin\vt.cmd map-render examples/maps/croatia.json -o croatia.mp4 --print-json
.\bin\vt.cmd map-render examples/maps/mongol-empire.json --start 38 --end 44 --width 640 -o west-preview.mp4 --print-json
```

Use a fresh output path, or pass `--overwrite` to keep a backup of the old export. Ranges use the source scene clock and snap to frames. A PNG at a given time shows the frame containing it. `--audio` takes an optional local track aligned to scene time zero and trims or pads it to the rendered range. Progress goes to stderr. The result includes the actual start, end, frame count, and media probe.

### Add narration

Supply your soundtrack with `vt map-render examples/maps/mongol-empire.json --audio narration.wav -o narrated.mp4 --print-json`. The timing and [geographic sources](../examples/maps/MONGOL_SOURCES.md) are included for review.

## Recipe fields

All paths resolve against the recipe folder. Coordinates are WGS84 `[longitude, latitude]` in degrees. Polygon and MultiPolygon geometries can be provided bare or inside a GeoJSON Feature or FeatureCollection. Use the example recipes as starting points.

| Field | Use |
| --- | --- |
| `title`, `subtitle`, `note` | Film title, opening strap, and small on-screen map note. |
| `duration`, `width`, `height`, `fps` | Duration ends on a frame boundary. Dimensions are even, from 320 × 180 to 1920 × 1080. FPS is an integer from 1 to 60. |
| `base` | Required `land` GeoJSON. Optional `lakes`, `terrain` global equirectangular image, and `countries` outlines. Omit modern borders from historical scenes. |
| `base.detail_bounds` | Optional regional texture window `[west, south, east, north]` of up to 90° on each axis. Keep the window around the close-shot area and use the global texture for an antimeridian crossing. |
| `layers` | A list of unique `id` values and local GeoJSON `source`, `color` in `#RRGGBB`, optional `opacity` from 0 to 1 and optional case-insensitive `feature` selector (feature ID, `ADM0_A3`, `ISO_A3`, or `NAME`). |
| `chapters` | Each chapter starts at `at` and runs to the next one. Set `date`, `title`, `detail`, `layout` (`title` or `chapter`), active layer IDs, and legend entries with label and color. Set `frontier` seconds to advance and retreat from the previous chapter's geometry. Legacy recipes can use `blend` for a crossfade. |
| `chapter.camera` | Ordered absolute-time poses beginning at the chapter start. Set `lon`, `lat`, and camera `distance` in Earth radii above the focus point. Try 2.4 for a globe view, .65 for a region, .10 for a close-up. Optional `pitch` tilts away from nadir and `roll` rotates the frame. |
| `chapter.labels` | `text`, `coordinates`, optional `kind` (`city` or `region`), `align` (`left` or `right`), and absolute `at` time. Earlier labels have priority when labels overlap. |
| `chapter.routes` | Geographic `coordinates` with at least two points and absolute reveal `start` and `end`. Optional `color` and boolean `dashed`. Waypoints follow great-circle segments. |

## Source and review workflow

1. Establish which dates and places carry the story. Record the source and historical meaning of each layer, including distinctions between campaigns, direct control, tributaries, and approximate influence.
2. Reuse the offline basemap, choose a focal point per shot, and keep important labels away from the title area. Keyframe the camera and make fills and route timing explicit.
3. Render a still at the start and end of each shot. Render a short range across major state or camera changes. Confirm the same moment matches between still and range.
4. Render the complete sequence, probe duration and audio, and inspect key frames and transitions. Use the MP4 as a clip in a regular Video Tools project if it needs additional narration, footage, or assembly.

`frontier` advances a contour through changed ground based on its distance to the old and new boundaries. Shared territory remains filled. The outline follows the current contour, and outgoing edges retreat across lost areas. The intermediate geometry is an illustration, with exact authored snapshots at the endpoints.

The basemap is [Natural Earth II with shaded relief](https://www.naturalearthdata.com/downloads/50m-raster-data/50m-natural-earth-2/) and Natural Earth v5.1.2 vectors. [Natural Earth terms](https://www.naturalearthdata.com/about/terms-of-use/).
