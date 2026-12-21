from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.tenancy import CompanyScopedModel


class AuditEvent(CompanyScopedModel):
    """One thing somebody did that matters later: who, when, from where. Append-only: a row is never changed or
    removed by the application (only deleting the company takes its rows with it)."""

    DOC_REVOKED, DOC_REINSTATED = 'document.revoked', 'document.reinstated'
    DOC_INVOICED, DOC_PAID, DOC_UNPAID = 'document.invoiced', 'document.paid', 'document.unpaid'
    DOC_QR_CHANGED, DOC_PRINTED_VERIFIABLE = 'document.qr_changed', 'document.printed_verifiable'
    DOC_OPENED, DOC_EMAILED = 'document.opened', 'document.emailed'
    COMPANY_EXPORTED = 'company.exported'
    MAIL_CONNECTED, MAIL_DISCONNECTED = 'mail.connected', 'mail.disconnected'
    MAIL_OPENED, MAIL_SENT = 'mail.opened', 'mail.sent'
    DOC_SUBMITTED, DOC_APPROVED, DOC_REJECTED = 'document.submitted', 'document.approved', 'document.rejected'
    SHARE_CREATED, SHARE_REVOKED = 'share.created', 'share.revoked'
    TEAM_INVITED, TEAM_JOINED, TEAM_REMOVED = 'team.invited', 'team.joined', 'team.removed'
    TEAM_ROLE_CHANGED, TEAM_INVITE_REVOKED = 'team.role_changed', 'team.invite_revoked'
    RECORD_UPLOADED, RECORD_CHANGED, RECORD_DELETED = 'record.uploaded', 'record.changed', 'record.deleted'
    ASSET_CREATED, ASSET_CHANGED, ASSET_DELETED = 'asset.created', 'asset.changed', 'asset.deleted'
    ASSET_RENEWED, ASSET_IMPORTED, ASSET_CALENDAR = 'asset.renewed', 'asset.imported', 'asset.calendar'
    PRESENTATION_CREATED, PRESENTATION_DELETED = 'presentation.created', 'presentation.deleted'
    FORM_CREATED, FORM_UPDATED, FORM_DELETED = 'form.created', 'form.updated', 'form.deleted'
    FORM_OPENED, FORM_CLOSED, FORM_EXPORTED = 'form.opened', 'form.closed', 'form.exported'
    TASK_CREATED, TASK_UPDATED, TASK_STATUS, TASK_DELETED = 'task.created', 'task.updated', 'task.status', 'task.deleted'
    TASK_ATTACHED, TASK_FILE_REMOVED = 'task.attached', 'task.file_removed'
    CONTACT_CREATED, CONTACT_UPDATED, CONTACT_DELETED = 'contact.created', 'contact.updated', 'contact.deleted'
    PORTAL_OPENED, PORTAL_CLOSED = 'contact.portal_opened', 'contact.portal_closed'
    ANNOUNCEMENT_PUBLISHED, ANNOUNCEMENT_UPDATED = 'announcement.published', 'announcement.updated'
    ANNOUNCEMENT_DELETED = 'announcement.deleted'
    ASSISTANT_ACTION, ASSISTANT_ASKED = 'assistant.action', 'assistant.ask_document'
    # Every delete leaves a line (Khattab Test KT-05).
    DOC_DELETED, TEMPLATE_DELETED, AI_RESULT_DELETED = 'document.deleted', 'template.deleted', 'ai_result.deleted'
    LETTERHEAD_DELETED, MEDIA_DELETED, POST_DELETED, PLAN_DELETED = 'letterhead.deleted', 'media.deleted', 'post.deleted', 'plan.deleted'
    COMPETITOR_DELETED, AD_DELETED, MAIL_TEMPLATE_DELETED = 'competitor.deleted', 'ad.deleted', 'mail_template.deleted'
    FORM_RESPONSE_DELETED, FORM_QUESTION_DELETED, CONTACT_LOG_DELETED = 'form.response_deleted', 'form.question_deleted', 'contact.log_deleted'
    BRAND_CREATED, BRAND_KIT_STARTED, BRAND_KIT_REST = 'brand.created', 'brand.kit_started', 'brand.kit_rest'
    BRAND_LOGO_CHOSEN, BRAND_DELETED, BRAND_LETTERHEAD = 'brand.logo_chosen', 'brand.deleted', 'brand.letterhead_adopted'
    BRAND_SIGNATURE, BRAND_TEMPLATE = 'brand.signature_adopted', 'brand.template_adopted'
    ACTIONS = {
        DOC_QR_CHANGED: _('Added or removed the verification QR code of a document'),
        DOC_PRINTED_VERIFIABLE: _('Opened a document with a verification QR code for printing'),
        DOC_OPENED: _('Opened the text of a document'),
        DOC_EMAILED: _('Sent a document by e-mail'),
        COMPANY_EXPORTED: _('Exported all the data of the company'),
        MAIL_CONNECTED: _('Connected the company mailbox'),
        MAIL_DISCONNECTED: _('Disconnected the company mailbox'),
        MAIL_OPENED: _('Opened a message of the company mailbox'),
        MAIL_SENT: _('Sent a message from the company mailbox'),
        DOC_SUBMITTED: _('Sent a document for approval'),
        DOC_APPROVED: _('Approved a document'),
        DOC_REJECTED: _('Rejected a document'),
        DOC_REVOKED: _('Cancelled a document (its verification page now says so)'),
        DOC_INVOICED: _('Made an invoice from a document'),
        DOC_PAID: _('Marked an invoice as paid'),
        DOC_UNPAID: _('Marked an invoice as not paid'),
        DOC_REINSTATED: _('Reinstated a cancelled document'),
        SHARE_CREATED: _('Made a link to share a document'),
        SHARE_REVOKED: _('Cancelled a sharing link'),
        TEAM_INVITED: _('Invited someone to the company'),
        TEAM_JOINED: _('Joined the company'),
        TEAM_REMOVED: _('Removed a member'),
        TEAM_ROLE_CHANGED: _("Changed a member's role"),
        TEAM_INVITE_REVOKED: _('Cancelled an invitation'),
        RECORD_UPLOADED: _('Uploaded a document to the library'),
        RECORD_CHANGED: _('Changed a document of the library'),
        RECORD_DELETED: _('Deleted a document from the library'),
        ASSET_CREATED: _('Added a digital asset'),
        ASSET_CHANGED: _('Changed a digital asset'),
        ASSET_DELETED: _('Deleted a digital asset'),
        ASSET_RENEWED: _('Marked a digital asset as renewed'),
        ASSET_IMPORTED: _('Imported digital assets from a file'),
        ASSET_CALENDAR: _('Made a new address for the renewal calendar'),
        PRESENTATION_CREATED: _('Ordered a presentation'),
        PRESENTATION_DELETED: _('Deleted a presentation'),
        FORM_CREATED: _('Created a form'),
        FORM_UPDATED: _('Changed the settings of a form'),
        FORM_DELETED: _('Deleted a form and its answers'),
        FORM_OPENED: _('Opened a form for answers'),
        FORM_CLOSED: _('Closed a form'),
        FORM_EXPORTED: _('Downloaded the answers of a form'),
        TASK_CREATED: _('Added a task'),
        TASK_UPDATED: _('Changed a task'),
        TASK_STATUS: _('Changed the status of a task'),
        TASK_DELETED: _('Deleted a task'),
        TASK_ATTACHED: _('Attached a file to a task'),
        TASK_FILE_REMOVED: _('Removed a file from a task'),
        CONTACT_CREATED: _('Added a contact'),
        CONTACT_UPDATED: _('Changed a contact'),
        CONTACT_DELETED: _('Deleted a contact and its history'),
        PORTAL_OPENED: _('Made a link to a client portal'),
        PORTAL_CLOSED: _('Cancelled the link to a client portal'),
        ANNOUNCEMENT_PUBLISHED: _('Published an announcement'),
        ANNOUNCEMENT_UPDATED: _('Changed an announcement'),
        ANNOUNCEMENT_DELETED: _('Deleted an announcement'),
        ASSISTANT_ACTION: _('Approved a suggestion of Marid'),
        ASSISTANT_ASKED: _('Asked Marid a question about a document'),
        DOC_DELETED: _('Deleted a document that was never issued'),
        TEMPLATE_DELETED: _('Deleted a document template'),
        AI_RESULT_DELETED: _('Deleted a result of the AI services'),
        LETTERHEAD_DELETED: _('Deleted a letterhead'),
        MEDIA_DELETED: _('Deleted a photo from the media library'),
        POST_DELETED: _('Deleted a post'),
        PLAN_DELETED: _('Deleted a content plan'),
        COMPETITOR_DELETED: _('Deleted a competitor'),
        AD_DELETED: _('Deleted a promotion draft'),
        MAIL_TEMPLATE_DELETED: _('Deleted an e-mail template'),
        FORM_RESPONSE_DELETED: _('Deleted an answer of a form'),
        FORM_QUESTION_DELETED: _('Deleted a question of a form'),
        CONTACT_LOG_DELETED: _('Deleted a note from the history of a contact'),
        BRAND_CREATED: _('Ordered a piece of the company identity'),
        BRAND_KIT_STARTED: _('Started the whole identity kit'),
        BRAND_KIT_REST: _('Ordered the rest of the identity kit'),
        BRAND_LOGO_CHOSEN: _('Chose the company logo (its colours and fonts became the identity)'),
        BRAND_DELETED: _('Deleted a piece of the company identity'),
        BRAND_LETTERHEAD: _('Made a studio design the company letterhead'),
        BRAND_SIGNATURE: _('Made a studio e-mail signature a template of the company mailbox'),
        BRAND_TEMPLATE: _('Made a studio design a document template'),
    }

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    user_email = models.CharField(max_length=254, blank=True)     # kept even if the account is later deleted
    action = models.CharField(max_length=40, db_index=True)
    target = models.CharField(max_length=200, blank=True)         # what it was about: "logo", "Document 12"
    detail = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.action} {self.target}'

    @property
    def label(self):
        return self.ACTIONS.get(self.action, self.action)

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise PermissionError('An audit event is never changed.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError('An audit event is never deleted.')
