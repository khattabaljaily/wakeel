"""manage.py brand_trial <company id> <piece> [--cap 3]: try the new identity designer, one piece a run.
Spends real API money, never more than the cap in one run; charges no wallet and changes nothing in the database."""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.ai import client
from apps.brand import designer
from apps.companies.models import Company


class Command(BaseCommand):
    help = 'Try the new identity designer on one company (spends API money, with a cap).'

    def add_arguments(self, parser):
        parser.add_argument('company', type=int, nargs='?')
        parser.add_argument('piece', nargs='?', choices=list(designer.GROUPS))
        parser.add_argument('--cap', type=float, default=3.0, help='most this run may spend, USD')

    def handle(self, *args, company=None, piece=None, cap=3.0, **options):
        if company is None or piece is None:
            for c in Company.objects.exclude(logo='').order_by('pk'):
                self.stdout.write(f'{c.pk}\t{c.name}')
            self.stdout.write('Run again with the number of one company and one piece: ' + ', '.join(designer.GROUPS) + '.')
            return
        c = Company.objects.filter(pk=company).first()
        if c is None or not c.logo:
            raise CommandError('No such company, or it has no logo.')
        if cap < designer.worst_cost():
            raise CommandError(f'The cap must be at least ${designer.worst_cost():.2f}.')
        names = designer.GROUPS[piece]
        self.stdout.write(f'Company: {c.name}\nPiece: {piece}\nUp to 3 calls on the best model, never more than ${cap:.2f} of your API balance.')
        if input('Type yes to start: ').strip().lower() != 'yes':
            return
        facts = designer.facts_of(c)

        base = Path(settings.BASE_DIR) / 'private' / 'brand_trial' / str(c.pk)
        out = base / piece
        out.mkdir(parents=True, exist_ok=True)
        replies = []

        def chat(system, content, max_tokens):
            result = client.complete_text(system, content, max_tokens=max_tokens, effort='high', tier='premium')
            replies.append(result.data['text'])                 # paid for: kept at once, whatever happens next
            (out / f'reply-{len(replies)}.txt').write_text(replies[-1], encoding='utf-8')
            return result.data['text'], result.input_tokens, result.output_tokens

        with c.logo.open('rb') as handle:
            logo = handle.read()
        # Free check first: if the logo or the browser render cannot work here, stop before any money is spent.
        png, white = designer.prepare_logo(logo)
        sample = ''.join(f'<section class="piece" data-piece="{n}"><img src="{{{{logo}}}}" style="width:20mm">x</section>' for n in names)
        designer.render(designer.assemble(sample, png, white))
        self.stdout.write('Free check passed. Starting the paid calls.')
        made = [base / other / 'body.html' for other in designer.GROUPS if other != piece]
        family = '\n'.join(path.read_text(encoding='utf-8') for path in made if path.exists())
        try:
            result = designer.design(chat, facts, logo, cap, names=names, family=family, log=self.stdout.write)
        except (designer.DesignError, client.AIError) as exc:
            raise CommandError(str(exc))
        (out / 'body.html').write_text(result['body'], encoding='utf-8')        # the next piece follows this one
        (out / 'design.html').write_text(result['html'], encoding='utf-8')
        for name, png in result['shots'].items():
            (out / f'{name}.png').write_bytes(png)
        self.stdout.write(f"Spent ${result['spent']:.2f}. Kept call {result['step']}. Open: {out / 'design.html'}")
        for problem in result['problems']:
            self.stdout.write('Still to fix: ' + problem)
