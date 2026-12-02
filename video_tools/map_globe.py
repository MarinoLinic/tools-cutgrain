"""Texture preparation and projection for the offline map renderer."""

import json
import math
from functools import lru_cache

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

WORLD_BOUNDS = (-180, -90, 180, 90)


def features(path):
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"GeoJSON must be an object: {path.name}")
    if raw.get("type") == "FeatureCollection":
        return raw["features"]
    if raw.get("type") == "Feature":
        return [raw]
    return [{"geometry": raw}]


def rings(item):
    geometry = item.get("geometry") or {}
    kind = geometry.get("type")
    if kind == "Polygon":
        yield geometry["coordinates"]
    elif kind == "MultiPolygon":
        yield from geometry["coordinates"]
    elif kind is not None:
        raise ValueError(f"Map areas must be Polygon or MultiPolygon, got {kind}")


def wrap_near(value, reference):
    return reference + (value - reference + 180) % 360 - 180


def world_ring(ring, align=None):
    if len(ring) < 4:
        raise ValueError("A GeoJSON polygon ring needs at least four positions")
    points = []
    last = ring[0][0] if align is None else align
    for point in ring:
        lon, lat = point[:2]
        if not -180 <= lon <= 180 or not -90 <= lat <= 90:
            raise ValueError("GeoJSON positions must use WGS84 longitude and latitude")
        # Preserve explicitly split poles/dateline edges, otherwise use the nearest meridian.
        if abs(lon - last) != 360 or abs(lat) != 90:
            last = wrap_near(lon, last)
        else:
            last = lon
        points.append((last, lat))
    return points


def paint_polygons(target, items, value=255, *, outline=False, bounds=WORLD_BOUNDS):
    draw = ImageDraw.Draw(target)
    width, height = target.size
    west, south, east, north = bounds
    xscale, yscale = width / (east-west), height / (north-south)
    for item in items:
        for polygon in rings(item):
            if not polygon:
                continue
            exterior = world_ring(polygon[0])
            xmin, xmax = min(x for x, _ in exterior), max(x for x, _ in exterior)
            if min(y for _, y in exterior) > north or max(y for _, y in exterior) < south:
                continue
            paths = [exterior] + [world_ring(ring, exterior[0][0]) for ring in polygon[1:]]
            for tile in range(math.ceil((west-xmax)/360), math.floor((east-xmin)/360) + 1):
                dx = tile * 360
                if xmin + dx >= east or xmax + dx < west:
                    continue
                for i, path in enumerate(paths):
                    points = [((x + dx - west) * xscale, (north - y) * yscale) for x, y in path]
                    if outline:
                        draw.line(points, fill=value, width=max(1, width // 2600))
                    else:
                        draw.polygon(points, fill=value if not i else 0)


def distance_to(seeds, wrap):
    """Distance to a mask in grid cells. Longitude wraps across the global seam."""
    h, w = seeds.shape
    far = h + 2 * w
    cost = np.where(seeds, 0, far).astype(np.int32)
    if wrap:
        cost = np.tile(cost, (1, 3))
    x = np.arange(cost.shape[1], dtype=np.int32)
    left = np.minimum.accumulate(cost - x, axis=1) + x
    right = np.minimum.accumulate((cost + x)[:, ::-1], axis=1)[:, ::-1] - x
    cost = np.minimum(left, right)
    if wrap:
        cost = cost[:, w:2*w]
    y = np.arange(h, dtype=np.int32)[:, None]
    top = np.minimum.accumulate(cost - y, axis=0) + y
    bottom = np.minimum.accumulate((cost + y)[::-1], axis=0)[::-1] - y
    return np.minimum(top, bottom).astype(np.float32)


def frontier_arrival(before, after, wrap):
    """Give each changed cell one crossing time; coverage never alpha-blends."""
    arrival = np.full(before.shape, .5, dtype=np.float32)
    old_distance, new_distance = {}, {}
    growing_from = before != 0
    retreating_to = after != 0
    for old in np.unique(before):
        for new in np.unique(after):
            if old == new:
                continue
            region = (before == old) & (after == new)
            if not region.any():
                continue
            if old not in old_distance:
                old_distance[old] = distance_to(before != old if old else growing_from, wrap)
            if new not in new_distance:
                new_distance[new] = distance_to(after != new if new else retreating_to, wrap)
            a, b = old_distance[old][region], new_distance[new][region]
            if not old and not growing_from.any():
                arrival[region] = 1 - b / (1 + b.max())
            elif not new and not retreating_to.any():
                arrival[region] = a / (1 + a.max())
            else:
                arrival[region] = a / (a + b)
    return arrival


class World:
    def __init__(self, scene, bounds=WORLD_BOUNDS, shared=None):
        self.scene = scene
        base = scene["base"]
        self.bounds = bounds
        west, south, east, north = bounds
        scale = 12 if bounds == WORLD_BOUNDS else min(180, 3200 / max(east-west, north-south))
        size = max(2, round((east-west)*scale)), max(2, round((north-south)*scale))
        self.size = size
        self.features = {} if shared is None else shared
        self.texture = lru_cache(maxsize=3)(self._texture)
        self.surface = lru_cache(maxsize=3)(self._surface)
        self.arrivals = lru_cache(maxsize=2)(self._arrivals)
        self.frontiers = any(chapter["frontier"] for chapter in scene["chapters"])
        self.styles = {(layer["color"], layer["opacity"]): i
                       for i, layer in enumerate(scene["layers"].values(), 1)}
        self.edges = np.zeros((len(scene["layers"]) + 1, 3), np.uint8)
        for (tint, opacity), index in self.styles.items():
            self.edges[index] = [round(min(255, c * .8 + 52) * opacity) for c in tint]
        self.land = Image.new("L", size)
        paint_polygons(self.land, self.read(base["land"]), bounds=bounds)
        if "lakes" in base:
            paint_polygons(self.land, self.read(base["lakes"]), 0, bounds=bounds)
        with Image.open(base["terrain"]) if "terrain" in base else Image.new("RGB", size, "#969A79") as source:
            sw, sh = source.size
            crop = ((west+180)*sw/360, (90-north)*sh/180, (east+180)*sw/360, (90-south)*sh/180)
            relief = source.convert("RGB").resize(size, Image.Resampling.LANCZOS, box=crop)
        # The tinted terrain keeps its original relief and natural variation.
        gray = relief.convert("L")
        rock = Image.blend(relief, Image.merge("RGB", (gray, gray, gray)), .45)
        land = Image.blend(rock, Image.new("RGB", size, "#544A3B"), .22)
        ocean = Image.new("RGB", size, "#1B3947")
        self.base = Image.composite(land, ocean, self.land)
        if "countries" not in base:
            graticule = Image.new("L", size)
            draw = ImageDraw.Draw(graticule)
            for lon in range(-180, 180, 15):
                x = (lon-west)*size[0]/(east-west)
                draw.line((x, 0, x, size[1]), fill=50)
            for lat in range(-75, 90, 15):
                y = (north-lat)*size[1]/(north-south)
                draw.line((0, y, size[0], y), fill=50)
            self.base.paste("#405156", mask=graticule)
        if "countries" in base:
            paint_polygons(self.base, self.read(base["countries"]), "#6D695E", outline=True, bounds=bounds)
        self.relief = self.base.convert("L")
        for layer in scene["layers"].values():
            self.select(layer)

    def read(self, path):
        if path not in self.features:
            self.features[path] = features(path)
        return self.features[path]

    def select(self, layer):
        items = self.read(layer["source"])
        if layer["feature"]:
            match = layer["feature"].casefold()
            selected = []
            for item in items:
                properties = item.get("properties") or {}
                values = [item.get("id")] + [properties.get(key) for key in ("ISO_A3", "ADM0_A3", "NAME")]
                if any(value is not None and str(value).casefold() == match for value in values):
                    selected.append(item)
            items = selected
        if not items:
            raise ValueError(f"No matching map features for {layer['feature']!r} in {layer['source'].name}")
        return items

    def _paint(self, identifiers, with_edges):
        result = self.base.copy()
        owners = None if with_edges else Image.new("L", self.size)
        for identifier in identifiers:
            layer = self.scene["layers"][identifier]
            mask = Image.new("L", self.size)
            paint_polygons(mask, self.select(layer), bounds=self.bounds)
            tint = layer["color"]
            # Multiply the tint by underlying relief, then mix with the neutral basemap.
            fill = Image.merge("RGB", tuple(self.relief.point([round(c * (.38 + .62 * i / 255))
                                                              for i in range(256)]) for c in tint))
            clipped = ImageChops.multiply(mask, self.land)
            result.paste(fill, mask=clipped.point(lambda value: round(value * layer["opacity"])))
            if with_edges:
                edge = ImageChops.subtract(clipped, clipped.filter(ImageFilter.MinFilter(3)))
                edge = edge.point(lambda value: round(value * layer["opacity"]))
                result.paste(tuple(min(255, round(c * .8 + 52)) for c in tint), mask=edge)
            elif layer["opacity"]:
                owners.paste(self.styles[(tint, layer["opacity"])], mask=clipped)
        return np.asarray(result), None if owners is None else np.asarray(owners)

    def _texture(self, identifiers):
        return self._paint(identifiers, True)[0]

    def _surface(self, identifiers):
        return self._paint(identifiers, False)

    def _arrivals(self, previous, current):
        ow, oh = self.size
        scale = min(1, 1440 / max(ow, oh))
        size = max(2, round(ow * scale)), max(2, round(oh * scale))
        before = self.surface(previous)[1]
        after = self.surface(current)[1]
        masks = [np.asarray(Image.fromarray(arr).resize(size, Image.Resampling.NEAREST))
                 for arr in (before, after)]
        return frontier_arrival(*masks, self.bounds == WORLD_BOUNDS)

    def sample_surface(self, current, previous, fraction, ty, tx):
        rgb, owners = self.surface(current)
        colors, ids = rgb[ty, tx], owners[ty, tx]
        if current != previous and fraction < 1:
            before, old = self.surface(previous)
            arrival = self.arrivals(previous, current)
            h, w = arrival.shape
            ow, oh = self.size
            keep = fraction < arrival[ty*h//oh, tx*w//ow]
            colors[keep] = before[ty[keep], tx[keep]]
            ids[keep] = old[ty[keep], tx[keep]]
        return colors, ids


def pose(keyframes, t):
    for before, after in zip(keyframes, keyframes[1:]):
        if t < after[0]:
            u = max(0, (t - before[0]) / (after[0] - before[0]))
            u = u * u * (3 - 2 * u)
            _, lon, lat, distance, pitch, roll = before
            _, other_lon, other_lat, other_distance, other_pitch, other_roll = after
            return (lon + (wrap_near(other_lon, lon) - lon) * u,
                    lat + (other_lat - lat) * u,
                    distance * (other_distance / distance) ** u,
                    pitch + (other_pitch - pitch) * u,
                    roll + (wrap_near(other_roll, roll) - roll) * u)
    return keyframes[-1][1:]


def point(lon, lat):
    lon, lat = math.radians(lon), math.radians(lat)
    return np.array([math.sin(lon) * math.cos(lat), math.sin(lat), math.cos(lon) * math.cos(lat)],
                    dtype=np.float32)


class Camera:
    def __init__(self, values, size):
        lon, lat, distance, pitch, roll = values
        self.width, self.height = size
        self.cx, self.cy = self.width * .5, self.height * .48
        self.focal = (self.height / 2) / math.tan(math.radians(20))
        radial, east = point(lon, lat), point(lon + 90, 0)
        north = np.cross(radial, east)
        pitch, roll = math.radians(pitch), math.radians(roll)
        self.forward = radial * math.cos(pitch) - north * math.sin(pitch)
        up = north * math.cos(pitch) + radial * math.sin(pitch)
        self.right = east * math.cos(roll) + up * math.sin(roll)
        self.up = up * math.cos(roll) - east * math.sin(roll)
        self.eye = radial + distance * self.forward

    def project(self, world):
        ray = world - self.eye
        depth = -np.dot(ray, self.forward)
        if depth <= 0 or np.dot(world, self.eye) < .99995:
            return None
        return (self.cx + self.focal * float(np.dot(ray, self.right)) / depth,
                self.cy - self.focal * float(np.dot(ray, self.up)) / depth)


class Globe:
    def __init__(self, world, size):
        self.world = world
        self.detail = None
        if bounds := world.scene["base"].get("detail_bounds"):
            self.detail = World(world.scene, bounds, shared=world.features)
        self.sample_positions = lru_cache(maxsize=2)(self._sample_positions)
        self.width, self.height = size
        y, x = np.ogrid[:self.height, :self.width]
        focal = (self.height / 2) / math.tan(math.radians(20))
        self.x = ((x + .5 - self.width * .5) / focal).astype(np.float32)
        self.y = ((self.height * .48 - y - .5) / focal).astype(np.float32)
        self.length2 = self.x ** 2 + self.y ** 2 + 1
        rng = np.random.default_rng(35191)
        haze = np.clip(1 - ((x / self.width - .53) ** 2 + (y / self.height - .36) ** 2), 0, 1)
        noise = rng.random((self.height, self.width), dtype=np.float32) * 2
        self.sky = (np.array([5, 12, 18]) + haze[..., None] * np.array([8, 12, 15]) + noise[..., None]).astype(np.uint8)
        for sx, sy in zip(rng.integers(self.width, size=125), rng.integers(self.height, size=125)):
            self.sky[sy, sx] += rng.integers(6, 48, dtype=np.uint8)

    def _sample_positions(self, values):
        camera = Camera(values, (self.width, self.height))
        eye = camera.eye
        b = np.dot(eye, camera.right) * self.x + np.dot(eye, camera.up) * self.y - np.dot(eye, camera.forward)
        discriminant = b*b - self.length2 * (np.dot(eye, eye) - 1)
        visible = (discriminant >= 0) & (b < 0)
        row, col = np.nonzero(visible)
        light = np.sqrt(discriminant[visible])
        t = (-b[visible] - light) / self.length2[visible]
        x, y = self.x[0, col], self.y[row, 0]
        wx, wy, wz = [eye[i] + t * (x * camera.right[i] + y * camera.up[i] - camera.forward[i])
                      for i in range(3)]
        tw, th = self.world.size
        lon = np.rad2deg(np.arctan2(wx, wz))
        lat = np.rad2deg(np.arcsin(np.clip(wy, -1, 1)))
        tx = ((lon + 180) * (tw / 360)).astype(np.int32) % tw
        ty = np.clip(((90 - lat) * (th / 180)).astype(np.int32), 0, th-1)
        shade = (.69 + .31 * np.clip(1.2 * light, 0, 1))[:, None]
        rim = (np.maximum(0, 1 - 2.7 * light) ** 2)[:, None] * np.array([14, 36, 45], dtype=np.float32)
        detail = None
        if self.detail:
            west, south, east, north = self.detail.bounds
            region = (lon > west) & (lon < east) & (lat > south) & (lat < north)
            u, v = lon[region], lat[region]
            dw, dh = self.detail.size
            rx = np.minimum(dw - 1, ((u - west) * (dw / (east-west))).astype(np.int32))
            ry = np.minimum(dh - 1, ((north - v) * (dh / (north-south))).astype(np.int32))
            fade = np.minimum(np.minimum(u-west, east-u), np.minimum(v-south, north-v))
            detail = region, ry, rx, np.minimum(1, fade * 2)[:, None]
        return row, col, ty, tx, shade, rim, detail

    def sample(self, identifiers, ty, tx, detail):
        rgb = self.world.texture(identifiers)[ty, tx]
        if detail:
            region, ry, rx, fade = detail
            rgb[region] = rgb[region] * (1 - fade) + self.detail.texture(identifiers)[ry, rx] * fade
        return rgb

    def frame(self, values, current, previous, mix, advance=1):
        row, col, ty, tx, shade, rim, detail = self.sample_positions(values)
        if self.world.frontiers and mix == 1:
            rgb, ids = self.world.sample_surface(current, previous, advance, ty, tx)
            if detail:
                region, ry, rx, fade = detail
                close_rgb, close_ids = self.detail.sample_surface(current, previous, advance, ry, rx)
                rgb[region] = rgb[region] * (1 - fade) + close_rgb * fade
                ids[region] = np.where(fade[:, 0] > .5, close_ids, ids[region])
            grid = np.zeros((self.height, self.width), dtype=np.uint8)
            grid[row, col] = ids
            edge = np.zeros_like(grid, dtype=bool)
            edge[1:, :] |= grid[1:, :] != grid[:-1, :]
            edge[:-1, :] |= grid[:-1, :] != grid[1:, :]
            edge[:, 1:] |= grid[:, 1:] != grid[:, :-1]
            edge[:, :-1] |= grid[:, :-1] != grid[:, 1:]
            boundary = edge[row, col] & (ids != 0)
            rgb[boundary] = (rgb[boundary].astype(np.uint16) + self.world.edges[ids[boundary]].astype(np.uint16)) // 2
        else:
            rgb = self.sample(current, ty, tx, detail)
            if current != previous and mix < 1:
                rgb = rgb * mix + self.sample(previous, ty, tx, detail) * (1 - mix)
        out = self.sky.copy()
        out[row, col] = np.clip(rgb * shade + rim, 0, 255)
        return Image.fromarray(out)
