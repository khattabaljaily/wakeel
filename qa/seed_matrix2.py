import datetime
from django.utils import timezone
from apps.companies.models import Company
from apps.core.tenancy import company_context
from apps.accounts.models import User
A = Company.objects.get(name='شركة ألف'); owner = User.objects.get(email='owner@a.kt')
made = {}
def mk(label, fn):
    try: made[label] = fn().pk
    except Exception as e: made[label] = 'ERR ' + repr(e)[:150]
with company_context(A):
    from apps.inbox.models import InboxItem
    from apps.content.models import Post
    mk('inbox', lambda: InboxItem.objects.create(company=A, post=Post.objects.first(), platform='facebook', external_id='c1', text='تعليق', author='x', received_at=timezone.now()))
    from apps.mail.models import MailTemplate
    mk('mailtpl', lambda: MailTemplate.objects.create(company=A, name='قالب', html='<p>x</p>', language='ar', created_by=owner))
    from apps.assistant.models import Proposal, Message
    mk('proposal', lambda: Proposal.objects.create(company=A, user=owner, action='create_task', params={'title': 'x'}))
    from apps.forms.models import Form, Question
    mk('question', lambda: Question.objects.create(company=A, form=Form.objects.first(), position=1, kind='text', text='سؤال'))
    from apps.contacts.models import Contact, Interaction
    mk('interaction', lambda: Interaction.objects.create(company=A, contact=Contact.objects.first(), kind='call', date=datetime.date.today(), body='x', author=owner))
print(made)
