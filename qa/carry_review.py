"""Re-test helper: carry an eye review over only where the sheet did not change.

    python carry_review.py <old ui dir> <new ui dir>

A sheet (sheets.py: shots of one engine/variant/screen folder, sorted, 6 per sheet, or 1 for the Chromium laptop) keeps
its line from <old>/reviewed.txt when it holds the same shots and every shot is pixel-identical to the reviewed one.
Every other sheet is listed in <new>/to_review.txt for a fresh look; <new>/reviewed.txt gets the carried lines only,
each marked "(carried from round 2: pixel-identical)". A finding noted on a carried sheet is kept as written: the
fixes changed pixels, so a sheet that still carries a finding is one the fix did not touch."""
import os, sys
from PIL import Image, ImageChops

old, new = sys.argv[1], sys.argv[2]
reviewed = {}
for line in open(os.path.join(old, 'reviewed.txt'), encoding='utf-8'):
    if '|' in line:
        name, note = line.split('|', 1)
        reviewed[name.strip()] = note.strip()


def sheets(ui):
    out, root = {}, os.path.join(ui, 'shots')
    for dirpath, _, files in sorted(os.walk(root)):
        pngs = sorted(f for f in files if f.endswith('.png'))
        if not pngs:
            continue
        tag = os.path.relpath(dirpath, root).replace(os.sep, '-')
        per = 1 if ('chromium' in tag and tag.endswith('-laptop')) else 6
        for k in range(0, len(pngs), per):
            out[f'{tag}-{k // per:03d}.png'] = [os.path.join(os.path.relpath(dirpath, root), p) for p in pngs[k:k + per]]
    return out


def same(a, b):
    try:
        x, y = Image.open(a).convert('RGB'), Image.open(b).convert('RGB')
    except FileNotFoundError:
        return False
    return x.size == y.size and ImageChops.difference(x, y).getbbox() is None


o, n = sheets(old), sheets(new)
carried, todo = [], []
for name, members in n.items():
    ok = (o.get(name) == members and name in reviewed and
          all(same(os.path.join(old, 'shots', m), os.path.join(new, 'shots', m)) for m in members))
    if ok:
        carried.append(f'{name} | {reviewed[name]} (carried from round 2: pixel-identical)')
    else:
        todo.append(name)
open(os.path.join(new, 'reviewed.txt'), 'w', encoding='utf-8').write(''.join(l + '\n' for l in carried))
open(os.path.join(new, 'to_review.txt'), 'w', encoding='utf-8').write(''.join(t + '\n' for t in todo))
print(f'{len(n)} sheets: {len(carried)} carried (pixel-identical), {len(todo)} to review by eye -> {new}/to_review.txt')
