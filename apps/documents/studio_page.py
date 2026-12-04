"""An invoice or a receipt designed in the identity studio, used as a document with its own design. The page is a whole A4 or A5
sheet with its places to fill written {{name}}. It is the AI's HTML, so it is never shown as HTML in the app: it is only printed to a
PDF, in a browser with scripts off and the network blocked. The values typed into it are escaped."""
import logging
from html import escape, unescape

from apps.brand import designer

from . import pdf as pdf_tools
from . import safehtml

logger = logging.getLogger(__name__)
LOGO_BLANKS = ('logo', 'logo_white')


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
    piece = next((name for name in ('invoice', 'receipt') if f'data-piece="{name}"' in body), '')
    try:
        logo, white = designer.prepare_logo(_logo_png(company))
        return designer.pdf(designer.assemble(fill(body, values, marks), logo, white), piece)
    except Exception as exc:
        logger.warning('The studio page could not be printed', exc_info=True)
        raise pdf_tools.PdfError(str(exc)) from exc
