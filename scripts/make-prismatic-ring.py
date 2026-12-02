"""Generate the eleven-frame transparent Video Tools prismatic ring graphic."""
import argparse
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from video_tools import engine

width, height, count, fps = 640, 360, 11, 24
palette = [(242, 139, 224), (255, 168, 88), (120, 177, 255),
           (155, 255, 140), (250, 213, 109), (255, 148, 200)]
points = [i * 2 * math.pi / 176 for i in range(177)]


def mask_for(points_xy, alpha, width, blur, size):
    mask = Image.new("L", size)
    paint = ImageDraw.Draw(mask)
    for i, (p, q) in enumerate(zip(points_xy, points_xy[1:])):
        value = int(255 * min(1, max(0, alpha[i])))
        if value > 0:
            paint.line((p, q), fill=value, width=width)
    if blur:
        mask = mask.filter(ImageFilter.GaussianBlur(blur))
    return mask


def paint_stroke(layer, coordinates, level, color, core_width, extent, glow):
    light = Image.new("RGBA", layer.size, (*color, 0))
    light.putalpha(mask_for(coordinates, [v * glow for v in level], extent, extent * .38, layer.size))
    layer.alpha_composite(light)
    light = Image.new("RGBA", layer.size, (*color, 0))
    light.putalpha(mask_for(coordinates, [v * .66 for v in level], core_width * 2, core_width * .49, layer.size))
    layer.alpha_composite(light)
    pastel = tuple(round(value * .68 + 255 * .32) for value in color)
    light = Image.new("RGBA", layer.size, (*pastel, 0))
    light.putalpha(mask_for(coordinates, level, core_width, .8, layer.size))
    layer.alpha_composite(light)


def make_frame(frame):
    phase = (frame + .5) / count
    level = min(1., phase / .18, (1 - phase) / .24)
    layer = Image.new("RGBA", (width, height))
    rings = []
    for kind in ("outer", "inner", "strand"):
        xy, alpha, sides = [], [], []
        for theta in points:
            x, y = math.cos(theta), math.sin(theta)
            if kind in ("outer", "strand"):
                radius = 1 + .12 * math.sin(2 * theta + .4 - 3.8 * phase) + .078 * math.sin(5 * theta + 6.6 * phase)
                beam = level * (.11 + .89 * abs(math.cos(theta - 4.9 * phase)) ** 2.7)
                if kind == "strand":
                    radius += .11 + .04 * math.sin(3 * theta + 8 * phase)
                    beam *= .63 * max(0, math.cos(theta + 5.5 * phase)) ** 3
            else:
                radius = .765 + .085 * math.sin(2 * theta + 3.6 * phase + .8) + .045 * math.cos(3 * theta - 5.5 * phase)
                beam = level * (.28 + .72 * abs(math.sin(theta + 2.4 * phase + .5)) ** 2)
            drift = .020 * math.sin(phase * 5)
            xy.append((round((.5 + (.328 * x + .04 * y) * radius + drift) * width),
                       round((.48 + (.50 * y - .06 * x) * radius) * height)))
            alpha.append(beam)
            sides.append(.5 + .5 * math.cos(theta + 4 * phase))
        rings.append((xy, alpha, sides))
    (outer, light, sides), (inner, glow, _), (strand, wisp, _) = rings
    paint_stroke(layer, outer, [v * (1 - mix) for v, mix in zip(light, sides)], (119, 192, 255), 5, 29, .85)
    paint_stroke(layer, outer, [v * mix for v, mix in zip(light, sides)], (255, 188, 129), 4, 26, .82)
    paint_stroke(layer, inner, glow, palette[min(5, int(phase * 6))], 3, 19, .85)
    paint_stroke(layer, strand, wisp, (172, 231, 255), 2, 11, .61)
    return layer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Output PNG-in-MOV alpha clip")
    args = parser.parse_args()
    target = args.output.expanduser().resolve()
    if target.suffix.lower() != ".mov":
        parser.error("Choose a .mov output")
    if target.exists():
        parser.error(f"Output already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = engine.Runner().work / "prismatic-ring.mov"
    encode = [engine.executable("ffmpeg"), "-v", "error", "-nostdin", "-n", "-f", "rawvideo",
              "-pix_fmt", "rgba", "-s", f"{width}x{height}", "-framerate", str(fps), "-i", "-",
              "-threads", "1", "-c:v", "png", "-pix_fmt", "rgba", "-pred", "mixed",
              "-compression_level", "9", str(staged)]
    with subprocess.Popen(encode, stdin=subprocess.PIPE) as process:
        for frame in range(count):
            image = make_frame(frame)
            assert image.getpixel((width // 2, height // 2))[3] == 0
            assert image.getpixel((0, 0))[3] == 0
            process.stdin.write(image.tobytes())
        process.stdin.close()
        if process.wait():
            raise RuntimeError("FFmpeg could not encode the transparent ring")
    stream, = engine.probe(staged)["streams"]
    if stream.get("pix_fmt") != "rgba" or int(stream.get("nb_frames", 0)) != count:
        raise RuntimeError("FFmpeg output differs from the planned alpha layer")
    engine.publish(staged, target, expected=count / fps)
    print(target)


if __name__ == "__main__":
    main()
