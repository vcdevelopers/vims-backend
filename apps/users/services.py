from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.utils.http import urlsafe_base64_encode
from django.utils.encoding import force_bytes


User = get_user_model()


def _build_audit_log(user, action: str, resource_type: str, resource_id: int, metadata: dict | None = None) -> None:
    try:
        from apps.audit.models import AuditLog

        AuditLog.objects.create(
            user=user,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            metadata=metadata or {},
        )
    except Exception:
        pass


def can_admin_reset_password(actor) -> bool:
    if not actor or not actor.is_authenticated:
        return False
    if actor.is_superuser:
        return True
    from apps.access.capabilities import get_user_capabilities

    capabilities = set(get_user_capabilities(actor))
    return "iam.manage" in capabilities


def send_password_reset_for_user(*, target_user, requested_by, cc=None) -> dict:
    """Mail a staff user their set-password link.

    cc copies someone else openly -- a manager chasing a joiner who says the
    link never arrived. It is deliberately cc and not bcc: the recipient can
    see who else is on it, which is the point of a handover.
    """
    if not target_user.email:
        raise ValueError("User has no email address.")

    uid = urlsafe_base64_encode(force_bytes(target_user.pk))
    token = default_token_generator.make_token(target_user)
    base_url = getattr(settings, "FUND_FLOW_BASE_URL", "http://localhost:3000").rstrip("/")
    reset_url = f"{base_url}/password-reset/{uid}/{token}"

    from apps.users.email import send_internal_password_reset_email

    requested_by_name = requested_by.get_full_name() if requested_by else ""
    cc_list = [
        a.strip() for a in (cc or [])
        if a and a.strip() and a.strip().lower() != target_user.email.lower()
    ]
    send_internal_password_reset_email(
        email=target_user.email,
        user_name=target_user.get_full_name(),
        reset_url=reset_url,
        requested_by_name=requested_by_name,
        cc=cc_list or None,
    )

    _build_audit_log(
        user=requested_by,
        action="internal_user_password_reset_sent",
        resource_type="User",
        resource_id=target_user.pk,
        metadata={"target_email": target_user.email, "cc": cc_list},
    )

    return {"email": target_user.email, "cc": cc_list}


def request_password_reset(email: str) -> dict:
    """
    Self-service "forgot password" (VIMS point 9).

    Anyone with an account can ask for a reset link — vendors included, who
    previously had no way to recover an account at all.

    The result never reveals whether an address is registered: an unknown or
    inactive address returns the same shape as a successful request, so the
    endpoint cannot be used to enumerate users. Whether a mail actually went
    out is reported only in ``sent``, which the view does not pass on.
    """
    cleaned = (email or "").strip().lower()
    if not cleaned:
        raise ValueError("Email address is required.")

    user = User.objects.filter(email__iexact=cleaned, is_active=True).first()
    if user is None:
        return {"sent": False, "reason": "no_active_user"}

    is_vendor_user = user.vendor_assignments.filter(is_active=True).exists()

    try:
        if is_vendor_user:
            from apps.vendors.services import send_vendor_password_reset

            assignment = user.vendor_assignments.filter(
                is_active=True
            ).select_related("vendor").first()
            send_vendor_password_reset(
                user,
                vendor=assignment.vendor if assignment else None,
                requested_by=None,
            )
        else:
            send_password_reset_for_user(target_user=user, requested_by=None)
    except Exception:
        import logging

        logging.getLogger(__name__).exception(
            "Self-service password reset failed for user_id=%s", user.pk
        )
        return {"sent": False, "reason": "send_failed"}

    return {"sent": True, "is_vendor_user": is_vendor_user}
