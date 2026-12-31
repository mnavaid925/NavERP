import secrets

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.ArchivalPreservation.ArchiveRetrievalRequests import (
    ArchiveGrantIssueForm,
    ArchiveRetrievalRequestForm,
)
from apps.documents.models.ArchivalPreservation.ArchivalPackages import ArchivalPackage
from apps.documents.models.ArchivalPreservation.ArchiveRetrievalRequests import (
    ArchiveRetrievalRequest,
)
from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold
from apps.documents.views._common import documents_object, documents_scope, paginate_queryset
from apps.documents.views.ArchivalPreservation._audit import _USE_REQUEST_USER, record_archival_audit

REVEAL_SESSION_KEY = "_drhy_grant_reveal"
GRANT_LOCKOUT_THRESHOLD = 5
GRANT_LOCKOUT_TTL = 900


def _incr_cache_counter(key, ttl=GRANT_LOCKOUT_TTL):
    cache.add(key, 0, timeout=ttl)
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=ttl)
        return 1


def _record_retrieval_audit(
    request,
    req,
    action_type,
    details=None,
    is_success=True,
    failure_reason="",
    actor_override=_USE_REQUEST_USER,
):
    return record_archival_audit(
        request,
        tenant=req.tenant,
        document=req.document,
        version=req.archival_package.version if req.archival_package_id else None,
        action_type=action_type,
        details=details,
        is_success=is_success,
        failure_reason=failure_reason,
        actor_override=actor_override,
        fallback_email=req.recipient_email,
    )


def _is_tenant_admin(user):
    return bool(user.is_superuser or getattr(user, "is_tenant_admin", False))


def _apply_sensitive_headers(response):
    response["Cache-Control"] = "no-store, private"
    response["Pragma"] = "no-cache"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _check_retrieval_mutable(request, req):
    if not _is_tenant_admin(request.user) and req.requested_by_id != request.user.id:
        raise PermissionDenied("Only the requester or a tenant administrator can modify this retrieval request.")
    if req.status not in ("requested", "pending_approval"):
        raise PermissionDenied("Only requested or pending approval retrieval requests can be modified or deleted.")


@login_required
def archive_retrieval_request_list(request):
    now = timezone.now()
    qs = documents_scope(
        ArchiveRetrievalRequest.objects.select_related(
            "archival_package",
            "document",
            "requested_by",
        ).defer("passcode_hash", "business_justification", "rejection_reason", "notes"),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(title__icontains=q)
            | Q(document__number__icontains=q)
            | Q(archival_package__number__icontains=q)
            | Q(recipient_name__icontains=q)
            | Q(recipient_email__icontains=q)
        )

    status = request.GET.get("status", "").strip()
    if status in dict(ArchiveRetrievalRequest.STATUS_CHOICES):
        qs = qs.filter(status=status)

    request_type = request.GET.get("request_type", "").strip()
    if request_type in dict(ArchiveRetrievalRequest.REQUEST_TYPE_CHOICES):
        qs = qs.filter(request_type=request_type)

    retrieval_tier = request.GET.get("retrieval_tier", "").strip()
    if retrieval_tier in dict(ArchiveRetrievalRequest.RETRIEVAL_TIER_CHOICES):
        qs = qs.filter(retrieval_tier=retrieval_tier)

    stats = qs.aggregate(
        total_count=Count("id"),
        pending_count=Count("id", filter=Q(status__in=["requested", "pending_approval"])),
        ready_count=Count("id", filter=Q(status="ready")),
        active_grants_count=Count(
            "id",
            filter=Q(is_grant_active=True, revoked_at__isnull=True)
            & (Q(grant_expires_at__isnull=True) | Q(grant_expires_at__gt=now)),
        ),
        overdue_rearchive_count=Count(
            "id",
            filter=Q(status="ready", re_archive_due_at__lt=now),
        ),
    )
    page_obj = paginate_queryset(qs, request, total_count=stats["total_count"] or 0)

    return render(
        request,
        "documents/archival/archive_retrieval_request/list.html",
        {
            "requests_list": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": stats["total_count"] or 0,
            "pending_count": stats["pending_count"] or 0,
            "ready_count": stats["ready_count"] or 0,
            "active_grants_count": stats["active_grants_count"] or 0,
            "overdue_rearchive_count": stats["overdue_rearchive_count"] or 0,
            "status_choices": ArchiveRetrievalRequest.STATUS_CHOICES,
            "request_type_choices": ArchiveRetrievalRequest.REQUEST_TYPE_CHOICES,
            "retrieval_tier_choices": ArchiveRetrievalRequest.RETRIEVAL_TIER_CHOICES,
            "q": q,
            "status": status,
            "request_type": request_type,
            "retrieval_tier": retrieval_tier,
            "is_admin": _is_tenant_admin(request.user),
        },
    )


@login_required
def archive_retrieval_request_create(request):
    if request.method == "POST":
        form = ArchiveRetrievalRequestForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                req = form.save(commit=False)
                req.tenant = request.tenant
                req.requested_by = request.user
                req.status = "requested"
                req.legal_hold_checked = False
                req.save()
                write_audit_log(
                    request.user,
                    req,
                    "create",
                    {"detail": f"Created archive retrieval request {req.number} ({req.request_type})"},
                    tenant=request.tenant,
                )
                _record_retrieval_audit(
                    request,
                    req,
                    "rehydration_requested",
                    {"request_number": req.number, "request_type": req.request_type, "tier": req.retrieval_tier},
                )
            messages.success(request, f"Retrieval request {req.number} created.")
            return redirect("documents:archive_retrieval_request_detail", pk=req.pk)
    else:
        form = ArchiveRetrievalRequestForm(tenant=request.tenant)

    return render(
        request,
        "documents/archival/archive_retrieval_request/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def archive_retrieval_request_detail(request, pk):
    req = documents_object(
        request,
        ArchiveRetrievalRequest,
        pk,
        select_related=(
            "archival_package",
            "archival_package__policy",
            "document",
            "target_volume",
            "recipient_party",
            "core_restore_record",
            "requested_by",
            "approved_by",
            "revoked_by",
        ),
    )
    raw_reveal = request.session.pop(REVEAL_SESSION_KEY, None)
    grant_reveal = (
        raw_reveal
        if isinstance(raw_reveal, dict)
        and raw_reveal.get("pk") == req.pk
        and raw_reveal.get("user_id") == request.user.id
        and raw_reveal.get("tenant_id") == (request.tenant.id if request.tenant else None)
        else None
    )
    active_legal_holds = list(
        DocumentLegalHold.objects.filter(
            tenant=request.tenant,
            document=req.document,
            is_active=True,
        ).select_related("placed_by")
    )
    grant_form = ArchiveGrantIssueForm(
        initial={
            "duration_hours": req.access_duration_hours,
            "max_downloads": req.max_downloads,
            "allow_download": req.allow_download,
        }
    )
    is_admin = _is_tenant_admin(request.user)
    can_edit_delete = (
        (is_admin or req.requested_by_id == request.user.id)
        and req.status in ("requested", "pending_approval")
    )
    response = render(
        request,
        "documents/archival/archive_retrieval_request/detail.html",
        {
            "req": req,
            "grant_form": grant_form,
            "grant_reveal": grant_reveal,
            "active_legal_holds": active_legal_holds,
            "now": timezone.now(),
            "can_edit_delete": can_edit_delete,
        },
    )
    if grant_reveal:
        _apply_sensitive_headers(response)
    return response


@login_required
def archive_retrieval_request_edit(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            req = get_object_or_404(
                ArchiveRetrievalRequest.objects.select_for_update().filter(tenant=request.tenant),
                pk=pk,
            )
            _check_retrieval_mutable(request, req)
            form = ArchiveRetrievalRequestForm(request.POST, instance=req, tenant=request.tenant)
            if form.is_valid():
                req = form.save()
                write_audit_log(
                    request.user,
                    req,
                    "update",
                    {"detail": f"Updated archive retrieval request {req.number}"},
                    tenant=request.tenant,
                )
                messages.success(request, f"Retrieval request {req.number} updated.")
                return redirect("documents:archive_retrieval_request_detail", pk=req.pk)
    else:
        req = documents_object(request, ArchiveRetrievalRequest, pk)
        _check_retrieval_mutable(request, req)
        form = ArchiveRetrievalRequestForm(instance=req, tenant=request.tenant)

    return render(
        request,
        "documents/archival/archive_retrieval_request/form.html",
        {"form": form, "req": req, "is_edit": True},
    )


@login_required
@require_POST
def archive_retrieval_request_delete(request, pk):
    with transaction.atomic():
        req = get_object_or_404(
            ArchiveRetrievalRequest.objects.select_for_update().filter(tenant=request.tenant),
            pk=pk,
        )
        _check_retrieval_mutable(request, req)
        label = req.number
        write_audit_log(
            request.user,
            req,
            "delete",
            {"detail": f"Deleted archive retrieval request {label}"},
            tenant=request.tenant,
        )
        req.delete()
    messages.success(request, f"Retrieval request {label} deleted.")
    return redirect("documents:archive_retrieval_request_list")


@tenant_admin_required
@require_POST
def archive_retrieval_request_approve(request, pk):
    with transaction.atomic():
        req = get_object_or_404(
            ArchiveRetrievalRequest.objects.select_for_update()
            .select_related("document", "archival_package")
            .filter(tenant=request.tenant),
            pk=pk,
        )
        if req.status not in ("requested", "pending_approval"):
            messages.error(request, f"Request {req.number} cannot be approved from status '{req.get_status_display()}'.")
            return redirect("documents:archive_retrieval_request_detail", pk=req.pk)
        active_hold_count = DocumentLegalHold.objects.filter(
            tenant=request.tenant,
            document=req.document,
            is_active=True,
        ).count()
        req.status = "approved"
        req.approved_by = request.user
        req.approved_at = timezone.now()
        req.legal_hold_checked = True
        req.save(update_fields=["status", "approved_by", "approved_at", "legal_hold_checked", "updated_at"])
        write_audit_log(
            request.user,
            req,
            "update",
            {"detail": f"Approved archive retrieval request {req.number} (active_hold_count={active_hold_count})."},
            tenant=request.tenant,
        )
        _record_retrieval_audit(
            request,
            req,
            "workflow_approved",
            {"request_number": req.number, "active_hold_count": active_hold_count},
        )
    messages.success(request, f"Retrieval request {req.number} approved.")
    return redirect("documents:archive_retrieval_request_detail", pk=req.pk)


@tenant_admin_required
@require_POST
def archive_retrieval_request_reject(request, pk):
    reason = request.POST.get("rejection_reason", "").strip()
    with transaction.atomic():
        req = get_object_or_404(
            ArchiveRetrievalRequest.objects.select_for_update()
            .select_related("document", "archival_package")
            .filter(tenant=request.tenant),
            pk=pk,
        )
        if req.status not in ("requested", "pending_approval", "approved"):
            messages.error(request, f"Request {req.number} cannot be rejected from status '{req.get_status_display()}'.")
            return redirect("documents:archive_retrieval_request_detail", pk=req.pk)
        now = timezone.now()
        update_fields = ["status", "rejection_reason", "approved_by", "approved_at", "updated_at"]
        req.status = "rejected"
        req.rejection_reason = reason
        req.approved_by = request.user
        req.approved_at = now
        if req.is_grant_active:
            req.is_grant_active = False
            req.revoked_by = request.user
            req.revoked_at = now
            update_fields.extend(["is_grant_active", "revoked_by", "revoked_at"])
        req.save(update_fields=update_fields)
        write_audit_log(
            request.user,
            req,
            "update",
            {"detail": f"Rejected archive retrieval request {req.number}."},
            tenant=request.tenant,
        )
        _record_retrieval_audit(
            request,
            req,
            "workflow_rejected",
            {"request_number": req.number, "reason": reason[:200]},
            is_success=False,
            failure_reason="rejected",
        )
    messages.success(request, f"Retrieval request {req.number} rejected.")
    return redirect("documents:archive_retrieval_request_detail", pk=req.pk)


@tenant_admin_required
@require_POST
def archive_retrieval_request_mark_ready(request, pk):
    with transaction.atomic():
        req = get_object_or_404(
            ArchiveRetrievalRequest.objects.select_for_update()
            .select_related("archival_package__policy", "document")
            .filter(tenant=request.tenant),
            pk=pk,
        )
        if req.status not in ("approved", "rehydrating"):
            messages.error(request, f"Request {req.number} must be approved or rehydrating before marking ready.")
            return redirect("documents:archive_retrieval_request_detail", pk=req.pk)
        req.mark_ready()
        write_audit_log(
            request.user,
            req,
            "update",
            {"detail": f"Marked archive retrieval request {req.number} ready (cooldown until {req.cooldown_until.date()})."},
            tenant=request.tenant,
        )
        _record_retrieval_audit(
            request,
            req,
            "rehydration_requested",
            {"request_number": req.number, "event": "rehydration_ready", "status": "ready"},
        )
    messages.success(request, f"Retrieval request {req.number} marked Ready.")
    return redirect("documents:archive_retrieval_request_detail", pk=req.pk)


@tenant_admin_required
@require_POST
def archive_retrieval_request_issue_grant(request, pk):
    form = ArchiveGrantIssueForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Invalid grant options: " + "; ".join(sum(form.errors.values(), [])))
        return redirect("documents:archive_retrieval_request_detail", pk=pk)

    raw_passcode = form.cleaned_data.get("grant_passcode") or secrets.token_urlsafe(12)
    duration_hours = form.cleaned_data.get("duration_hours")
    max_downloads = form.cleaned_data.get("max_downloads")
    allow_download = form.cleaned_data.get("allow_download") if "allow_download" in form.data else None

    with transaction.atomic():
        req = get_object_or_404(
            ArchiveRetrievalRequest.objects.select_for_update()
            .select_related("document", "archival_package")
            .filter(tenant=request.tenant),
            pk=pk,
        )
        if req.status not in ("approved", "rehydrating", "ready"):
            messages.error(request, f"Approve {req.number} before issuing a temporary access grant.")
            return redirect("documents:archive_retrieval_request_detail", pk=req.pk)
        req.issue_grant(
            raw_passcode=raw_passcode,
            duration_hours=duration_hours,
            max_downloads=max_downloads,
            allow_download=allow_download,
        )
        write_audit_log(
            request.user,
            req,
            "update",
            {"detail": f"Issued scoped temporary access grant for {req.number} (expires {req.grant_expires_at.isoformat()})."},
            tenant=request.tenant,
        )
        _record_retrieval_audit(
            request,
            req,
            "archive_access_granted",
            {
                "request_number": req.number,
                "expires_at": req.grant_expires_at.isoformat() if req.grant_expires_at else None,
                "max_downloads": req.max_downloads,
            },
        )

    # L25: Reveal generated token/passcode ONCE via pop-once session key after commit — never messages.
    request.session[REVEAL_SESSION_KEY] = {
        "pk": req.pk,
        "user_id": request.user.id,
        "tenant_id": request.tenant.id if request.tenant else None,
        "token": req.access_token,
        "passcode": raw_passcode,
    }

    messages.success(request, f"Temporary access grant issued for {req.number}. Copy the one-time credentials shown below.")
    return redirect("documents:archive_retrieval_request_detail", pk=req.pk)


@tenant_admin_required
@require_POST
def archive_retrieval_request_revoke_grant(request, pk):
    with transaction.atomic():
        req = get_object_or_404(
            ArchiveRetrievalRequest.objects.select_for_update()
            .select_related("document", "archival_package")
            .filter(tenant=request.tenant),
            pk=pk,
        )
        if not (req.is_grant_active and req.revoked_at is None):
            messages.warning(request, f"No active temporary access grant to revoke on {req.number}.")
            return redirect("documents:archive_retrieval_request_detail", pk=req.pk)
        req.revoke_grant(request.user)
        write_audit_log(
            request.user,
            req,
            "update",
            {"detail": f"Revoked temporary access grant for {req.number}."},
            tenant=request.tenant,
        )
        _record_retrieval_audit(request, req, "share_revoked", {"request_number": req.number})

    messages.success(request, f"Temporary access grant for {req.number} revoked.")
    return redirect("documents:archive_retrieval_request_detail", pk=req.pk)


@never_cache
def archive_retrieval_request_grant_view(request, token):
    """Token + passcode gated temporary archive access viewer (deliberately not login_required)."""
    req = get_object_or_404(
        ArchiveRetrievalRequest.objects.select_related("archival_package", "document", "archival_package__version"),
        access_token=token,
    )
    if not req.is_grant_usable:
        return _apply_sensitive_headers(
            render(
                request,
                "documents/archival/archive_retrieval_request/grant_view.html",
                {
                    "req": None,
                    "unlocked": False,
                    "error_message": "This temporary archive access grant is expired, revoked, or exhausted.",
                    "package": None,
                    "expired_or_revoked": True,
                },
                status=403,
            )
        )

    error_message = ""
    unlocked = False
    package = None
    resp_status = 200

    if request.method == "POST":
        client_ip = (request.META.get("REMOTE_ADDR") or "unknown")[:64]
        tok_key = f"drhy_fail_tok:{req.pk}"
        ip_key = f"drhy_fail_ip:{req.pk}:{client_ip}"
        if (cache.get(tok_key, 0) >= GRANT_LOCKOUT_THRESHOLD) or (cache.get(ip_key, 0) >= GRANT_LOCKOUT_THRESHOLD):
            _record_retrieval_audit(
                request,
                req,
                "archive_access_granted",
                {"request_number": req.number, "event": "passcode_lockout"},
                is_success=False,
                failure_reason="rate_limited",
                actor_override=None,
            )
            error_message = "Too many failed passcode attempts. Try again in 15 minutes."
            resp_status = 429
        else:
            raw_passcode = request.POST.get("passcode", "")
            if req.check_passcode(raw_passcode):
                now = timezone.now()
                with transaction.atomic():
                    eligible_pkg_ids = ArchivalPackage.objects.filter(
                        tenant_id=req.tenant_id,
                    ).exclude(
                        oais_status__in=("quarantined", "destroyed"),
                    ).values("pk")
                    updated = ArchiveRetrievalRequest.objects.filter(
                        pk=req.pk,
                        status__in=ArchiveRetrievalRequest.USABLE_GRANT_STATUSES,
                        is_grant_active=True,
                        revoked_at__isnull=True,
                        grant_expires_at__gt=now,
                        download_count__lt=F("max_downloads"),
                        archival_package_id__in=eligible_pkg_ids,
                    ).update(
                        download_count=F("download_count") + 1,
                        last_accessed_at=now,
                    )
                    if updated == 1:
                        cache.delete_many([tok_key, ip_key])
                        req.refresh_from_db(fields=["download_count", "last_accessed_at"])
                        unlocked = True
                        package = req.archival_package
                        _record_retrieval_audit(
                            request,
                            req,
                            "archive_access_granted",
                            {"request_number": req.number, "access_count": req.download_count},
                            actor_override=None,
                        )
                    else:
                        error_message = "This temporary access grant has expired or reached its maximum access count."
                        resp_status = 403
            else:
                _incr_cache_counter(tok_key)
                _incr_cache_counter(ip_key)
                _record_retrieval_audit(
                    request,
                    req,
                    "archive_access_granted",
                    {"request_number": req.number, "event": "invalid_passcode"},
                    is_success=False,
                    failure_reason="invalid_passcode",
                    actor_override=None,
                )
                error_message = "Invalid passcode."
                resp_status = 403

    return _apply_sensitive_headers(
        render(
            request,
            "documents/archival/archive_retrieval_request/grant_view.html",
            {
                "req": req if unlocked else None,
                "unlocked": unlocked,
                "error_message": error_message,
                "package": package,
                "expired_or_revoked": False,
            },
            status=resp_status,
        )
    )
