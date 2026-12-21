"""Wakeel learns how each company wants its papers from the corrections its team makes to what the AI wrote. When a member
saves a document the AI wrote with a changed text, the changed passages are kept (before -> after), the latest few only.
The next time the AI writes a document for this company it sees them as the company's preferences (apps.companies.profile).
Nothing is distilled by another AI call: the examples themselves are the lesson, so it costs nothing and the team can read
and delete exactly what is used (the company page)."""
import difflib
import re

from django.utils import timezone

KEEP = 8                   # the latest corrections the AI sees
PER_SAVE = 3               # passages kept from one save
MAX_CHARS = 240            # of each side of a passage
MIN_CHANGE = 0.97          # a fixed comma teaches nothing


def _sentences(text):
    return [s for s in re.split(r'(?<=[.!?؟。\n])\s+', (text or '').strip()) if s.strip()]


def passages(before, after):
    """[(before, after)] the passages that changed between two texts, sentence by sentence."""
    old, new = _sentences(before), _sentences(after)
    found = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        a, b = ' '.join(old[i1:i2]).strip(), ' '.join(new[j1:j2]).strip()
        if a and b and (re.sub(r'\W+', '', a) == re.sub(r'\W+', '', b)          # only spaces or punctuation
                        or difflib.SequenceMatcher(None, a, b).ratio() >= MIN_CHANGE):
            continue
        found.append((a[:MAX_CHARS], b[:MAX_CHARS]))
    return found[:PER_SAVE]


def record(company, document, before_subject, before_body):
    """After a member saved a document the AI wrote: keep what they changed. Returns how many passages were kept."""
    if not document.written_by_ai or document.has_fields:
        return 0
    found = passages(f'{before_subject}\n{before_body}', f'{document.subject}\n{document.body}')
    if not found:
        return 0
    now = timezone.now().isoformat(timespec='minutes')
    rows = [{'before': a, 'after': b, 'type': document.doc_type[:80], 'at': now} for a, b in found]
    company.paper_corrections = (rows + list(company.paper_corrections or []))[:KEEP]
    company.save(update_fields=['paper_corrections'])
    return len(rows)


def as_text(company):
    lines = []
    for row in company.paper_corrections or []:
        kind = f' ({row["type"]})' if row.get('type') else ''
        lines.append(f'- In a document{kind}: "{row["before"] or "(nothing)"}" became "{row["after"] or "(removed)"}"')
    return '\n'.join(lines)
