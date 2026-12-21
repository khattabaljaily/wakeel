"""The Word file of a result leaves with its row (also on the cascade when the document or the workspace is deleted),
once the delete is committed: a rolled-back delete keeps it."""
from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Operation


@receiver(post_delete, sender=Operation)
def delete_result_file(sender, instance, **kwargs):
    if instance.file and instance.file.name:
        storage, name = instance.file.storage, instance.file.name
        transaction.on_commit(lambda: storage.delete(name))
