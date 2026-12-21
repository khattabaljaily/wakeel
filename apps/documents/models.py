import json

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core import filecrypto
from apps.core.tenancy import CompanyScopedModel

RTL_LANGUAGES = ('ar', 'fa')


class Document(CompanyScopedModel):
    """A letter or a certificate written for the company: typed by a member, or written by the AI from instructions."""

    LETTER = 'letter'
    CERTIFICATE = 'certificate'
    GENERAL = 'document'          # any other paper: a contract, a form, a minute, a quotation...
    KINDS = [(LETTER, _('Letter')), (CERTIFICATE, _('Certificate')), (GENERAL, _('Other document'))]
    # Where it is kept in the library (the same folders as the uploaded papers); chosen when it is made.
    DEFAULT_CATEGORY = {LETTER: 'letters', CERTIFICATE: 'letters', GENERAL: 'letters'}

    kind = models.CharField(max_length=12, choices=KINDS, default=LETTER)
    category = models.CharField(_('category'), max_length=20, default='letters')
    doc_type = models.CharField(_('document type'), max_length=200, blank=True)   # "Experience certificate": free text
    title = models.CharField(_('title'), max_length=200)
    recipient = models.CharField(_('to'), max_length=200, blank=True)
    # Who it is for, from the company's contacts book: the AI writes with their details and the document shows on their page.
    contact = models.ForeignKey('contacts.Contact', null=True, blank=True, on_delete=models.SET_NULL, related_name='documents',
                                verbose_name=_('contact'))
    language = models.CharField(_('language'), max_length=8, choices=settings.LANGUAGES, default='en')
    doc_date = models.DateField(_('date'), default=timezone.localdate)
    # The product keeps no stamp or signature: a document that must be checked carries a QR that opens it (see verify.py).
    include_qr = models.BooleanField(_('add a verification QR code'), default=False, help_text=_(
        'Whoever holds the printed paper can scan it and see the original document, to compare the two.'))
    written_by_ai = models.BooleanField(default=False, editable=False)
    # What the QR opens: /v/<code>/. Made the first time it is needed.
    verify_code = models.CharField(max_length=24, unique=True, null=True, blank=True, editable=False)
    # The approval of the document (the company setting `documents_need_approval`): 'approved' unless one is needed.
    DRAFT, PENDING, APPROVED, REJECTED = 'draft', 'pending', 'approved', 'rejected'
    STATUSES = [(DRAFT, _('Draft')), (PENDING, _('Waiting for approval')), (APPROVED, _('Approved')), (REJECTED, _('Rejected'))]
    status = models.CharField(max_length=10, choices=STATUSES, default=APPROVED, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='+', editable=False)
    reviewed_at = models.DateTimeField(null=True, blank=True, editable=False)
    review_note = models.CharField(max_length=300, blank=True, editable=False)
    # Set when the owner or an admin cancels the document: its public verification page then says so.
    revoked_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+', editable=False)
    # An invoice made from a quotation keeps the quotation it came from; an invoice is marked paid on the day it is paid.
    origin = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='copies', editable=False)
    paid_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    INVOICE_WORDS = ('invoice', 'فاتورة', 'فاتوره', 'bill')

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return self.title

    def fingerprint(self):
        """SHA-256 of what the document says (text, design, values, addressee, date): a signature is given to this."""
        import hashlib
        content = self._load_content()
        data = json.dumps([self.title, self.recipient, str(self.doc_date), content.get('subject', ''), content.get('body', ''),
                           content.get('design', ''), content.get('values') or {}, content.get('studio', '')], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(data.encode()).hexdigest()

    def valid_signatures(self):
        if not self.pk:
            return []
        fingerprint = self.fingerprint()            # read with all_companies: the client's portal has no company in context
        return [s for s in DocumentSignature.all_companies.filter(document=self) if s.fingerprint == fingerprint]

    @classmethod
    def invoices_q(cls):
        """The same test as `is_invoice`, for a query."""
        from django.db.models import Q
        q = Q()
        for word in cls.INVOICE_WORDS:
            q |= Q(doc_type__icontains=word) | Q(title__icontains=word)
        return q

    @property
    def is_invoice(self):
        """An invoice is a document whose type says so (the type is free text: "Tax invoice", "فاتورة ضريبية")."""
        text = f'{self.doc_type} {self.title}'.lower()
        return any(word in text for word in self.INVOICE_WORDS)

    # Words that already make "to" unnecessary in front of an addressee ("Dear", "To", "السادة", "إلى"...).
    ADDRESSED_ALREADY = ('to ', 'dear ', 'attn', 'إلى', 'الى', 'السادة', 'السيد', 'السيدة', 'الأستاذ', 'الاستاذ', 'لدى', 'عناية')

    @property
    def is_locked(self):
        """Its text can no longer change: it carries a verification code, so a paper of it may be in someone's hands and its QR must
        keep showing exactly that text (an edit would make the QR vouch for a different paper; second reviewer, 2026-12-04)."""
        return bool(self.verify_code)

    @property
    def is_issued(self):
        """Approved for use, or carrying a verification code (its QR may be on a paper already). An issued document is never
        deleted, only cancelled, so what was handed out can always be checked (owner's decision, Khattab Test 2026-12-03)."""
        return self.status == self.APPROVED or bool(self.verify_code)

    @property
    def addressed_to(self):
        """The addressee as printed above the text: "من يهمه الأمر" becomes "إلى من يهمه الأمر"."""
        name = (self.recipient or '').strip()
        if not name or name.casefold().startswith(self.ADDRESSED_ALREADY):
            return name
        from django.utils.translation import gettext
        return gettext('To %(name)s') % {'name': name}

    @property
    def category_label(self):
        from apps.library.models import Record
        return dict(Record.CATEGORIES).get(self.category, '')

    # --- The text of the document: kept apart and encrypted (see DocumentContent), never in this table -------------

    def _load_content(self):
        if not hasattr(self, '_content'):
            self._content = {'subject': '', 'body': '', 'design': '', 'values': {}, 'studio': ''}
            if self.pk:
                row = DocumentContent.all_companies.filter(document_id=self.pk).first()
                if row is not None:
                    self._content = row.read()
        return self._content

    @property
    def subject(self):
        return self._load_content()['subject']

    @subject.setter
    def subject(self, value):
        self._load_content()['subject'] = value or ''
        self._content_dirty = True

    @property
    def body(self):
        return self._load_content()['body']

    @body.setter
    def body(self, value):
        self._load_content()['body'] = value or ''
        self._content_dirty = True

    # A designed document (the page is HTML made by the AI): the safe HTML with its {{blanks}}, and the value of each.
    @property
    def design(self):
        return self._load_content().get('design', '')

    @design.setter
    def design(self, value):
        from .safehtml import clean_html
        self._load_content()['design'] = clean_html(value or '')           # always safe, whoever sets it
        self._content_dirty = True

    @property
    def values(self):
        return self._load_content().get('values') or {}

    @values.setter
    def values(self, value):
        self._load_content()['values'] = dict(value or {})
        self._content_dirty = True

    @property
    def is_designed(self):
        return bool(self.design)

    # A document made on an invoice or receipt of the identity studio: its page (see studio_page.py) and the values above.
    @property
    def studio(self):
        return self._load_content().get('studio', '')

    @studio.setter
    def studio(self, value):
        self._load_content()['studio'] = value or ''
        self._content_dirty = True

    @property
    def is_studio(self):
        return bool(self.studio)

    @property
    def has_fields(self):
        """Filled in field by field (a designed page or a studio form), not written as text."""
        return self.is_designed or self.is_studio

    @property
    def fields_source(self):
        return self.studio or self.design

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self.__dict__.pop('_content', None)            # the sealed text is read again from its own table
        self._content_dirty = False

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if getattr(self, '_content_dirty', False):
            DocumentContent.store(self, self._content)
            self._content_dirty = False

    @property
    def is_rtl(self):
        return self.language in RTL_LANGUAGES

    @property
    def is_approved(self):
        return self.status == self.APPROVED

    @property
    def is_verifiable(self):
        return self.include_qr

    def ensure_code(self):
        if not self.verify_code:
            import secrets
            self.verify_code = secrets.token_urlsafe(12)
            self.save(update_fields=['verify_code'])
        return self.verify_code


class DocumentSignature(CompanyScopedModel):
    """A client's electronic signature on an issued document, given in their portal: the name they typed, the signature
    they drew, when, from where, and the fingerprint of the document's text at that moment. If the text changes later the
    signature no longer matches it, and the pages say so instead of showing it as valid."""

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name='signatures')
    contact = models.ForeignKey('contacts.Contact', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    name = models.CharField(max_length=200)
    image = models.TextField()                            # data:image/png;base64,... checked to be a small PNG when given
    fingerprint = models.CharField(max_length=64)
    ip = models.GenericIPAddressField(null=True, blank=True)
    agent = models.CharField(max_length=200, blank=True)
    signed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['signed_at', 'id']

    def __str__(self):
        return f'{self.name} on {self.document}'

    @property
    def matches(self):
        return self.fingerprint == self.document.fingerprint()


class DocumentTemplate(CompanyScopedModel):
    """A letter or certificate kept to be used again. The subject and the text may hold blanks written {{like this}}:
    using the template asks for each blank once and makes a new document. A template never carries the verification QR:
    a document made from it starts without it."""

    kind = models.CharField(max_length=12, choices=Document.KINDS, default=Document.LETTER)
    name = models.CharField(_('template name'), max_length=200)
    category = models.CharField(_('category'), max_length=20, default='letters')
    # A designed template: the page as safe HTML/CSS with {{blanks}} (see safehtml.py). Empty: a text template (subject, body).
    html = models.TextField(blank=True, editable=False)
    key = models.CharField(max_length=200, editable=False, db_index=True, default='')      # the name, normalised: one template per type
    # An invoice or receipt of the identity studio, used with its own design (set only from a studio design).
    studio = models.TextField(blank=True, editable=False)
    recipient = models.CharField(max_length=200, blank=True)
    subject = models.CharField(max_length=300, blank=True)
    body = models.TextField(blank=True)
    language = models.CharField(max_length=8, choices=settings.LANGUAGES, default='en')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+', editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'id']
        constraints = [models.UniqueConstraint(fields=['company', 'key', 'language'], name='one_template_per_type_and_language')]

    def __str__(self):
        return self.name

    @property
    def category_label(self):
        from apps.library.models import Record
        return dict(Record.CATEGORIES).get(self.category, '')

    @property
    def is_designed(self):
        return bool(self.html)

    @property
    def is_studio(self):
        return bool(self.studio)

    @property
    def has_fields(self):
        return self.is_designed or self.is_studio

    @property
    def fields_source(self):
        return self.studio or self.html

    @staticmethod
    def make_key(name):
        """'  Experience   Certificate ' and 'experience certificate' are the same type."""
        return ' '.join((name or '').split()).casefold()[:200]

    def save(self, *args, **kwargs):
        from .safehtml import clean_html
        self.key = self.make_key(self.name)
        self.html = clean_html(self.html)                                    # a design is stored only in its safe form
        super().save(*args, **kwargs)


class DocumentContent(CompanyScopedModel):
    """The subject and the text of one document, sealed with the company's key (AES-256-GCM, like the private files).
    They are read only when a member opens, edits or prints the document, never to build a list or a preview."""

    document = models.OneToOneField(Document, on_delete=models.CASCADE, related_name='sealed_content')
    payload = models.BinaryField()

    @staticmethod
    def seal(company_id, content):
        """`content` is a dict: subject, body, and for a designed document its design and values."""
        raw = json.dumps(content, ensure_ascii=False).encode()
        return filecrypto.encrypt(settings.FILE_ENCRYPTION_KEY, company_id, raw)

    def read(self):
        data = json.loads(filecrypto.decrypt(settings.FILE_ENCRYPTION_KEY, self.company_id, bytes(self.payload)))
        return {'subject': data.get('subject', ''), 'body': data.get('body', ''), 'design': data.get('design', ''),
                'values': data.get('values') or {}, 'studio': data.get('studio', '')}

    @classmethod
    def store(cls, document, content):
        cls.all_companies.update_or_create(document=document, defaults={
            'company_id': document.company_id, 'payload': cls.seal(document.company_id, content)})
