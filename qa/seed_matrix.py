"""Rows of company A for every kind of object a URL can name (the permission matrix needs a real id for each)."""
import datetime, io
from django.core.files.base import ContentFile
from django.utils import timezone
from apps.companies.models import Company, MediaAsset
from apps.core.tenancy import company_context
from apps.accounts.models import User
A = Company.objects.get(name='شركة ألف'); owner = User.objects.get(email='owner@a.kt')
from PIL import Image
def png():
    b = io.BytesIO(); Image.new('RGB', (64, 64), 'red').save(b, 'PNG'); return ContentFile(b.getvalue(), 'x.png')
made = {}
def mk(label, fn):
    try: made[label] = fn().pk
    except Exception as e: made[label] = 'ERR ' + repr(e)[:150]
with company_context(A):
    from apps.content.models import ContentPlan, Post, PostComment
    mk('plan', lambda: ContentPlan.objects.create(company=A, month=datetime.date(2026, 12, 1), created_by=owner, **({'title': 'خطة'} if hasattr(ContentPlan, 'title') else {})))
    mk('post', lambda: Post.objects.create(company=A, plan_id=made['plan'], scheduled_at=timezone.now() + datetime.timedelta(days=3), caption='منشور', created_by=owner))
    mk('media', lambda: MediaAsset.objects.create(company=A, file=png(), uploaded_by=owner))
    from apps.insights.models import MonthlyReport, Competitor
    mk('report', lambda: MonthlyReport.objects.create(company=A, month=datetime.date(2026, 11, 1)))
    mk('competitor', lambda: Competitor.objects.create(company=A, name='منافس'))
    from apps.inbox.models import InboxItem
    mk('inbox', lambda: InboxItem.objects.create(company=A, platform='facebook', external_id='c1', text='تعليق', author='x'))
    from apps.ads.models import AdDraft
    mk('ad', lambda: AdDraft.objects.create(company=A, post_id=made['post']))
    from apps.mail.models import MailTemplate
    mk('mailtpl', lambda: MailTemplate.objects.create(company=A, name='قالب', subject='s', body='b'))
    from apps.assistant.models import Proposal
    mk('proposal', lambda: Proposal.objects.create(company=A, user=owner, action='create_task', params={'title': 'x'}, summary='x'))
    from apps.forms.models import Form, Question, Response
    f = Form.objects.first()
    mk('question', lambda: Question.objects.create(company=A, form=f, label='سؤال', kind='text'))
    mk('response', lambda: Response.objects.create(company=A, form=f))
    from apps.tasks.models import Task, TaskAttachment
    t = Task.objects.first()
    mk('attachment', lambda: TaskAttachment.objects.create(company=A, task=t, file=ContentFile(b'hello', 'a.txt'), name='a.txt', uploaded_by=owner))
    from apps.contacts.models import Contact, Interaction
    mk('interaction', lambda: Interaction.objects.create(company=A, contact=Contact.objects.first(), note='x', created_by=owner))
    from apps.sharing.models import ShareLink
    from apps.documents.models import Document, DocumentTemplate
    mk('doctpl', lambda: DocumentTemplate.objects.create(company=A, name='قالب خطاب', key=DocumentTemplate.make_key('قالب خطاب'), body='نص', language='ar', created_by=owner))
    from apps.social.models import SocialAccount
    mk('social', lambda: SocialAccount.objects.create(company=A, platform='facebook', external_id='p1', name='صفحة', access_token='tok'))
print(made)
