from django.contrib.auth.decorators import login_required
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.shortcuts import render
from django.utils import timezone

from apps.documents.models.ArchivalPreservation.ArchivalPackages import ArchivalPackage
from apps.documents.models.ArchivalPreservation.ArchivePolicies import ArchivePolicy
from apps.documents.models.ArchivalPreservation.ArchiveRetrievalRequests import (
    ArchiveRetrievalRequest,
)
from apps.documents.models.ArchivalPreservation.FormatMigrationJobs import FormatMigrationJob
from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
from apps.documents.views._common import documents_scope, paginate_queryset, parse_int_param


def _format_bytes(total):
    if total is None:
        return "—"
    if total < 1024:
        return f"{total} B"
    if total < 1024 * 1024:
        return f"{total / 1024:.1f} KB"
    if total < 1024 * 1024 * 1024:
        return f"{total / (1024 * 1024):.1f} MB"
    return f"{total / (1024 * 1024 * 1024):.2f} GB"


@login_required
def archival_worm_vault(request):
    hold_subquery = DocumentLegalHold.objects.filter(
        tenant=request.tenant,
        document_id=OuterRef("document_id"),
        is_active=True,
    )
    qs = documents_scope(
        ArchivalPackage.objects.select_related("document", "storage_volume").defer(
            "anchor_proof_json",
            "premis_events_json",
            "premis_agents_json",
            "premis_rights_json",
            "bag_manifest_json",
        ),
        request,
    ).annotate(has_active_hold=Exists(hold_subquery))

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(title__icontains=q)
            | Q(document__number__icontains=q)
            | Q(anchor_merkle_root__icontains=q)
            | Q(anchor_reference__icontains=q)
        )

    vault_lock_state = request.GET.get("vault_lock_state", "").strip()
    if vault_lock_state in dict(ArchivalPackage.VAULT_LOCK_STATE_CHOICES):
        qs = qs.filter(vault_lock_state=vault_lock_state)

    worm_mode = request.GET.get("worm_mode", "").strip()
    if worm_mode in dict(ArchivalPackage.WORM_MODE_CHOICES):
        qs = qs.filter(worm_mode=worm_mode)

    anchor_status = request.GET.get("anchor_status", "").strip()
    if anchor_status in dict(ArchivalPackage.ANCHOR_STATUS_CHOICES):
        qs = qs.filter(anchor_status=anchor_status)

    stats = qs.aggregate(
        total_count=Count("id"),
        compliance_locked_count=Count("id", filter=Q(worm_mode="compliance", vault_lock_state="locked_immutable")),
        lock_in_progress_count=Count("id", filter=Q(vault_lock_state="lock_in_progress")),
        governance_count=Count("id", filter=Q(worm_mode="governance")),
        anchored_count=Count("id", filter=Q(anchor_status="anchored")),
        legal_hold_count=Count("id", filter=Q(has_active_hold=True)),
    )
    total_count = stats["total_count"] or 0
    page_obj = paginate_queryset(
        qs.order_by("-is_worm_locked", "-created_at"),
        request,
        total_count=total_count,
    )

    return render(
        request,
        "documents/archival/worm_vault/list.html",
        {
            "packages": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": total_count,
            "compliance_locked_count": stats["compliance_locked_count"] or 0,
            "lock_in_progress_count": stats["lock_in_progress_count"] or 0,
            "governance_count": stats["governance_count"] or 0,
            "anchored_count": stats["anchored_count"] or 0,
            "legal_hold_count": stats["legal_hold_count"] or 0,
            "vault_lock_state_choices": ArchivalPackage.VAULT_LOCK_STATE_CHOICES,
            "worm_mode_choices": ArchivalPackage.WORM_MODE_CHOICES,
            "anchor_status_choices": ArchivalPackage.ANCHOR_STATUS_CHOICES,
            "q": q,
            "vault_lock_state": vault_lock_state,
            "worm_mode": worm_mode,
            "anchor_status": anchor_status,
        },
    )


@login_required
def archival_search(request):
    qs = documents_scope(
        ArchivalPackage.objects.select_related("document", "storage_volume").defer(
            "anchor_proof_json",
            "premis_events_json",
            "premis_agents_json",
            "premis_rights_json",
            "bag_manifest_json",
        ),
        request,
    )

    q = request.GET.get("q", "").strip()[:120]
    if q:
        q_filter = (
            Q(number__icontains=q)
            | Q(title__icontains=q)
            | Q(document__number__icontains=q)
            | Q(document__title__icontains=q)
            | Q(document__tags__icontains=q)
            | Q(pronom_puid__icontains=q)
            | Q(detected_mime_type__icontains=q)
        )
        if len(q) >= 2:
            version_text_match = DocumentVersion.objects.filter(
                tenant=request.tenant,
                pk=OuterRef("version_id"),
                extracted_text__icontains=q,
            )
            q_filter |= Exists(version_text_match)
        qs = qs.filter(q_filter)

    pronom_puid = request.GET.get("pronom_puid", "").strip()
    if pronom_puid:
        qs = qs.filter(pronom_puid__icontains=pronom_puid)

    oais_status = request.GET.get("oais_status", "").strip()
    if oais_status in dict(ArchivalPackage.OAIS_STATUS_CHOICES):
        qs = qs.filter(oais_status=oais_status)

    format_risk = request.GET.get("format_risk", "").strip()
    if format_risk in dict(ArchivalPackage.FORMAT_RISK_CHOICES):
        qs = qs.filter(format_risk_level=format_risk)

    worm_mode = request.GET.get("worm_mode", "").strip()
    if worm_mode in dict(ArchivalPackage.WORM_MODE_CHOICES):
        qs = qs.filter(worm_mode=worm_mode)

    fixity_status = request.GET.get("fixity_status", "").strip()
    if fixity_status in dict(ArchivalPackage.FIXITY_STATUS_CHOICES):
        qs = qs.filter(fixity_status=fixity_status)

    volume, volume_id = parse_int_param(request.GET.get("volume"))
    if volume_id is not None:
        qs = qs.filter(storage_volume_id=volume_id)

    policy, policy_id = parse_int_param(request.GET.get("policy"))
    if policy_id is not None:
        qs = qs.filter(policy_id=policy_id)

    page_obj = paginate_queryset(qs, request)
    total_results = page_obj.paginator.count
    volumes = StorageVolume.objects.filter(tenant=request.tenant).only("id", "name").order_by("name")
    policies = ArchivePolicy.objects.filter(tenant=request.tenant).only("id", "code").order_by("code")

    return render(
        request,
        "documents/archival/search/list.html",
        {
            "packages": page_obj.object_list,
            "page_obj": page_obj,
            "total_results": total_results,
            "volumes": volumes,
            "policies": policies,
            "oais_status_choices": ArchivalPackage.OAIS_STATUS_CHOICES,
            "format_risk_choices": ArchivalPackage.FORMAT_RISK_CHOICES,
            "worm_mode_choices": ArchivalPackage.WORM_MODE_CHOICES,
            "fixity_status_choices": ArchivalPackage.FIXITY_STATUS_CHOICES,
            "q": q,
            "volume": volume,
            "policy": policy,
            "oais_status": oais_status,
            "format_risk": format_risk,
            "worm_mode": worm_mode,
            "fixity_status": fixity_status,
            "pronom_puid": pronom_puid,
        },
    )


@login_required
def archival_dashboard(request):
    now = timezone.now()
    pkg_qs = documents_scope(ArchivalPackage.objects.all(), request)
    pkg_stats = pkg_qs.aggregate(
        total_packages=Count("id"),
        preserved_count=Count("id", filter=Q(oais_status="preserved_aip")),
        total_size_sum=Sum("archive_size_bytes"),
        sized_package_count=Count("id", filter=Q(archive_size_bytes__isnull=False)),
        unsized_package_count=Count("id", filter=Q(archive_size_bytes__isnull=True)),
        fixity_valid_count=Count("id", filter=Q(fixity_status="valid")),
        fixity_mismatch_count=Count("id", filter=Q(fixity_status="mismatch")),
        fixity_unverified_count=Count("id", filter=Q(fixity_status="unverified")),
        worm_locked_count=Count("id", filter=Q(is_worm_locked=True)),
        compliance_locked_count=Count(
            "id",
            filter=Q(worm_mode="compliance", vault_lock_state="locked_immutable"),
        ),
        anchored_count=Count("id", filter=Q(anchor_status="anchored")),
        high_risk_count=Count("id", filter=Q(format_risk_level="high")),
        obsolete_count=Count("id", filter=Q(format_risk_level="obsolete")),
        **{
            f"risk_{val}": Count("id", filter=Q(format_risk_level=val))
            for val, _ in ArchivalPackage.FORMAT_RISK_CHOICES
        },
        **{
            f"oais_{val}": Count("id", filter=Q(oais_status=val))
            for val, _ in ArchivalPackage.OAIS_STATUS_CHOICES
        },
    )
    sized_count = pkg_stats["sized_package_count"] or 0
    total_size_display = _format_bytes(pkg_stats["total_size_sum"]) if sized_count > 0 else "—"

    mig_qs = documents_scope(FormatMigrationJob.objects.all(), request)
    mig_stats = mig_qs.aggregate(
        open_migrations_count=Count("id", filter=Q(job_status__in=["queued", "running"])),
        failed_migrations_count=Count(
            "id",
            filter=Q(job_status="failed") | Q(validation_status="failed"),
        ),
    )

    ret_qs = documents_scope(ArchiveRetrievalRequest.objects.all(), request)
    ret_stats = ret_qs.aggregate(
        open_retrievals_count=Count(
            "id",
            filter=Q(status__in=["requested", "pending_approval", "approved", "rehydrating"]),
        ),
        active_grants_count=Count(
            "id",
            filter=Q(is_grant_active=True, revoked_at__isnull=True)
            & (Q(grant_expires_at__isnull=True) | Q(grant_expires_at__gt=now)),
        ),
    )

    risk_breakdown = [
        {
            "key": val,
            "label": label,
            "count": pkg_stats[f"risk_{val}"] or 0,
            "badge": ArchivalPackage.FORMAT_RISK_CSS.get(val, "badge-slate"),
        }
        for val, label in ArchivalPackage.FORMAT_RISK_CHOICES
    ]

    oais_breakdown = [
        {
            "key": val,
            "label": label,
            "count": pkg_stats[f"oais_{val}"] or 0,
            "badge": ArchivalPackage.OAIS_STATUS_CSS.get(val, "badge-slate"),
        }
        for val, label in ArchivalPackage.OAIS_STATUS_CHOICES
    ]

    recent_packages = (
        pkg_qs.select_related("document", "storage_volume")
        .defer("anchor_proof_json", "premis_events_json", "premis_agents_json", "premis_rights_json", "bag_manifest_json")
        .order_by("-created_at")[:6]
    )
    recent_retrievals = (
        ret_qs.select_related("archival_package", "requested_by")
        .defer("passcode_hash", "business_justification", "rejection_reason", "notes")
        .order_by("-requested_at")[:6]
    )

    return render(
        request,
        "documents/archival/dashboard/index.html",
        {
            "total_packages": pkg_stats["total_packages"] or 0,
            "preserved_count": pkg_stats["preserved_count"] or 0,
            "total_size_display": total_size_display,
            "sized_package_count": sized_count,
            "unsized_package_count": pkg_stats["unsized_package_count"] or 0,
            "fixity_valid_count": pkg_stats["fixity_valid_count"] or 0,
            "fixity_mismatch_count": pkg_stats["fixity_mismatch_count"] or 0,
            "fixity_unverified_count": pkg_stats["fixity_unverified_count"] or 0,
            "worm_locked_count": pkg_stats["worm_locked_count"] or 0,
            "compliance_locked_count": pkg_stats["compliance_locked_count"] or 0,
            "anchored_count": pkg_stats["anchored_count"] or 0,
            "high_risk_count": pkg_stats["high_risk_count"] or 0,
            "obsolete_count": pkg_stats["obsolete_count"] or 0,
            "open_migrations_count": mig_stats["open_migrations_count"] or 0,
            "failed_migrations_count": mig_stats["failed_migrations_count"] or 0,
            "open_retrievals_count": ret_stats["open_retrievals_count"] or 0,
            "active_grants_count": ret_stats["active_grants_count"] or 0,
            "risk_breakdown": risk_breakdown,
            "oais_breakdown": oais_breakdown,
            "recent_packages": recent_packages,
            "recent_retrievals": recent_retrievals,
        },
    )
