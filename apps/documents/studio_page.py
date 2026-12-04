"""An invoice, receipt, envelope or file jacket designed in the identity studio, used as a document with its own design. The page is a whole A4 or A5
sheet with its places to fill written {{name}}. It is the AI's HTML, so it is never shown as HTML in the app: it is only printed to a
PDF, in a browser with scripts off and the network blocked. The values typed into it are escaped."""
import logging
from html import escape, unescape

from apps.brand import designer

from . import pdf as pdf_tools
from . import safehtml

logger = logging.getLogger(__name__)
LOGO_BLANKS = ('logo', 'logo_white')
PIECES = ('invoice', 'receipt', 'envelope', 'jacket-front', 'jacket-back')


def names(body: str) -> list:
    """The places to fill, in the order they appear."""
    return [n for n in safehtml.blank_names(body) if n not in LOGO_BLANKS]


def fill(body: str, values: dict | None = None, marks: bool = False) -> str:
    """The body with each place replaced by its value (or left empty); `marks` shows the names, for a template on show."""
    values = values or {}

    def put(match):
        name = unescape(match.group(1))
        if name in LOGO_BLANKS:
            return match.group(0)
        if marks:
            return f'<span style="background:#ede9fe;color:#5b21b6">{escape(name)}</span>'
        value = escape(str(values.get(name, '')).strip()).replace('{', '&#123;')        # a value can never be a blank itself
        return f'<bdi>{value}</bdi>' if value else ''
    return safehtml.BLANK.sub(put, body or '')


def to_pdf(company, body: str, values: dict | None = None, marks: bool = False) -> bytes:
    from apps.brand.service import _logo_png
    found = [name for name in PIECES if f'data-piece="{name}"' in body]          # a file jacket has two: front and back
    try:
        logo, white = designer.prepare_logo(_logo_png(company))
        html = designer.assemble(fill(body, values, marks), logo, white)
        pages = [designer.pdf(html, name) for name in found]
        return pages[0] if len(pages) == 1 else designer.join_pdfs(pages)
    except Exception as exc:
        logger.warning('The studio page could not be printed', exc_info=True)
        raise pdf_tools.PdfError(str(exc)) from exc
