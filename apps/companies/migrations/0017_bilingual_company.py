from django.db import migrations


def arabic_or_english(apps, schema_editor):
    """Company details are Arabic and English now: a company that named another language as its main one is Arabic."""
    apps.get_model('companies', 'Company').objects.exclude(main_language__in=['ar', 'en']).update(main_language='ar')


class Migration(migrations.Migration):

    dependencies = [('companies', '0018_currency_from_country')]

    operations = [migrations.RunPython(arabic_or_english, migrations.RunPython.noop)]
