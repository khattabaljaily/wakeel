"""A presentation on the company's own template from the identity studio. The library plans and lays out the slides; here the four
studio backgrounds are put behind them: the cover, section and closing slides take their words in the areas the design keeps clear,
and the content slides are drawn inside the content area. Nothing here calls a model."""
import io
import re

from enjaz_docai import deck_layout, deck_pptx, deck_preview, languages
from PIL import Image, ImageStat

W, H = deck_layout.W, deck_layout.H
NAMES = ('slide-cover', 'slide-section', 'slide-content', 'slide-closing')
# the plain areas the designer is told to keep (apps.brand.designer), for a right-to-left deck; mirrored otherwise
AREAS = {'title': (340, 170, 540, 200), 'section': (340, 210, 540, 120), 'closing': (180, 200, 600, 140)}
BODY_TOP, BODY_BOTTOM = 160, 460                      # the content area of the studio's content slide
FOOTER_Y = 495                                        # the library's own footer starts below this


def _light(png, box):
    x, y, w, h = box
    with Image.open(io.BytesIO(png)) as im:
        scale = im.width / W
        area = im.convert('L').crop((int(x * scale), int(y * scale), int((x + w) * scale), int((y + h) * scale)))
        return ImageStat.Stat(area).mean[0] >= 140


def _words(name, s, identity, art, rtl, theme):
    x, y, w, h = AREAS[name]
    if not rtl:
        x = W - x - w
    ink = theme['ink'] if _light(art, (x, y, w, h)) else '#FFFFFF'
    align = 'center' if name == 'closing' else 'end' if rtl else 'start'
    text = deck_layout.text
    if name == 'section':
        return [text(x, y, w, h, [s['title']], 44, 22, ink, bold=True, align=align, anchor='middle', lh=1.2)]
    items = [text(x, y, w, h * 0.62, [s['title']], 48, 22, ink, bold=True, align=align, anchor='bottom', lh=1.2)]
    second = s.get('subtitle') if name == 'title' else s.get('text')
    contact = '   ·   '.join(identity.get(k) for k in ('website', 'email', 'phone') if identity.get(k)) if name == 'closing' else ''
    if second:
        items.append(text(x, y + h * 0.66, w, h * (0.17 if contact else 0.34), [second], 20, 12, ink, align=align, lh=1.35))
    if contact:                                      # its own box: a long address must not shrink the line above it
        items.append(text(x, y + h * 0.84, w, h * 0.16, [contact], 15, 11, ink, align=align, lh=1.3))
    return items


def _inside_content(item):
    """A content slide item moved into the studio's content area (the title stays; the body is drawn a little smaller)."""
    if item['y'] < deck_layout.CONTENT_TOP - 10:
        return item
    k = (BODY_BOTTOM - BODY_TOP) / (deck_layout.CONTENT_BOTTOM - deck_layout.CONTENT_TOP)
    item = dict(item, y=BODY_TOP + (item['y'] - deck_layout.CONTENT_TOP) * k, h=item['h'] * k)
    if item['t'] == 'text':
        item.update(size=item['size'] * k, used=item['used'] * k, indent=item['indent'] * k)
    elif item['t'] == 'table':
        item['size'] = item['size'] * k
    return item


def apply(slides, deck, identity, art, theme, rtl):
    """`slides` as the library built them (already mirrored), on the studio's backgrounds `art` {name: PNG bytes}."""
    plain_light = _light(art['slide-content'], (60, BODY_TOP, 840, BODY_BOTTOM - BODY_TOP))
    out = []
    for slide, s in zip(slides, deck['slides']):
        layout = slide['layout']
        if layout in AREAS:
            picture = art[{'title': 'slide-cover', 'section': 'slide-section', 'closing': 'slide-closing'}[layout]]
            items = _words(layout, s, identity, picture, rtl, theme)
        elif plain_light:                              # the library writes dark on light: a dark content design is not used
            picture = art['slide-content']
            items = [_inside_content(i) for i in slide['items'] if i['y'] < FOOTER_Y]
        else:
            out.append(slide)
            continue
        out.append(dict(slide, items=[deck_layout.image(0, 0, W, H, picture)] + items))
    return out


def _dark_first(identity):
    """The library draws its words in the primary colour: when that one is light (an orange) and the second dark (a navy),
    they change places, so the text is the dark one and the light one is the accent."""
    first, second = identity.get('primary') or '', identity.get('secondary') or ''
    if re.fullmatch(r'#[0-9a-fA-F]{6}', first) and re.fullmatch(r'#[0-9a-fA-F]{6}', second) \
            and deck_layout.luminance(second) < deck_layout.luminance(first):
        return {**identity, 'primary': second, 'secondary': first}
    return identity


def render(deck, *, language, identity, author, art):
    rtl = languages.is_rtl(language)
    identity = _dark_first(identity)
    slides, theme = deck_layout.build(deck, {k: v for k, v in identity.items() if k != 'logo'}, rtl=rtl)
    slides = apply(slides, deck, identity, art, theme, rtl)
    return {'pptx': deck_pptx.write(slides, rtl=rtl, font=theme['font'], title=deck['title'], author=author),
            'pdf': deck_preview.pdf(slides, rtl=rtl, lang=language)}
