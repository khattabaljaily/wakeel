from django.core.management.base import BaseCommand

from apps.core import monthly


class Command(BaseCommand):
    help = "E-mail each company's owners and administrators the summary of last month (run on the 1st of each month)."

    def handle(self, *args, **options):
        self.stdout.write(f'{monthly.send_all()} e-mails sent.')
