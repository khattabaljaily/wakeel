"""Logo versions and icons made from the company's own logo by code: exact, instant, and no AI call."""
import io
import json

from PIL import Image


def _png(im):
    out = io.BytesIO()
    im.save(out, 'PNG')
    return out.getvalue()


def _rgb(value, fallback=(17, 24, 39)):
    try:
        return tuple(int(value.lstrip('#')[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, AttributeError):
        return fallback


def _dark(colours):
    """The darkest of the company colours that can carry a white logo, else ink."""
    usable = [c for c in map(_rgb, colours) if sum(c) < 300]
    return min(usable, key=sum) if usable else (17, 24, 39)


def _tint(logo, colour):
    out = Image.new('RGBA', logo.size, colour + (0,))
    out.putalpha(logo.getchannel('A'))
    return out


def _on(logo, size, ground=None, pad=0.14):
    """The logo centred in a box of `size`, its shape kept, on a ground colour or transparent."""
    w, h = size
    canvas = Image.new('RGBA', size, (ground + (255,)) if ground else (0, 0, 0, 0))
    scale = min(w * (1 - 2 * pad) / logo.width, h * (1 - 2 * pad) / logo.height)
    mark = logo.resize((max(1, round(logo.width * scale)), max(1, round(logo.height * scale))), Image.LANCZOS)
    canvas.alpha_composite(mark, ((w - mark.width) // 2, (h - mark.height) // 2))
    return canvas


def variants(logo_png, colours, premium):
    logo = Image.open(io.BytesIO(logo_png)).convert('RGBA')
    white, black, dark = _tint(logo, (255, 255, 255)), _tint(logo, (0, 0, 0)), _dark(colours)
    pad = round(max(logo.size) * 0.12)
    box = (logo.width + 2 * pad, logo.height + 2 * pad)
    plain = lambda mark, ground=None: _png(_on(mark, box, ground, pad / max(box)))
    files = {'preview-on-white.png': plain(logo, (255, 255, 255)), 'logo-transparent.png': plain(logo),
             'logo-white.png': plain(white), 'logo-on-dark.png': plain(white, dark), 'logo-black.png': plain(black)}
    if premium:
        files['logo-colour-on-light.png'] = plain(logo, (246, 246, 248))
        files['logo-square-1080.png'] = _png(_on(logo, (1080, 1080), (255, 255, 255), 0.2))
        files['logo-square-dark-1080.png'] = _png(_on(white, (1080, 1080), dark, 0.2))
    return files


def icons(logo_png, name, colours, premium):
    logo = Image.open(io.BytesIO(logo_png)).convert('RGBA')
    sizes = (16, 32, 48, 180, 192, 512) + ((64, 256) if premium else ())
    files = {f'icon-{s}.png': _png(_on(logo, (s, s), pad=0.04)) for s in sizes}
    files['apple-touch-icon.png'] = _png(_on(logo, (180, 180), (255, 255, 255)))
    ico = io.BytesIO()
    _on(logo, (48, 48), pad=0.02).save(ico, 'ICO', sizes=[(16, 16), (32, 32), (48, 48)])
    files['favicon.ico'] = ico.getvalue()
    entries = [{'src': f'/icon-{s}.png', 'sizes': f'{s}x{s}', 'type': 'image/png'} for s in (192, 512)]
    if premium:                 # kept inside the middle, so any launcher shape can cut it
        files['icon-maskable-512.png'] = _png(_on(logo, (512, 512), (255, 255, 255), 0.22))
        entries.append({'src': '/icon-maskable-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'})
    files['site.webmanifest'] = json.dumps({'name': name, 'icons': entries, 'background_color': '#FFFFFF',
                                            'theme_color': colours[0]}, ensure_ascii=False, indent=1).encode('utf-8')
    files['head-snippet.html'] = (b'<link rel="icon" href="/favicon.ico" sizes="any">\n<link rel="apple-touch-icon" href="/apple-touch-icon.png">\n'
                                  b'<link rel="manifest" href="/site.webmanifest">\n')
    return files
