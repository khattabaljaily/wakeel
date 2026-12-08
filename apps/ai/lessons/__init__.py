"""What Wakeel has learned from real work: one file per area, one short lesson a line starting with "- ". The lines are added to the
instructions of that area's AI. Add a lesson whenever a result is praised or rejected. General lessons only: never a client's name,
facts or words, because every company's work reads them."""
from pathlib import Path


def lessons(area):
    try:
        lines = Path(__file__).with_name(f'{area}.md').read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        return ''
    found = [line for line in lines if line.startswith('- ')]
    return '\n\nLessons from earlier work, to apply:\n' + '\n'.join(found) if found else ''
