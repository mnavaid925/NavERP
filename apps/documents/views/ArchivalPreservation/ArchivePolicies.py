from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.ArchivalPreservation.ArchivePolicies import ArchivePolicyForm
from apps.documents.models.ArchivalPreservation.ArchivePolicies import ArchivePolicy
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.views._common import (
    documents_object,
    documents_scope,
    paginate_queryset,
    parse_int_param,
)


@login_required
def archive_policy_list(request):
    qs = documents_scope(
        ArchivePolicy.objects.select_related("target_volume").defer("description", "notes"),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(code__icontains=q)
            | Q(number__icontains=q)
            | Q(description__icontains=q)
        )

    trigger_type = request.GET.get("trigger_type", "").strip()
    if trigger_type in dict(ArchivePolicy.TRIGGER_TYPE_CHOICES):
        qs = qs.filter(trigger_type=trigger_type)

    worm_mode = request.GET.get("worm_mode", "").strip()
    if worm_mode in dict(ArchivePolicy.WORM_MODE_CHOICES):
        qs = qs.filter(default_worm_mode=worm_mode)

    is_active = request.GET.get("is_active", "").strip()
    if is_active == "active":
        qs = qs.filter(is_active=True)
    elif is_active == "inactive":
        qs = qs.filter(is_active=False)

    volume, volume_id = parse_int_param(request.GET.get("volume"))
    if volume_id is not None:
        qs = qs.filter(target_volume_id=volume_id)

    stats = qs.aggregate(
        total_count=Count("id"),
        active_count=Count("id", filter=Q(is_active=True)),
        age_trigger_count=Count("id", filter=Q(trigger_type__startswith="age_")),
        worm_compliance_count=Count("id", filter=Q(default_worm_mode="compliance")),
    )
    page_obj = paginate_queryset(qs, request, total_count=stats["total_count"] or 0)
    volumes = StorageVolume.objects.filter(tenant=request.tenant).only("id", "name").order_by("name")

    return render(
        request,
        "documents/archival/archive_policy/list.html",
        {
            "policies": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": stats["total_count"] or 0,
            "active_count": stats["active_count"] or 0,
            "age_trigger_count": stats["age_trigger_count"] or 0,
            "worm_compliance_count": stats["worm_compliance_count"] or 0,
            "trigger_type_choices": ArchivePolicy.TRIGGER_TYPE_CHOICES,
            "worm_mode_choices": ArchivePolicy.WORM_MODE_CHOICES,
            "volumes": volumes,
            "q": q,
            "trigger_type": trigger_type,
            "worm_mode": worm_mode,
            "is_active": is_active,
            "volume": volume,
        },
    )


@tenant_admin_required
def archive_policy_create(request):
    if request.method == "POST":
        form = ArchivePolicyForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                policy = form.save(commit=False)
                policy.tenant = request.tenant
                policy.owner = request.user
                policy.save()
                write_audit_log(
                    request.user,
                    policy,
                    "create",
                    {"detail": f"Created archive policy {policy.number} ({policy.code})"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Archive policy {policy.number} created.")
            return redirect("documents:archive_policy_detail", pk=policy.pk)
    else:
        form = ArchivePolicyForm(tenant=request.tenant)

    return render(
        request,
        "documents/archival/archive_policy/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def archive_policy_detail(request, pk):
    policy = documents_object(
        request,
        ArchivePolicy,
        pk,
        select_related=(
            "owner",
            "target_folder",
            "retention_schedule",
            "target_volume",
            "workflow_definition",
            "department",
        ),
    )
    packages = (
        policy.archival_packages.filter(tenant=request.tenant)
        .select_related("document", "storage_volume")
        .defer("anchor_proof_json", "premis_events_json", "premis_agents_json", "premis_rights_json", "bag_manifest_json")
        .order_by("-created_at")[:10]
    )
    migration_jobs = (
        policy.migration_jobs.filter(tenant=request.tenant)
        .select_related("document", "source_version")
        .defer("validation_report_json")
        .order_by("-created_at")[:10]
    )
    eligible_preview_count = policy.get_eligible_documents(include_preview_data=False).count()
    return render(
        request,
        "documents/archival/archive_policy/detail.html",
        {
            "policy": policy,
            "packages": packages,
            "migration_jobs": migration_jobs,
            "eligible_preview_count": eligible_preview_count,
        },
    )


@tenant_admin_required
def archive_policy_edit(request, pk):
    policy = documents_object(request, ArchivePolicy, pk)
    if request.method == "POST":
        form = ArchivePolicyForm(request.POST, instance=policy, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                policy = form.save()
                write_audit_log(
                    request.user,
                    policy,
                    "update",
                    {"detail": f"Updated archive policy {policy.number} ({policy.code})"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Archive policy {policy.number} updated.")
            return redirect("documents:archive_policy_detail", pk=policy.pk)
    else:
        form = ArchivePolicyForm(instance=policy, tenant=request.tenant)

    return render(
        request,
        "documents/archival/archive_policy/form.html",
        {"form": form, "policy": policy, "is_edit": True},
    )


@tenant_admin_required
@require_POST
def archive_policy_delete(request, pk):
    policy = documents_object(request, ArchivePolicy, pk)
    label = f"{policy.number} — {policy.name}"
    with transaction.atomic():
        write_audit_log(
            request.user,
            policy,
            "delete",
            {"detail": f"Deleted archive policy {label}"},
            tenant=request.tenant,
        )
        policy.delete()
    messages.success(request, f"Archive policy {label} deleted.")
    return redirect("documents:archive_policy_list")


@login_required
def archive_policy_preview(request, pk):
    """Dry-run eligibility preview listing non-archived documents matching this policy."""
    policy = documents_object(
        request,
        ArchivePolicy,
        pk,
        select_related=("target_volume", "target_folder", "department"),
    )
    qs = policy.get_eligible_documents(include_preview_data=True)
    agg = qs.aggregate(
        total_eligible=Count("id"),
        on_hold_count=Count("id", filter=Q(has_active_hold=True)),
    )
    total_eligible = agg["total_eligible"] or 0
    on_hold_count = agg["on_hold_count"] or 0
    page_obj = paginate_queryset(qs, request, per_page=20, total_count=total_eligible)
    return render(
        request,
        "documents/archival/archive_policy/preview.html",
        {
            "policy": policy,
            "eligible_docs": page_obj.object_list,
            "total_eligible": total_eligible,
            "on_hold_count": on_hold_count,
            "page_obj": page_obj,
        },
    )
