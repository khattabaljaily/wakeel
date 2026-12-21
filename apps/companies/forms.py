from django import forms
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User

from .models import Company, MediaAsset, Membership

COLOR_FIELDS = ('primary_color', 'secondary_color', 'accent_color')


# The details a company holds in both languages. The model fields are in `main_language`; the other language is in `other_names`.
BILINGUAL_FIELDS = ('name', 'legal_name', 'industry', 'address', 'city')


class BilingualMixin(forms.Form):
    other_name = forms.CharField(required=False, max_length=200)
    other_legal_name = forms.CharField(required=False, max_length=200)
    other_industry = forms.CharField(required=False, max_length=120)
    other_address = forms.CharField(required=False, max_length=400, widget=forms.Textarea(attrs={'rows': 2}))
    other_city = forms.CharField(required=False, max_length=80)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.main = 'en' if self.instance.main_language == 'en' else 'ar'
        self.other = 'ar' if self.main == 'en' else 'en'
        for key, value in ((self.instance.other_names or {}).get(self.other) or {}).items():
            if key in BILINGUAL_FIELDS:
                self.initial.setdefault('other_' + key, value)
        # Either language is enough: what is missing in the main one is taken from the other (see clean).
        self.required_either = [key for key in ('name', 'industry') if self.fields[key].required]
        for key in self.required_either:
            self.fields[key].required = False
        for key in BILINGUAL_FIELDS:
            for field, language in ((key, self.main), ('other_' + key, self.other)):
                self.fields[field].widget.attrs.update({'dir': 'rtl' if language == 'ar' else 'ltr', 'lang': language,
                                                        'data-fill': f'{language}_{key}',
                                                        'style': 'text-align: right' if language == 'ar' else 'text-align: left'})

    @property
    def bilingual(self):
        """{'name': (Arabic field, English field), ...} for the template."""
        pairs = {}
        for key in BILINGUAL_FIELDS:
            main, other = self[key], self['other_' + key]
            pairs[key] = (main, other) if self.main == 'ar' else (other, main)
        return pairs

    def clean(self):
        cleaned = super().clean()
        values = {key: cleaned.get('other_' + key, '').strip() for key in BILINGUAL_FIELDS}
        for key in self.required_either:
            if not cleaned.get(key):
                if values[key]:
                    cleaned[key] = values[key]
                else:
                    self.add_error(key, forms.Field.default_error_messages['required'])
        names = dict(self.instance.other_names or {})
        values = {key: value for key, value in values.items() if value}
        if values:
            names[self.other] = values
        else:
            names.pop(self.other, None)
        self.instance.other_names = names
        return cleaned


class CompanyForm(BilingualMixin, forms.ModelForm):
    # Filled by the website autofill: a logo found on the site, downloaded on save
    # unless a file is uploaded.
    logo_url = forms.CharField(required=False, max_length=500, widget=forms.HiddenInput)

    class Meta:
        model = Company
        fields = [
            'name', 'logo', 'industry', 'country', 'city', 'timezone',
            'description', 'products', 'usp', 'target_audience', 'competitors', 'goals',
            'content_language', 'tone', 'voice_notes', 'dos', 'donts', 'brand_hashtags',
            'primary_color', 'secondary_color', 'accent_color', 'heading_font', 'body_font',
            'website', 'phone', 'whatsapp', 'facebook_page', 'instagram_handle', 'tiktok_handle',
            # The official details (documents section): the name and address in the main language, registration, contact.
            'main_language', 'legal_name', 'address', 'cr_number', 'tax_number', 'official_email', 'documents_need_approval',
            'auto_tasks',
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
            'products': forms.Textarea(attrs={'rows': 3}),
            'usp': forms.Textarea(attrs={'rows': 2}),
            'target_audience': forms.Textarea(attrs={'rows': 2}),
            'competitors': forms.Textarea(attrs={'rows': 2}),
            'goals': forms.Textarea(attrs={'rows': 2}),
            'address': forms.Textarea(attrs={'rows': 2}),
            'voice_notes': forms.Textarea(attrs={'rows': 2}),
            'dos': forms.Textarea(attrs={'rows': 2}),
            'donts': forms.Textarea(attrs={'rows': 2}),
            'logo': forms.FileInput(attrs={'accept': 'image/*'}),
            **{f: forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}) for f in ('documents_need_approval', 'auto_tasks')},
            **{f: forms.TextInput(attrs={'type': 'color'}) for f in COLOR_FIELDS},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['main_language'].required = False      # the onboarding wizard does not ask for it: Arabic until set

    def clean_main_language(self):
        return self.cleaned_data.get('main_language') or self.instance.main_language or 'ar'

    def clean_instagram_handle(self):
        return self.cleaned_data['instagram_handle'].strip().lstrip('@')

    def clean_tiktok_handle(self):
        return self.cleaned_data['tiktok_handle'].strip().lstrip('@')


class MemberAddForm(forms.Form):
    email = forms.EmailField(label=_('البريد الإلكتروني'))
    role = forms.ChoiceField(label=_('الدور'), choices=[c for c in Membership.Role.choices if c[0] != Membership.Role.OWNER],
                             initial=Membership.Role.EDITOR)

    def __init__(self, *args, company=None, **kwargs):
        self.company = company
        super().__init__(*args, **kwargs)

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            raise forms.ValidationError(_('لا يوجد مستخدم بهذا البريد. اطلب منه إنشاء حساب في وكيل أولاً.'))
        if Membership.objects.filter(company=self.company, user=user).exists():
            raise forms.ValidationError(_('هذا المستخدم عضو في الشركة بالفعل.'))
        self.user = user
        return email


class MediaUploadForm(forms.ModelForm):
    class Meta:
        model = MediaAsset
        fields = ['file', 'title', 'tags']
        widgets = {'file': forms.FileInput(attrs={'accept': 'image/*'})}


class AutopilotForm(forms.ModelForm):
    autopilot_platforms = forms.MultipleChoiceField(label=_('المنصات'), widget=forms.CheckboxSelectMultiple, required=False)

    class Meta:
        model = Company
        fields = ['autopilot', 'autopilot_day', 'autopilot_posts_per_week', 'autopilot_platforms', 'autopilot_client_email',
                  'client_whatsapp', 'evergreen_per_month']
        widgets = {'autopilot': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
                   'autopilot_day': forms.NumberInput(attrs={'min': 1, 'max': 28}),
                   'evergreen_per_month': forms.NumberInput(attrs={'min': 0, 'max': 8}),
                   'client_whatsapp': forms.TextInput(attrs={'dir': 'ltr', 'placeholder': '+97455551234'}),
                   'autopilot_client_email': forms.EmailInput(attrs={'dir': 'ltr', 'placeholder': 'client@example.com'})}

    def __init__(self, *args, **kwargs):
        from apps.content.models import Platform
        super().__init__(*args, **kwargs)
        self.fields['autopilot_platforms'].choices = Platform.choices
        self.fields['evergreen_per_month'].required = False
        self.fields['autopilot_posts_per_week'] = forms.TypedChoiceField(
            label=_('عدد المنشورات أسبوعياً'), coerce=int, choices=[(n, str(n)) for n in (2, 3, 4, 5, 6, 7, 10)])

    def clean_autopilot_day(self):
        # Months differ in length: a day after the 28th would not exist every month.
        day = self.cleaned_data['autopilot_day']
        if not 1 <= day <= 28:
            raise forms.ValidationError(_('اختر يوماً بين 1 و28.'))
        return day

    def clean_evergreen_per_month(self):
        return self.cleaned_data.get('evergreen_per_month') or 0

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('autopilot') and not cleaned.get('autopilot_platforms'):
            self.add_error('autopilot_platforms', _('اختر منصة واحدة على الأقل.'))
        return cleaned
