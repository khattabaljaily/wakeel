from django import template
from django.utils.safestring import mark_safe

from apps.content.models import Post

register = template.Library()

STATUS_CLASSES = {
    Post.Status.DRAFT: 'draft',
    Post.Status.REVIEW: 'review',
    Post.Status.APPROVED: 'approved',
    Post.Status.PUBLISHED: 'published',
}


@register.filter
def status_class(status):
    return STATUS_CLASSES.get(status, 'draft')


@register.simple_tag(takes_context=True)
def nav_active(context, *prefixes):
    path = context['request'].path
    return 'active' if any(path.startswith(p) for p in prefixes) else ''


@register.simple_tag(takes_context=True)
def nav_current(context, *prefixes):
    """aria-current for a sidebar link whose page is one of the prefixes."""
    path = context['request'].path
    return mark_safe(' aria-current="page"') if any(path.startswith(p) for p in prefixes) else ''


@register.simple_tag(takes_context=True)
def nav_group(context, *prefixes):
    """Classes that open the sidebar group holding the page being shown."""
    path = context['request'].path
    return 'open is-current' if any(path.startswith(p) for p in prefixes) else ''


@register.filter
def thousands(value):
    """12345 -> 12,345 (Django's intcomma adds no separator in the Arabic locale)."""
    try:
        return f'{int(value):,}'
    except (TypeError, ValueError):
        return value


@register.filter(name='abs')
def absolute(value):
    try:
        return abs(value)
    except TypeError:
        return value


@register.filter
def money(value, decimals=2):
    """Amounts in English digits with thousands separators and 2 decimals: 1234.5 -> 1,234.50.

    Kept precise where two decimals would hide the amount: a non-zero value under 0.01 (a single AI call
    often costs a fraction of a cent) shows up to 4 decimals, and `decimals` allows more for unit prices
    (money:4 -> 0.022 stays 0.022). Trailing zeros beyond the second decimal are dropped.
    """
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    places = int(decimals)
    if number and abs(number) < 0.01:
        places = max(places, 4)
    text = f'{number:,.{places}f}'
    if places > 2:
        whole, _, fraction = text.partition('.')
        text = f'{whole}.{fraction.rstrip("0").ljust(2, "0")}'
    return text


@register.simple_tag
def inbox_count(company):
    """Comments awaiting an answer, for the sidebar badge."""
    if not company:
        return 0
    from apps.inbox.models import InboxItem
    return InboxItem.objects.filter(company=company, status=InboxItem.Status.NEW).exclude(category=InboxItem.Category.SPAM).count()


_REVERSE = {}


def _reverse(language):
    """{translated text: source text} of one interface language (built once per process)."""
    if language not in _REVERSE:
        from django.utils.translation import trans_real
        catalog = trans_real.translation(language)._catalog
        _REVERSE[language] = {str(v): k for k, v in catalog.items() if isinstance(k, str) and v}
    return _REVERSE[language]


@register.filter
def in_reader_language(text):
    """A message saved in the language of whoever started the work (a failed job's reason), shown in the reader's language when it
    is one of the app's own texts (Khattab Test KT-25). Anything else is shown as it was saved."""
    from django.conf import settings
    from django.utils.translation import gettext
    if not text:
        return text
    for code, _name in settings.INTERFACE_LANGUAGES:
        source = _reverse(code).get(str(text))
        if source:
            return gettext(source)
    return text
