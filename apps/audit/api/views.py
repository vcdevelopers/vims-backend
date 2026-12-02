from django.db.models import Q
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.api.serializers import AuditLogSerializer
from apps.audit.models import AuditLog


class AuditLogPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 500


def _serialize_page(request, queryset):
    paginator = AuditLogPagination()
    page = paginator.paginate_queryset(queryset, request)
    data = AuditLogSerializer(page, many=True).data
    return paginator.get_paginated_response(data)


class AuditLogListView(APIView):
    """
    GET /api/v1/audit/logs/

    Read-only activity trail. Deliberately readable by every authenticated
    user so that "invited by whom" and the rest of the history are visible to
    all roles, not just admins (VIMS point 5).

    Filters: resource_type, resource_id, action, user, since, until
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = AuditLog.objects.select_related("user").all()
        params = request.query_params

        if resource_type := params.get("resource_type"):
            qs = qs.filter(resource_type__iexact=resource_type)
        if resource_id := params.get("resource_id"):
            if not str(resource_id).isdigit():
                return Response(
                    {"detail": "resource_id must be a number."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(resource_id=resource_id)
        if action := params.get("action"):
            qs = qs.filter(action__iexact=action)
        if user_id := params.get("user"):
            if not str(user_id).isdigit():
                return Response(
                    {"detail": "user must be a number."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(user_id=user_id)
        if since := params.get("since"):
            qs = qs.filter(created_at__gte=since)
        if until := params.get("until"):
            qs = qs.filter(created_at__lte=until)

        return _serialize_page(request, qs.order_by("-created_at", "-id"))


class VendorAuditTrailView(APIView):
    """
    GET /api/v1/audit/vendor-trail/<vendor_id>/

    One combined trail for a vendor: the invitation (who invited them), the
    onboarding submission, any profile revisions, and the vendor record.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, vendor_id):
        from apps.vendors.models import Vendor

        vendor = Vendor.objects.filter(pk=vendor_id).select_related(
            "onboarding_submission", "onboarding_submission__invitation"
        ).first()
        if vendor is None:
            return Response({"detail": "Vendor not found."}, status=status.HTTP_404_NOT_FOUND)

        submission = vendor.onboarding_submission
        invitation = getattr(submission, "invitation", None) if submission else None
        revision_ids = list(vendor.profile_revisions.values_list("id", flat=True))

        criteria = Q(resource_type="Vendor", resource_id=vendor.pk)
        if submission is not None:
            criteria |= Q(resource_type="VendorOnboardingSubmission", resource_id=submission.pk)
        if invitation is not None:
            criteria |= Q(resource_type="VendorInvitation", resource_id=invitation.pk)
        if revision_ids:
            criteria |= Q(resource_type="VendorProfileRevision", resource_id__in=revision_ids)

        qs = AuditLog.objects.select_related("user").filter(criteria).order_by("-created_at", "-id")

        invited_by = getattr(invitation, "invited_by", None)
        invited_by_name = ""
        if invited_by:
            invited_by_name = (
                (invited_by.get_full_name() or "").strip() or getattr(invited_by, "email", "")
            )

        response = _serialize_page(request, qs)
        response.data["vendor"] = {
            "id": vendor.pk,
            "vendor_name": vendor.vendor_name,
            "invited_by_name": invited_by_name,
            "invited_by_email": getattr(invited_by, "email", "") or "",
            "invited_at": getattr(invitation, "created_at", None),
            "invitation_id": getattr(invitation, "pk", None),
            "submission_id": getattr(submission, "pk", None),
        }
        return response


class InvoiceAuditTrailView(APIView):
    """
    GET /api/v1/audit/invoice-trail/<invoice_id>/

    Activity trail for one invoice, plus the "invited by whom" details of the
    vendor that raised it, so the same information is visible on the invoice
    submission screens (VIMS point 5).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, invoice_id):
        from apps.invoices.models import Invoice

        invoice = Invoice.objects.filter(pk=invoice_id).select_related(
            "vendor",
            "vendor__onboarding_submission",
            "vendor__onboarding_submission__invitation",
        ).first()
        if invoice is None:
            return Response({"detail": "Invoice not found."}, status=status.HTTP_404_NOT_FOUND)

        criteria = Q(resource_type__iexact="invoice", resource_id=invoice.pk)
        qs = AuditLog.objects.select_related("user").filter(criteria).order_by("-created_at", "-id")

        vendor = invoice.vendor
        submission = getattr(vendor, "onboarding_submission", None) if vendor else None
        invitation = getattr(submission, "invitation", None) if submission else None
        invited_by = getattr(invitation, "invited_by", None)
        invited_by_name = ""
        if invited_by:
            invited_by_name = (
                (invited_by.get_full_name() or "").strip() or getattr(invited_by, "email", "")
            )

        response = _serialize_page(request, qs)
        response.data["invoice"] = {
            "id": invoice.pk,
            "vendor_id": getattr(vendor, "pk", None),
            "vendor_name": getattr(vendor, "vendor_name", ""),
            "invited_by_name": invited_by_name,
            "invited_by_email": getattr(invited_by, "email", "") or "",
            "invited_at": getattr(invitation, "created_at", None),
        }
        return response
