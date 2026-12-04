"""The presentation template: the AI designs four slide backgrounds (apps.brand.designer), and this puts them into a PowerPoint
file with real text boxes over the areas the design was told to keep clear, so the company types into it."""
import io

from PIL import Image, ImageStat
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Pt

# The slide is 960 x 540 design pixels. Boxes are (x, y, width, height) for a right-to-left deck; a left-to-right one is mirrored.
BOXES = {'slide-cover': [(340, 170, 540, 130, 40, 'title'), (340, 310, 540, 60, 20, 'sub')],
         'slide-section': [(340, 210, 540, 120, 34, 'title')],
         'slide-content': [(60, 45, 840, 80, 28, 'title'), (60, 160, 840, 300, 18, 'body')],
         'slide-closing': [(180, 200, 600, 140, 36, 'title')]}
TEXTS = {'ar': {'title': 'عنوان الشريحة', 'sub': 'سطر تعريفي قصير', 'body': 'اكتب النقاط هنا'},
         'en': {'title': 'Slide title', 'sub': 'A short line about it', 'body': 'Write your points here'}}
PX = 12700                       # EMU per design pixel: 960 px = 13.333 inches


def _ink(png, box):
    """White or near-black, by how dark the design is under the box."""
    x, y, w, h = box
    with Image.open(io.BytesIO(png)) as im:
        scale = im.width / 960
        area = im.convert('L').crop((int(x * scale), int(y * scale), int((x + w) * scale), int((y + h) * scale)))
        return RGBColor(0xFF, 0xFF, 0xFF) if ImageStat.Stat(area).mean[0] < 140 else RGBColor(0x17, 0x1B, 0x26)


def build(shots, rtl, font):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Emu(960 * PX), Emu(540 * PX)
    words = TEXTS['ar' if rtl else 'en']
    for name, boxes in BOXES.items():
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_picture(io.BytesIO(shots[name]), 0, 0, deck.slide_width, deck.slide_height)
        for x, y, w, h, size, kind in boxes:
            if not rtl:
                x = 960 - x - w
            frame = slide.shapes.add_textbox(x * PX, y * PX, w * PX, h * PX).text_frame
            frame.word_wrap = True
            frame.vertical_anchor = MSO_ANCHOR.TOP if kind == 'body' else MSO_ANCHOR.MIDDLE
            paragraph = frame.paragraphs[0]
            paragraph.alignment = PP_ALIGN.CENTER if name == 'slide-closing' else (PP_ALIGN.RIGHT if rtl else PP_ALIGN.LEFT)
            if rtl:
                paragraph._p.get_or_add_pPr().set('rtl', '1')
            run = paragraph.add_run()
            run.text = words[kind]
            run.font.size, run.font.bold, run.font.name = Pt(size), kind == 'title', font
            run.font.color.rgb = _ink(shots[name], (x, y, w, h))
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()
