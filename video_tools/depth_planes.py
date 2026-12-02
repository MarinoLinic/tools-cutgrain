"""Defocus a registered scene plate with an object matte or a depth map."""

from pathlib import Path
import os
from uuid import uuid4

from PIL import Image, ImageChops, ImageFilter


def defocus(plate, softness, radius):
    """Use an L-mode map of lens softness, from sharp black to soft white."""
    if softness.mode != "L" or softness.size != plate.size:
        raise ValueError("The lens map must be grayscale and match the complete plate")
    if radius <= 0:
        return plate.copy()
    return Image.composite(plate.filter(ImageFilter.GaussianBlur(radius)), plate, softness)


def behind_matte(plate, foreground, radius):
    """Soften the far plane without bleeding the retained subject's ink into it."""
    if foreground.mode != "L" or foreground.size != plate.size or plate.mode != "RGB":
        raise ValueError("Use an RGB plate and an equally sized grayscale foreground matte")
    if radius <= 0:
        return plate.copy()
    focus = foreground.filter(ImageFilter.GaussianBlur(.65))
    # Blur premultiplied background channels and divide by the valid sample
    # mass. The sharp leaf cannot leave a colored halo around its outline.
    back = ImageChops.invert(foreground)
    kernel = ImageFilter.GaussianBlur(radius)
    weight = back.filter(kernel).tobytes()
    layers = []
    for channel in plate.split():
        values = ImageChops.multiply(channel, back).filter(kernel).tobytes()
        original = channel.tobytes()
        normalized = bytes(min(255, round(255*v/w)) if w >= 12 else local
                           for v,w,local in zip(values,weight,original,strict=True))
        layers.append(Image.frombytes("L",plate.size,normalized))
    return Image.composite(plate, Image.merge("RGB", layers), focus)


def focus_plate(source, map_path, output, radius, foreground=False):
    """Publish a defocused still, leaving the original and registration map intact."""
    source,map_path,output = Path(source).resolve(strict=True),Path(map_path).resolve(strict=True),Path(output).resolve()
    if output.suffix.lower() != ".png":
        raise ValueError("Focus plates are saved as PNG")
    if output.exists():
        raise FileExistsError(output)
    with Image.open(source) as picture, Image.open(map_path) as guide:
        plate = picture.convert("RGB")
        mask = guide.convert("L")
        result = (behind_matte if foreground else defocus)(plate,mask,radius)
    output.parent.mkdir(parents=True,exist_ok=True)
    stage = output.with_name(f".{output.stem}-{uuid4().hex[:10]}.png")
    with stage.open("xb") as stream:
        result.save(stream,format="PNG")
    with Image.open(stage) as saved:
        if saved.size != plate.size:
            raise ValueError("Staged focus plate has the wrong size")
        saved.verify()
    os.link(stage,output)
    stage.unlink()
    return {"status":"saved","files":[str(output)],"width":result.width,"height":result.height}
