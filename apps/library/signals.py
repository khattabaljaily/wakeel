"""A stored file leaves with its row. A post_delete signal also runs for queryset deletes and for the cascade when a
company is deleted, which a delete() override on the model would miss. The file is removed only once the delete is
committed, so a rolled-back delete keeps it (as apps/core/signals.py does for the other files)."""
from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Record


@receiver(post_delete, sender=Record)
def delete_record_file(sender, instance, **kwargs):
    if instance.file and instance.file.name:
        storage, name = instance.file.storage, instance.file.name
        transaction.on_commit(lambda: storage.delete(name))
