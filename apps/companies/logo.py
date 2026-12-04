"""A logo is stored without a background: any white shown behind it is the page's own colour (owner, 2026-12-04)."""
import io

from PIL import Image, ImageDraw

NEAR_WHITE = 238


def remove_background(data):
    """The logo as a transparent PNG when it sits on a white ground; the same bytes when it is already transparent, sits on a
    coloured ground (that colour may be part of the mark), is only white, or cannot be read. Only white connected to the edges
    is removed."""
    try:
        with Image.open(io.BytesIO(data)) as source:
            im = source.convert('RGBA')
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return data
    if im.getchannel('A').getextrema()[0] < 255:
        return data
    w, h = im.size
    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    if not all(min(im.getpixel(c)[:3]) > NEAR_WHITE for c in corners):
        return data
    for seed in corners + [(w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]:
        pixel = im.getpixel(seed)
        if pixel[3] and min(pixel[:3]) > NEAR_WHITE:
            ImageDraw.floodfill(im, seed, (255, 255, 255, 0), thresh=40)
    if not im.getchannel('A').getbbox():
        return data
    out = io.BytesIO()
    im.save(out, 'PNG')
    return out.getvalue()
