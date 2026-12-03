from s01_lib import *
act('contact: create', lambda: o.post('/app/contacts/new/', {'name': 'جهة <img src=x onerror=alert(1)>', 'kind': 'client', 'email': 'c@x.kt', 'phone': '123'}), ['contacts.Contact'])
act('announcement: create', lambda: o.post('/app/announcements/new/', {'title': 'إعلان <script>x</script>', 'body': 'نص', 'kind': 'notice', 'requires_ack': 'on'}), ['announcements.Announcement'])
act('form: create (paid)', lambda: o.post('/app/forms/new/', {'title': 'استبيان', 'description': 'd', 'audience': 'public', 'thanks': 'شكراً'}), ['forms.Form', 'credits.Wallet', 'credits.WalletTransaction'])
