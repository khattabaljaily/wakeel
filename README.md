# Wakeel (وكيل)

An AI marketing manager for companies, built to replace a marketing agency. It learns a company's brand, writes a monthly social media strategy, writes every post, designs the post images in the brand's colours, fonts and logo, and lays everything out in a calendar for review and approval.

It is multi-tenant SaaS: one account can run several companies (Enjaz develops it and an operator, Banan for Information Technology W.L.L. by default, runs it for each company), and each company has its own team, roles, brand kit, media library, plans and posts.

---

## Tech Stack

| | |
|---|---|
| **Backend** | Django 5.2, Python 3.12, Django REST Framework (session auth, used by the app's own AJAX) |
| **Database** | MySQL in production, SQLite for local development |
| **Frontend** | Django templates, Bootstrap 5 RTL, Bootstrap Icons, vanilla JS (AJAX) |
| **AI** | Claude (Anthropic API, structured outputs) or DeepSeek (OpenAI-compatible JSON mode), chosen by `AI_PROVIDER` |
| **Design** | HTML/CSS post templates rendered to PNG by headless Chrome (Playwright) |
| **Fonts** | Arabic Google Fonts served locally from `static/fonts/` |

---

## How it works

1. **Brand kit**: during onboarding, the company describes its business, audience, tone of voice, do's and don'ts, colours, fonts, logo and contact channels.
2. **Content plan**: pick a month, the platforms (Facebook, Instagram, TikTok), how many posts per week, and an optional brief. A background job asks the AI for the month's strategy (goals, content pillars, key dates) and every post: idea, caption, hashtags, posting time, design text, template choice, and a short shooting script for reels. TikTok posts are TikTok-only photo posts (a 9:16 design) unless an idea really needs video, which keeps scripts, and AI tokens, to a minimum.
3. **Design**: a second job renders each post image in square, 4:5 or 9:16. A design is four independent choices (see *Design engine* below), so a month of posts doesn't repeat one look. Photos from the company's media library are used as backgrounds by the photo layouts.
4. **Review**: posts start as *awaiting review*. The post editor has a live preview (plus an Instagram/Facebook feed mock), template/size/background pickers, one-click AI rewrites, a comment thread, and a status workflow: draft → review → approved → published. Editors prepare posts; owners/admins approve them. The calendar supports drag and drop to reschedule and shows local occasions.
5. **Client approval**: a manager can share a plan through a secret link (`/review/<token>/`). The client approves posts, requests changes or comments without an account; internal comments stay hidden.
6. **Publish**: connect a Facebook Page and its Instagram professional account (Company → حسابات النشر), then publish an approved post with one click, or turn on auto-publishing so the worker publishes approved posts at their time. TikTok photo posts go to the connected TikTok account's inbox, where the team finishes them in the app. Reels stay manual (download the image / copy the caption / export a plan's captions).

### Design engine

`apps/studio` composes every post image from four layers instead of picking one fixed template:

| Layer | Choices | Where |
|---|---|---|
| **Layout** (`Post.template`) | 16: `bold`, `gradient`, `photo`, `split`, `minimal`, `quote`, `offer`, `poster`, `stat`, `sidebar`, `diagonal`, `frame`, `arch`, `card`, `bands`, `spotlight` | `templates/studio/designs/<key>.html` |
| **Colour scheme** (`Post.scheme`) | 9: `primary`, `secondary`, `accent`, `deep`, `light`, `soft`, `gradient`, `dusk`, `dark`, built from the brand's three colours with a contrast check (`render.palette`) | `apps/studio/designs.py` |
| **Motif** (`Post.motif`) | 12 background decorations: dots, rings, blobs, waves, grid, rays, stripes, arcs, confetti, plus, sun, none | CSS in `designs/base.html` |
| **Variant** (`Post.variant`) | a seed for the small differences (where the motif sits, the button and badge shape) | `render.variation` |

**Topic vectors** (`Post.vectors`, `apps/studio/vectors.py`): the general layouts (`ART_TEMPLATES`: bold, gradient, minimal, poster, sidebar, diagonal, card, bands) draw 1-3 line drawings about the post's subject in the bottom corner (left in Arabic), coloured with the scheme. 148 drawings from Tabler Icons (MIT, `apps/studio/VECTORS_LICENSE.txt`) are kept in `vectors.json`. The AI picks them per post; posts without a choice get them from the words of their headline, subheadline, title and pillar (Arabic prefixes and suffixes are peeled). The logo sits on a white card a little taller than wide at the top.

An empty `scheme` / `motif` means the layout's own default (posts made before these fields existed keep a similar look). The AI art-directs all three per post; `apps/studio/art.py` then validates them and makes the month varied (no layout twice within 3 posts, least-used schemes and motifs first, photo layouts only when the media library has photos, which it also assigns). In the editor, *New design* (تصميم جديد) shuffles scheme, motif and variant, and the colour swatches and motif list pick them by hand.

To add a layout: write `designs/<key>.html` (extend `base.html`, use `var(--bg) --fg --ac --on-ac --soft --line --muted`, never fixed brand colours), then add it to `TEMPLATES` and `DEFAULT_MOTIF` in `designs.py`. `apps/studio/tests.py` renders every layout in every size.

### Performance (insights)

`apps/insights` reads how published posts did and feeds it back:

- **Numbers**: the worker refreshes reach, likes, comments, shares and saves of the last 45 days of published Facebook and Instagram posts every 6 hours (`PostInsight`), or on demand from the Performance page. Facebook's reach and Instagram's insights need `read_insights` / `instagram_manage_insights`; without them engagement is still collected, and the page asks the owner to reconnect.
- **Learning**: before each plan, `performance_block` gives the AI the best and weakest posts, results per pillar, layout and format, and the hours that worked, so the next month does more of what worked.
- **Best hours**: the hours (in the company's timezone) with the best results, once at least 3 posts exist in the same hour.
- **Monthly report**: in the first days of a month the worker writes the previous month's report (`MonthlyReport`: totals, top posts, what worked, three recommendations), emails the client when the auto planner has a client email, and notifies the team. Reports have a secret share link (`/report/<token>/`).

### Company identity studio and the rest of the product

`/app/ai/identity/` (apps/brand) designs the pieces of the identity; owners and admins tie them to the company:

- **Choose the logo**: the logo, the three colours and the two fonts become the company's identity (Company fields), the one source every new piece, post, presentation and letter is made from.
- **Letterhead**: *Make it the company letterhead* stores a studio letterhead as the company letterhead of a language (apps/identity), the page documents are printed on.
- **E-mail signature**: becomes an e-mail template of the company mailbox (apps/mail), with the logo sent inside each message.
- **Invoice / receipt**: the PDF is kept in the library and read into a document template with blanks (apps/documents, the free template import).
- Summaries and translations from the AI services carry the company's name and colour in their PDF files.

Editors make single pieces; choosing the logo, ordering the whole kit, deleting a piece and the links above are for owners and admins.

### One company, one picture: how the sections are tied together

- **One profile for every AI service** (`apps/companies/profile.py`): the company's official facts (names, address, registration and tax numbers, how to reach it, what it does), its voice (tone, voice notes, always / never) and, for a paper, the addressee from the contacts book. Documents (letterhead, template fill, template writing) and Marid read it, fenced as data. The lessons learned from post edits are left out of papers on purpose.
- **The contact is the centre**: a document (`Document.contact`) and a task (`Task.contact`) can belong to a contact; the contact's page shows its documents, open and done tasks and history, with buttons to write a document for them, e-mail them and add a task. A new document from there is addressed to them; the AI writes with their name, title, firm and address. Marid can do the same (`contact_id` on `write_document` and `create_task`).
- **Events leave marks** (`apps/core/links.py`): an e-mail to an address of the contacts book (from the mailbox or *Send by e-mail* on a document) goes in that contact's history with the document it carried; a document sent to a contact gets one follow-up task for the sender, 3 days later; an asset that does not renew by itself gets a renewal task for its responsible member 30 days before its date (`send_asset_reminders`, daily), closed by itself once the asset has a later date or renews automatically. The automatic tasks follow the company switch *Automatic tasks* (`Company.auto_tasks`, on by default; Company data → official details), are made once per event (`Task.auto_key`) and may be deleted by the person they were given to.
- **One search** (`/app/search/`, the magnifier in the top bar, the menu, or the `/` key; `apps/core/search.py`): contacts, issued documents (name, type, addressee; the sealed text is not searched), library papers, tasks, posts, assets, forms and presentations (editors), and the person's own notes. Every word must match; the Arabic article is optional. Marid uses the same search (`search_company`).
- **Leads**: a question of a public form can be marked *keep in the contacts as* name / e-mail / phone / company (short or long text only); whoever answers becomes a lead (`Contact.LEAD`, with its `source`), or is found by e-mail or phone (last 8 digits), with the answers in their history and a "get in touch" task for the form's author. A comment in the inbox has *Keep in the contacts*.
- **For a contact**: from a contact's page a member starts a document, a document from a template (blanks named like *client name*, *company*, *e-mail*, *phone*, *address*, *job* are filled from the contact, `links.blank_values`) or a smart presentation (`Presentation.contact`; the deck's brief also carries the company profile and who it is for, `presentations.service.brief_of`, the stored brief stays as written). A lead has *Became a client* (noted in their history). Adding a contact with the e-mail, phone or name of one already in the book asks first. The dashboard counts leads added in the last 14 days.
- **Client portal** (`apps/sharing/portal.py`, `ClientPortal`): from a contact's page a member makes a private link (a week to a year; a new link cancels the old). The contact sees, without an account, the approved documents issued for them and the presentations made for them; they open or save them, approve or answer (history line, notification to the author and the managers, and a task when automatic tasks are on), and **sign electronically** (typed name, drawn signature, consent; `DocumentSignature` keeps the time, the address, the browser and the SHA-256 fingerprint of the text: a signature whose text changed later is shown as not matching and is left off the printed copy).
- **Timeline**: a contact's page shows one story, newest first (history, documents, presentations, tasks opened and done, `contacts/timeline.py`), and *Ask Marid where we stand* opens Marid with the question; Marid's `contact_story` tool reads the same story.
- **Write, then send**: Marid's `write_document` takes `send_to`; the written document opens with a bar to send it in one click once the person has read it.
- **Invoices**: a document of the type *other* has *Make an invoice from it* (same text and contact, `Document.origin`); an invoice (its type or title says invoice / فاتورة) is marked paid (`paid_at`, a history line). Unpaid invoices are counted on the dashboard and filtered in the issued list (`?status=unpaid`).
- **Corrections teach the next documents** (`apps/companies/corrections.py`): when a member edits a document the AI wrote, the changed passages are kept (the latest 8, `Company.paper_corrections`), shown to the AI as the company's preferences, listed on the company page where a manager can delete one. No extra AI call.
- **Monthly summary**: `manage.py send_monthly_summary` on the 1st of each month e-mails each company's owner and administrators last month's numbers and what is still open (no AI, no charge).
- **Framing**: pages send `X-Frame-Options: DENY`; only the previews Wakeel shows in its own iframes allow the same site.
- **Papers that expire**: a library paper with an expiry date gets a renewal task 30 days before (`send_expiry_reminders`, daily), for the member who uploaded it, closed once it has a later date.
- **Marid sends**: `send_document` e-mails an issued document (to an address, a contact, or the document's own contact) after approval, through the same function as the page (`documents.views.send_by_email`: approval, cancellation and the hourly brake apply).
- **Tasks show what they are about**: a task links back to its contact, document and asset, and a document's page lists its tasks with a *Follow-up task* button.

### Language and dialect versions, evergreen reposts

- **Versions**: from the post editor, *New version of this post* writes a copy in Modern Standard Arabic, Gulf, Sudanese, Egyptian or Levantine Arabic, or English (`apps/content/copies.py`). The copy keeps the design and date, is linked to the original (`Post.source_post`, `Post.language`) and waits for review.
- **Evergreen**: a post can be marked evergreen. Published posts older than 60 days that are marked, or that performed well, are offered for reposting on the Performance page; a repost is reworded by the AI, gets a fresh look, and lands on a free day at one of the brand's best hours. With *Evergreen posts reposted each month* (Auto planner settings, 0 = off) the best candidates are added to every generated plan.

### Competitors

`/app/competitors/`: up to 8 competitors with their website, accounts and pasted examples of their posts. *Analyse competitors* reads the websites (`companies.scrape.read_site`, re-read weekly) and asks the AI for each competitor's positioning, the gaps they leave and angles for the brand (`CompetitorAnalysis`). The latest analysis (if under 120 days old) is given to the planner as `<competitor_insights>`.

### Comments inbox

`apps/inbox`: every 30 minutes the worker reads new Facebook and Instagram comments on posts published in the last 30 days, and the AI labels each (sentiment, category, urgency) and drafts a reply in the brand's voice. *High* and *crisis* comments notify the owners and admins at once (in the app and by email). Replies are sent from the inbox page; *auto-reply* (off by default) answers simple questions and praise on its own, never complaints or anything urgent. Needs `META_INBOX_SCOPES`.

### Digital assets

`apps/assets` keeps a company's domains, hosting, software licences, cloud accounts, subscriptions and SSL certificates with provider, renewal date, cost, auto-renew and the member responsible. It never stores passwords or keys.

- **Reminders** 90, 30, 7 and 1 day before the renewal date and when late (owners, admins and the responsible member; notification centre + e-mail): `manage.py send_asset_reminders`, daily. It first re-reads each domain's end date from the registry (RDAP, `--no-check` skips that); the server only contacts the fixed RDAP service, never an address typed by a member.
- **Mark as renewed** moves the date one cycle on (a monthly asset forgotten for months lands on the first future date), restarts the reminders and logs the renewal (`RenewalLog`, shown on the edit page).
- **Weekly digest** to owners and admins of what is late or due in 30 days: `manage.py send_asset_digest`, weekly.
- **Import** from CSV (`/app/assets/import/`, template download; at most 500 rows and 1 MB; wrong rows are listed and skipped).
- **Calendar feed**: an `.ics` subscription (`/cal/<token>.ics`, no login: the secret address is the key; the manager can replace it and the old one stops working).
- **Library link**: an asset can point to a paper of the library (invoice, proof of ownership); the file stays in the encrypted library.
- Shown in the dashboard tile, the "what is waiting" list, the side-menu badge and answered by Marid (`search_assets`).

### WhatsApp approvals

`apps/whatsapp` (WhatsApp Business Cloud API). With a client WhatsApp number in the Auto planner settings, *Send to the client on WhatsApp* on a plan (and the auto planner, when a plan is ready) sends the approved template `WHATSAPP_REVIEW_TEMPLATE` with the brand name, month and review link, and a quick-reply button. When the client taps it, every post awaiting review arrives as its design with *Approve* / *Request changes* buttons; a change request takes the client's next message as the note. Button ids are signed for the client's number; only the company's own client number is listened to. Webhook: `SITE_URL/whatsapp/webhook/` (verify token `WHATSAPP_VERIFY_TOKEN`, signed with the app secret).

The template must exist and be approved in WhatsApp Manager: category *utility*, language `WHATSAPP_TEMPLATE_LANGUAGE`, body with three variables (brand, month, link), e.g. «خطة محتوى {{1}} لشهر {{2}} جاهزة للمراجعة. اضغط «ابدأ المراجعة» لتصلك المنشورات هنا، أو افتح الرابط: {{3}}», and one quick-reply button «ابدأ المراجعة».

### Paid promotion

`apps/ads`: for a published Facebook post, the AI suggests a small test promotion (daily budget, days, age, gender, countries, interests to add by hand), clamped to at most 500 a day for 30 days. The owner can then create it in the chosen ad account through the Marketing API: campaign (engagement), ad set and ad, **all PAUSED**. Nothing is spent until a person turns it on in Ads Manager. Needs `META_ADS_SCOPES` (`ads_management`, Meta app review); the Facebook connection keeps the long-lived user token (`SocialAccount.user_token`) to reach the ad accounts.

### Agency mode (white label)

`/company/agency/`: an owner who is a marketing agency sets the agency's name, logo, colour and website, and picks which of the companies they own use it. Those companies' clients then see the agency instead of Wakeel on the plan review page, the shared reports and the client emails. Billing is unchanged.

### Occasions

`apps/content/occasions.py` lists the occasions that matter to the company's country (from its country field, else its timezone): national days, shopping days, and Islamic occasions computed with the Umm al-Qura calendar (`hijridate`). They are passed to the planner as trusted dates and shown on the calendar.

### Notifications

In-app notifications (bell in the top bar) for: posts sent for review (managers), approvals and change requests (authors), comments, client feedback, plans ready or failed, and publishing results. Change requests, client feedback, plan results and publishing failures are also emailed; each user can turn email off in account settings.

### Background jobs

Slow work (AI calls, image rendering, publishing) runs in `manage.py run_worker` (or inside `runserver` in development), a single worker that polls the `Job` table. Pages that start a job poll `/api/jobs/<id>/` for progress, warn when no worker is alive (heartbeat file), and can cancel a job; a job cancelled mid-run has its result discarded. Every 30 seconds the worker also queues approved posts that are due, for companies with auto-publishing on (each post is tried once automatically; posts more than 6 hours late are left for a person). Token usage and cost are recorded per job and shown only in the system admin panel.

### Subscriptions

Managed like enjazpms, without plans: every subscriber gets the same features at one price. A company created through self-registration starts **awaiting approval** (as a trial); its owner sees an "under review" page and system admins are emailed. In the console (`/ops/subscriptions/`) each subscription has status tabs (active, suspended, expired, awaiting approval), search, and these actions: approve (trial or paid, with a duration; the owner is emailed), view (details and a status bar), edit (contact details, start and end dates, trial), renew (from the current end date if still running, else from today; can turn a trial into paid), suspend / reactivate, delete (typing the name), **log in as the subscriber's owner** (the admin's password is asked again; a bar on every page leads back to the console), and add a subscription with its owner's account. While a company is awaiting approval, suspended or expired, its team only sees a status page, the API refuses its requests, auto-publishing skips it and its client review links stop working.

### Tables

Every table is a DataTable, shown as a table on desktop and as cards on phones (as in enjazpms). A table is declared once in Python (`apps/core/tables.py`: columns, sorting, search) with one template that renders each cell and the row's card side by side (`templates/*/rows/*.html`). Long lists (subscriptions, jobs) are server-side: the page loads the header and DataTables fetches pages of rows as JSON; short ones (reports, the team) render in the page. `static/js/tables.js` sets them up and rebuilds the cards on every draw, so search, sorting and paging drive both views.

Amounts use English digits with thousands separators and two decimals (`1,000.00`) through the `money` template filter; a non-zero amount under one cent keeps up to four decimals so it doesn't read as zero.

### Roles

| Role | Can |
|---|---|
| Owner / Admin | Everything in their company, including approving and publishing posts, brand kit, team, client links, publishing accounts |
| Editor | Create plans, edit posts, send them for review, comment |
| Viewer | Read and comment |
| Client | Reads and comments on the marketing work shown to them; no access to documents, tasks, contacts, mail or the team (every page is closed to this role by default) |
| Superuser | The system console at `/ops/` (its own sidebar): overview (money, documents, users, AI budget), sign-up requests, subscriptions (with the operator switch and hard delete), users, wallet ledger, prices (read only), AI usage and cost, jobs and errors, the platform activity log and service status |

---

## Quick Start

```bash
python3 -m venv .env
source .env/bin/activate
pip install -r requirements.txt

cp secrets.example.json secrets.json   # then edit it (see below)
python manage.py migrate
python manage.py createsuperuser        # optional, for /admin/

python manage.py runserver
```

In development (`DEBUG: true`), `runserver` also runs the background worker in a thread, so one terminal is enough. In production run `manage.py run_worker` as its own service; a lock file keeps a single worker active either way.

Open http://127.0.0.1:8000/, create an account, and follow the onboarding.

### secrets.json

| Key | Purpose |
|---|---|
| `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | Standard Django settings |
| `DATABASE` | Django database dict (MySQL in production; `{"ENGINE": "django.db.backends.sqlite3", "NAME": "db.sqlite3"}` locally) |
| `AI_PROVIDER` | `anthropic` (Claude) or `deepseek` |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Claude key and model (default `claude-opus-5`) |
| `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL` | DeepSeek key and model (default `deepseek-v4-pro`; `deepseek-flash` is cheaper) |
| `DEEPSEEK_OFF_PEAK_UTC` | DeepSeek's off-peak window in UTC, `["16:30", "00:30"]` by default. DeepSeek prices (per model, cache hit/miss, peak/off-peak) are built into `apps/ai/pricing.py`, and each job's cost is stored when it runs |
| `AI_PRICE_INPUT_PER_MTOK`, `AI_PRICE_OUTPUT_PER_MTOK` | Flat USD price per million tokens for other models (Claude); without it their jobs show no cost |
| `META_INBOX_SCOPES` | `[]` by default. `["pages_read_user_content", "pages_manage_engagement", "instagram_manage_comments"]` turns on reading and answering comments. **Add these permissions to the Meta app first**: Meta fails the whole login dialog (“Sorry, something went wrong”) when it asks for one the app hasn't added |
| `META_ADS_SCOPES` | `[]` by default; `["ads_management"]` turns on paid promotion drafts once the Meta app is approved for it |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` | WhatsApp Business Cloud API system-user token and sender number id. Empty = WhatsApp approvals off |
| `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET` | Webhook verify token you choose, and the app secret that signs deliveries (defaults to `META_APP_SECRET`) |
| `WHATSAPP_REVIEW_TEMPLATE`, `WHATSAPP_TEMPLATE_LANGUAGE` | The approved review template (`wakeel_plan_review`, `ar` by default) |
| `META_INSIGHTS_SCOPES` | `[]` by default. `["read_insights", "instagram_manage_insights"]` adds reach and Instagram insights (engagement is read without them). Same rule: add them to the Meta app first, and they need app review for accounts other than the app's testers |
| `SITE_URL` | Public address of the site, used in email links and for images Instagram downloads (must be public for Instagram publishing) |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` | SMTP for password reset and notifications. Empty `EMAIL_HOST` prints emails to the console |
| `META_APP_ID`, `META_APP_SECRET`, `META_GRAPH_VERSION` | Meta app for Facebook/Instagram publishing. Add `SITE_URL/company/social/meta/callback/` as a valid OAuth redirect URI. Publishing to accounts other than the app's testers needs Meta app review for `pages_manage_posts` and `instagram_content_publish`. Set the deauthorize callback to `SITE_URL/meta/deauthorize/` and the data deletion URL to `SITE_URL/meta/data-deletion/` (also the public instructions page); the review checklist is in `docs/meta-app-review.md` |
| `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` | TikTok app (Login Kit + Content Posting API, scopes `user.info.basic`, `video.upload`): designs go to the creator's TikTok inbox to finish posting, which needs no TikTok audit. Redirect URI `SITE_URL/company/social/tiktok/callback/` (https only); add `SITE_URL/media/publish/` as a verified URL prefix so TikTok can fetch the images |
| `CHROME_PATH` | Path to Chrome/Chromium for rendering. Empty = Playwright's bundled Chromium (`playwright install chromium`) |
| `ALLOW_REGISTRATION` | Open sign-up (default `true`) |

Without a key for the selected provider the app runs but cannot generate plans or rewrite posts.
With DeepSeek, the JSON shape is described in the prompt rather than enforced by the API, so replies are validated and every field is sanitised before it is saved.

### Tests

```bash
python manage.py test apps
```

---

## Languages

The interface is Arabic (default, right-to-left) and English (left-to-right). Each user picks a language
from the switcher in the sidebar or on the sign-in pages; it's saved on their account (and in a cookie
before they sign in). The browser's language is ignored on purpose.

- Source strings are the Arabic text itself: `{% translate %}` / `{% blocktranslate %}` in templates,
  `gettext_lazy as _` in Python, `gettext()` in JavaScript (served by `/jsi18n/`). English lives in
  `locale/en/LC_MESSAGES/` (`django.po`, `djangojs.po`); the compiled `.mo` files are committed.
- After changing text: `python manage.py makemessages -l en --ignore=.env --ignore=staticfiles
  --ignore='apps/studio/templates/studio/designs/*' --no-location`, the same with `-d djangojs`,
  translate the new entries, then `python manage.py compilemessages -l en --ignore=.env`.
- Notifications and emails are rendered in each recipient's language; background jobs run in the
  language of the user who started them; plan strategy and learned lessons are written in the team's
  language. The language of the posts themselves is the company's content language setting.

## Production

Live at https://wakeelservice.com (developed by Enjaz Information Technology, operated by Banan for Information Technology W.L.L.) on `Server` (`/home/enjaz/projects/wakeel`):

| | |
|---|---|
| Web | `wakeel.service`: gunicorn on 127.0.0.1:8109 (timeout 240 s for website autofill) |
| Worker | `wakeel-worker.service`: `manage.py run_worker`, logs in `logs/worker.log` |
| Proxy | nginx site `wakeel` (static + media + proxy), Let's Encrypt certificate via certbot, behind Cloudflare |
| Database | MySQL `wakeel` (user `wakeel`); secrets in the server's `secrets.json` only |
| Rendering | Playwright's bundled Chromium (`CHROME_PATH` empty) |

Deploy updates with `./deploy.sh` after pushing to `origin/main`. The full checklist (secrets, crons, packages, migrations, Chrome, outbound mail ports) is in [docs/DEPLOY.md](docs/DEPLOY.md). Nothing is deployed, pushed or restarted unless the owner asks.

## Project layout

```
apps/
  accounts/    custom user, email login, registration
  companies/   tenants (Company), memberships & roles, media library, current-company middleware
  content/     content plans, posts, calendar, post editor, plan -> posts services
  ai/          AI client (Claude / DeepSeek) and the planning / rewriting prompts and JSON schemas
  studio/      design layouts (templates/studio/designs/), colour schemes, motifs, art direction and the Chrome renderer
  insights/    post performance from Meta, best hours, the planner's performance block, monthly reports, competitors
  inbox/       comments from Facebook and Instagram, AI triage, crisis alerts, replies
  whatsapp/    client approvals over WhatsApp (Cloud API, webhook)
  assets/      digital assets (domains, hosting, licences...) with renewal reminders, renewal log, CSV import, calendar feed, weekly digest
  ads/         paid promotion suggestions, created PAUSED in Meta
  jobs/        background job model and the run_worker command
  api/         JSON endpoints used by the front-end (status, reschedule, rewrite, render, comments, publish, job polling)
  notifications/  in-app + email notifications
  social/      Meta connection (Facebook Page + Instagram) and publishing
  ops/         the system console for superusers (/ops/): subscribers, users, ledger, prices, usage, jobs, activity, status
  core/        dashboard and its "waiting for you" panel, tenancy base classes, encrypted private storage, throttling
  credits/     the pay-as-you-go wallet, price file (pricing_v1.json), quotes (shown price = charged price), spend guards
  billing/     card top-ups through the company's operator (enjaz-operators)
  audit/       the activity log of every company
  library/     the paper library with expiry reminders; documents/ issued documents, templates, PDF/Word, approval, QR verification
  docops/      translate, summarise, extract, Word, OCR through enjaz-docai; brand/ the identity studio; identity/ letterheads
  sharing/     share links; presentations/, forms/, tasks/, notes/, contacts/, announcements/
  mail/        the company mailbox (IMAP/SMTP) and AI mail templates; assistant/ Marid, which proposes and never acts alone
templates/     pages (RTL Arabic UI)
static/        css, js, fonts, logo
```

## Roadmap

- **Next**: TikTok video (needs the shot video), direct messages in the inbox (Messenger / Instagram DMs).
- **Later**: subscriptions and billing for the SaaS (including agency plans), custom domains for agencies.
