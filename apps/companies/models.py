import datetime
import uuid
import zoneinfo
from pathlib import Path

from django.core.files.base import ContentFile
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

from apps.core.storage import private_storage

hex_color = RegexValidator(r'^#[0-9a-fA-F]{6}$', _('أدخل لوناً بصيغة ‎#RRGGBB.'))


def upload_letterhead(instance, filename):
    # The private files live under the company's id (that is how they are encrypted); a random name, because the original
    # name may carry personal or company details.
    return f'{instance.pk}/letterhead-{uuid.uuid4().hex}{Path(filename).suffix.lower()}'


class Agency(models.Model):
    """White label: a marketing agency that runs its clients' companies in Wakeel and shows its own brand to them.

    The client-facing pages (plan review, reports) and client emails carry the agency's name, logo and colour
    instead of Wakeel's. One agency per user; the user attaches the companies they own.
    """

    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='agency')
    name = models.CharField(_('اسم الوكالة'), max_length=150)
    logo = models.ImageField(_('شعار الوكالة'), upload_to='agencies/', blank=True)
    color = models.CharField(_('لون الوكالة'), max_length=7, default='#4F46E5', validators=[hex_color])
    website = models.CharField(_('موقع الوكالة'), max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _('وكالة')
        verbose_name_plural = _('الوكالات')

    def __str__(self):
        return self.name


class Company(models.Model):
    """A tenant: one business whose social media Wakeel runs.

    Everything else (plans, posts, media, jobs) hangs off a company, and every
    query in the app is scoped to the company the user is currently working in.
    """

    class ContentLanguage(models.TextChoices):
        AR_MSA = 'ar_msa', _('العربية الفصحى')
        AR_LOCAL = 'ar_local', _('العربية بلهجة السوق المحلي')
        EN = 'en', _('الإنجليزية')
        AR_EN = 'ar_en', _('العربية والإنجليزية معاً')

    class Tone(models.TextChoices):
        PROFESSIONAL = 'professional', _('مهنية وموثوقة')
        FRIENDLY = 'friendly', _('ودودة وقريبة')
        BOLD = 'bold', _('جريئة وحماسية')
        LUXURY = 'luxury', _('فاخرة وراقية')
        PLAYFUL = 'playful', _('مرحة وخفيفة')
        INSPIRING = 'inspiring', _('ملهمة وتحفيزية')

    class Font(models.TextChoices):
        CAIRO = 'cairo', 'Cairo'
        TAJAWAL = 'tajawal', 'Tajawal'
        ALMARAI = 'almarai', 'Almarai'
        PLEX = 'plex', 'IBM Plex Sans Arabic'
        READEX = 'readex', 'Readex Pro'
        MESSIRI = 'messiri', 'El Messiri'
        KUFI = 'kufi', 'Noto Kufi Arabic'
        AMIRI = 'amiri', 'Amiri'

    TIMEZONE_CHOICES = [
        ('Africa/Khartoum', _('الخرطوم (GMT+2)')),
        ('Asia/Qatar', _('الدوحة (GMT+3)')),
        ('Asia/Riyadh', _('الرياض (GMT+3)')),
        ('Asia/Dubai', _('دبي (GMT+4)')),
        ('Africa/Cairo', _('القاهرة')),
        ('Asia/Kuwait', _('الكويت (GMT+3)')),
        ('Asia/Muscat', _('مسقط (GMT+4)')),
        ('Asia/Bahrain', _('المنامة (GMT+3)')),
        ('Asia/Amman', _('عمّان')),
        ('Europe/London', _('لندن')),
    ]

    name = models.CharField(_('اسم الشركة'), max_length=150)
    slug = models.SlugField(max_length=170, unique=True, allow_unicode=True)
    logo = models.ImageField(_('الشعار'), upload_to='logos/', blank=True)

    # About the business
    industry = models.CharField(_('المجال'), max_length=150)
    country = models.CharField(_('الدولة'), max_length=80)
    # The country as an ISO 3166 code and the operator that serves the company there (enjaz-operators). Set from the
    # country the company wrote, by apps.companies.operators.assign; a change of operator is the console's.
    country_code = models.CharField(max_length=2, blank=True, editable=False)
    operator = models.CharField(max_length=20, blank=True, editable=False)
    # The currency the company sees prices in and pays in (ISO 4217), from its country when it is created. It does not
    # follow later edits of the country: only the console changes it.
    currency = models.CharField(max_length=3, blank=True, editable=False)
    city = models.CharField(_('المدينة'), max_length=80, blank=True)
    description = models.TextField(_('نبذة عن الشركة'), help_text=_('ماذا تقدم الشركة، ولمن، وما الذي يميزها.'))
    products = models.TextField(_('المنتجات والخدمات'), blank=True)
    usp = models.TextField(_('نقاط التميز'), blank=True, help_text=_('لماذا يختار العميل هذه الشركة دون منافسيها؟'))
    target_audience = models.TextField(_('الجمهور المستهدف'), blank=True)
    competitors = models.TextField(_('المنافسون'), blank=True)
    goals = models.TextField(_('أهداف التسويق'), blank=True, help_text=_('مثل: زيادة الوعي، جلب عملاء محتملين، زيادة المبيعات.'))

    # Voice
    content_language = models.CharField(_('لغة المحتوى'), max_length=10, choices=ContentLanguage.choices, default=ContentLanguage.AR_MSA)
    tone = models.CharField(_('نبرة الخطاب'), max_length=20, choices=Tone.choices, default=Tone.PROFESSIONAL)
    voice_notes = models.TextField(_('ملاحظات على الأسلوب'), blank=True, help_text=_('عبارات مفضلة، أو أسلوب معين في الكتابة.'))
    dos = models.TextField(_('ما يجب فعله'), blank=True)
    donts = models.TextField(_('ما يجب تجنبه'), blank=True)
    brand_hashtags = models.CharField(_('وسوم العلامة'), max_length=300, blank=True, help_text=_('تُضاف إلى المنشورات عند الحاجة، مفصولة بمسافات.'))

    # Visual identity
    primary_color = models.CharField(_('اللون الأساسي'), max_length=7, default='#4F46E5', validators=[hex_color])
    secondary_color = models.CharField(_('اللون الثانوي'), max_length=7, default='#0EA5E9', validators=[hex_color])
    accent_color = models.CharField(_('لون التمييز'), max_length=7, default='#F59E0B', validators=[hex_color])
    heading_font = models.CharField(_('خط العناوين'), max_length=20, choices=Font.choices, default=Font.CAIRO)
    body_font = models.CharField(_('خط النصوص'), max_length=20, choices=Font.choices, default=Font.TAJAWAL)

    # Contact details printed on designs and used in calls to action
    website = models.CharField(_('الموقع الإلكتروني'), max_length=200, blank=True)
    phone = models.CharField(_('رقم التواصل'), max_length=30, blank=True)
    whatsapp = models.CharField(_('واتساب'), max_length=30, blank=True)

    # The company's official details: what letters, templates and certificates are built from (the documents section).
    # The name and address are in `main_language`; `other_names` holds them in other languages ({'en': {'name': ..., 'address': ...}}),
    # used when a document is written in that language.
    main_language = models.CharField(_('لغة الاسم والعنوان الرسميين'), max_length=8, choices=settings.LANGUAGES, default='ar')
    legal_name = models.CharField(_('الاسم القانوني'), max_length=200, blank=True)
    address = models.TextField(_('العنوان'), blank=True)
    cr_number = models.CharField(_('رقم السجل التجاري'), max_length=60, blank=True)
    tax_number = models.CharField(_('الرقم الضريبي'), max_length=60, blank=True)
    official_email = models.EmailField(_('البريد الإلكتروني للشركة'), blank=True)
    other_names = models.JSONField(default=dict, blank=True, editable=False)
    # When on, a document written by a member must be approved by the owner or an administrator before it can be printed,
    # downloaded or sent.
    documents_need_approval = models.BooleanField(_('المستندات تحتاج اعتماداً'), default=False)
    auto_tasks = models.BooleanField(_('مهام تلقائية'), default=True, help_text=_(
        'ينشئ وكيل مهمة من تلقاء نفسه عند الحاجة: متابعة مستند أُرسل إلى جهة اتصال، وتجديد أصل يقترب موعده.'))
    # The letterhead (an image; a PDF is turned into its first page) in the main language, kept encrypted. Letterheads in other
    # languages are `identity.LetterheadVariant` rows.
    letterhead = models.ImageField(_('الورق الرسمي'), upload_to=upload_letterhead, storage=private_storage, blank=True)
    asset_sources = models.JSONField(default=dict, blank=True, editable=False)     # {'letterhead': 'uploaded' | 'created'}
    facebook_page = models.CharField(_('صفحة فيسبوك'), max_length=200, blank=True)
    instagram_handle = models.CharField(_('حساب إنستغرام'), max_length=100, blank=True)
    tiktok_handle = models.CharField(_('حساب تيك توك'), max_length=100, blank=True)

    # Autopilot: on `autopilot_day` of each month the worker prepares next month's plan and its designs,
    # then emails the client the review link (apps.content.autopilot).
    autopilot = models.BooleanField(_('المخطط الآلي'), default=False)
    autopilot_day = models.PositiveSmallIntegerField(_('يوم إعداد الخطة'), default=25,
                                                     validators=[MinValueValidator(1), MaxValueValidator(28)])
    autopilot_posts_per_week = models.PositiveSmallIntegerField(_('عدد المنشورات أسبوعياً'), default=4)
    autopilot_platforms = models.JSONField(_('المنصات'), default=list, blank=True)
    autopilot_client_email = models.EmailField(_('بريد العميل'), blank=True,
                                               help_text=_('يصله رابط مراجعة الخطة واعتمادها. اتركه فارغاً ليصل الرابط إلى الفريق فقط.'))

    # The client's WhatsApp number for approvals over WhatsApp (apps.whatsapp).
    client_whatsapp = models.CharField(_('واتساب العميل'), max_length=20, blank=True,
                                       help_text=_('يصله كل منشور بزرّي «اعتماد» و«طلب تعديل». مع رمز الدولة، مثل ‎+97455551234.'))

    # Inbox: answer simple questions and thanks on the brand's posts with the AI's reply, without waiting for a person.
    inbox_auto_reply = models.BooleanField(_('الرد التلقائي على التعليقات البسيطة'), default=False)

    # White label: the agency whose brand the client sees (None = Wakeel's).
    agency = models.ForeignKey(Agency, null=True, blank=True, on_delete=models.SET_NULL, related_name='companies')

    # Paid promotion (apps.ads): the Meta ad account campaigns are drafted in, and its currency.
    ad_account_id = models.CharField(_('الحساب الإعلاني'), max_length=40, blank=True)
    ad_account_currency = models.CharField(max_length=3, blank=True)

    # Evergreen: how many of the best older posts the auto planner reposts each month, freshly reworded.
    evergreen_per_month = models.PositiveSmallIntegerField(_('منشورات دائمة يُعاد نشرها شهرياً'), default=0,
                                                           validators=[MaxValueValidator(8)])

    # What Wakeel has learned about this brand's taste: [{"text": ..., "manual": bool}], see apps.content.learning.
    lessons = models.JSONField(_('ما تعلّمه وكيل'), default=list, blank=True)
    lessons_updated_at = models.DateTimeField(null=True, blank=True)
    # How the team corrected the documents the AI wrote: [{"before", "after", "type", "at"}], the latest few
    # (apps.companies.corrections). Shown to the AI as the company's preferences when it writes the next document.
    paper_corrections = models.JSONField(default=list, blank=True, editable=False)

    timezone = models.CharField(_('المنطقة الزمنية'), max_length=50, choices=TIMEZONE_CHOICES, default='Asia/Qatar')
    auto_publish = models.BooleanField(_('النشر التلقائي'), default=False,
                                       help_text=_('انشر المنشورات المعتمدة على الحسابات المربوطة في موعدها.'))

    # Subscription, managed by the system admins from the console (as in enjazpms / enjazims).
    # Self-registered companies start unapproved; companies made by an admin are approved at once.
    # There are no plans: every subscriber gets the same features at the same price.
    subscription_start = models.DateField(_('بداية الاشتراك'), default=datetime.date.today)
    subscription_expires = models.DateField(_('نهاية الاشتراك'), null=True, blank=True, help_text=_('فارغ = بدون انتهاء.'))
    email = models.EmailField(_('البريد الإلكتروني'), blank=True, help_text=_('بريد التواصل مع المشترك.'))
    is_approved = models.BooleanField(_('معتمد'), default=True)
    approved_at = models.DateTimeField(_('تاريخ الاعتماد'), null=True, blank=True)
    is_active = models.BooleanField(_('نشط'), default=True, help_text=_('إيقافه يعلّق الاشتراك.'))
    is_demo = models.BooleanField(_('حساب تجريبي'), default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _('شركة')
        verbose_name_plural = _('الشركات')
        ordering = ['name']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name, allow_unicode=True) or 'company'
            slug, n = base, 2
            while Company.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f'{base}-{n}', n + 1
            self.slug = slug
        if not self.operator:
            from . import operators
            operators.assign(self, operators.code_from_name(self.country))
        if not self.currency:
            from apps.money import currencies
            self.currency = currencies.for_country(self.country_code)
        if self.logo and not self.logo._committed:          # a newly uploaded file: stored without its background
            from .logo import remove_background
            data = self.logo.read()
            clean = remove_background(data)
            if clean is data:
                self.logo.seek(0)
            else:
                self.logo = ContentFile(clean, name=Path(self.logo.name).stem + '.png')
        super().save(*args, **kwargs)

    @property
    def days_until_expiry(self):
        if not self.subscription_expires:
            return None
        from django.utils import timezone
        return (self.subscription_expires - timezone.localdate()).days

    @property
    def subscription_status(self):
        """pending (awaiting approval), suspended, expired or active."""
        if not self.is_approved:
            return 'pending'
        if not self.is_active:
            return 'suspended'
        return 'active'

    STATUS_LABELS = {'pending': _('قيد الاعتماد'), 'suspended': _('معلّق'), 'expired': _('منتهي'), 'active': _('نشط')}

    @property
    def subscription_status_label(self):
        return self.STATUS_LABELS[self.subscription_status]

    @property
    def is_usable(self):
        """Whether the company's team may work in the app."""
        return self.subscription_status == 'active'

    def _in(self, language, key):
        other = (self.other_names or {}).get(language) or {}
        return other.get(key) or getattr(self, key)

    def heads(self):
        """The name and address in both languages for a two-language header, or None when one of the names is missing."""
        heads = {code: {'name': (self.name_for(code) or '').strip(), 'address': self.address_for(code)} for code in ('ar', 'en')}
        return heads if self.main_language in heads and (self.other_names or {}).get(
            'en' if self.main_language == 'ar' else 'ar', {}).get('name') else None

    def name_for(self, language):
        """The company name for a document written in `language`, falling back to the main one."""
        return self._in(language, 'name')

    def address_for(self, language):
        return self._in(language, 'address')

    @property
    def tzinfo(self):
        return zoneinfo.ZoneInfo(self.timezone)

    @property
    def needs_arabic_name(self):
        """The official language is Arabic but the name holds no Arabic letter: a design would print the wrong name."""
        return self.main_language == 'ar' and bool(self.name) and not any('\u0621' <= ch <= '\u064a' for ch in self.name)

    @property
    def initials(self):
        # Two Arabic letters join into a readable mark; a lone one (e.g. «إ») can look like punctuation.
        name = self.name.strip()
        return name[:2] if name[:1] and '\u0600' <= name[0] <= '\u06ff' else (name[:1] or _('؟')).upper()


class Membership(models.Model):
    class Role(models.TextChoices):
        OWNER = 'owner', _('المالك')
        ADMIN = 'admin', _('مدير')
        EDITOR = 'editor', _('محرر محتوى')
        VIEWER = 'viewer', _('مشاهد')
        # An outside client of the company: sees what is shared with them (announcements, forms), never edits.
        CLIENT = 'client', _('عميل')

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='memberships')
    role = models.CharField(_('الدور'), max_length=10, choices=Role.choices, default=Role.EDITOR)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _('عضوية')
        verbose_name_plural = _('العضويات')
        constraints = [models.UniqueConstraint(fields=['company', 'user'], name='unique_company_member')]

    def __str__(self):
        return f'{self.user} @ {self.company} ({self.get_role_display()})'

    # Owners and admins run the company: brand kit, team, approvals.
    @property
    def can_manage(self):
        return self.role in (self.Role.OWNER, self.Role.ADMIN)

    @property
    def can_edit(self):
        return self.role not in (self.Role.VIEWER, self.Role.CLIENT)


class MediaAsset(models.Model):
    """A photo in the company's media library, usable as a design background."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='assets')
    file = models.ImageField(_('الصورة'), upload_to='assets/%Y/%m/', width_field='width', height_field='height')
    title = models.CharField(_('الوصف'), max_length=150, blank=True)
    tags = models.CharField(_('الوسوم'), max_length=200, blank=True, help_text=_('كلمات تساعد في اختيار الصورة المناسبة للمنشور.'))
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _('صورة')
        verbose_name_plural = _('مكتبة الوسائط')
        ordering = ['-created_at']

    def __str__(self):
        return self.title or self.file.name
