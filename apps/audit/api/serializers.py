from rest_framework import serializers

from apps.audit.models import AuditLog


# Human-readable labels for the actions written across the codebase, so the UI
# can show an activity trail without hard-coding the vocabulary in the frontend.
ACTION_LABELS = {
    "vendor_invitation_created": "Vendor invited",
    "vendor_invitation_resent": "Invitation email resent",
    "vendor_invitation_email_updated": "Invitation email address changed",
    "vendor_submission_email_updated": "Submission email address changed",
    "vendor_submission_finalized": "Onboarding details submitted",
    "vendor_submission_sent_to_finance": "Sent to finance",
    "vendor_submission_reopened": "Reopened for correction",
    "vendor_submission_resubmitted": "Corrected and resubmitted by vendor",
    "vendor_finance_approved": "Approved by finance",
    "vendor_finance_rejected": "Rejected by finance",
    "vendor_marketing_approved": "Approved by marketing",
    "vendor_marketing_rejected": "Rejected by marketing",
    "vendor_activation_resent": "Portal activation email resent",
    "vendor_email_updated": "Vendor email updated",
    "vendor_password_reset_sent": "Password reset email sent",
    "internal_user_password_reset_sent": "Password reset email sent",
    "vendor_profile_revision_submitted": "Profile change submitted",
    "vendor_profile_revision_applied": "Profile change applied",
    "vendor_profile_revision_cancelled": "Profile change cancelled",
    "vendor_profile_revision_reopened": "Profile change reopened",
    "vendor_profile_revision_finance_approved": "Profile change approved by finance",
    "vendor_profile_revision_finance_rejected": "Profile change rejected by finance",
    "vendor_route_assignee_replaced": "Approver replaced",
    "finance_handoff_created": "Finance handoff created",
    "finance_handoff_sent": "Finance handoff email sent",
    "finance_handoff_approved": "Finance handoff approved",
    "finance_handoff_rejected": "Finance handoff rejected",
    "historical_invoice_posted": "Historical invoice posted",
    "historical_invoice_reversed": "Historical invoice reversed",
    "workflow_responsibilities_bulk_reassigned": "Responsibilities reassigned",
}


class AuditLogSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    actor_email = serializers.SerializerMethodField()
    action_label = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = [
            "id", "action", "action_label",
            "resource_type", "resource_id",
            "user", "actor_name", "actor_email",
            "metadata", "created_at",
        ]
        read_only_fields = fields

    def get_actor_name(self, obj) -> str:
        user = obj.user
        if not user:
            return "System"
        full_name = ""
        if hasattr(user, "get_full_name"):
            full_name = (user.get_full_name() or "").strip()
        return full_name or getattr(user, "email", "") or "System"

    def get_actor_email(self, obj) -> str:
        return getattr(obj.user, "email", "") or ""

    def get_action_label(self, obj) -> str:
        return ACTION_LABELS.get(obj.action, obj.action.replace("_", " ").capitalize())
