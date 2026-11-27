from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.IntegrationEcosystem.ExternalRecordLinks import (
    ExternalRecordLinkForm,
)
from apps.documents.models.IntegrationEcosystem.ExternalRecordLinks import (
    ExternalRecordLink,
)
from apps.documents.views._common import (
    documents_object,
    documents_scope,
    paginate_queryset,
)


@login_required
def external_record_link_list(request):
    qs = documents_scope(
        ExternalRecordLink.objects.select_related(
            "connector", "document", "document_version", "party", "linked_by"
        ).defer("metadata_snapshot_json"),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(external_record_id__icontains=q)
            | Q(external_record_label__icontains=q)
            | Q(document__title__icontains=q)
            | Q(document__number__icontains=q)
        )

    external_system = request.GET.get("external_system", "").strip()
    if external_system:
        qs = qs.filter(external_system=external_system)

    external_object_type = request.GET.get("external_object_type", "").strip()
    if external_object_type:
        qs = qs.filter(external_object_type=external_object_type)

    sync_status = request.GET.get("sync_status", "").strip()
    if sync_status:
        qs = qs.filter(sync_status=sync_status)

    stats = qs.aggregate(
        total_count=Count("id"),
        synced_count=Count("id", filter=Q(sync_status="synced")),
        conflict_count=Count("id", filter=Q(sync_status="conflict")),
        erp_count=Count(
            "id",
            filter=Q(external_system__in=["sap", "netsuite", "dynamics", "naverp_accounting", "naverp_scm"]),
        ),
        crm_count=Count(
            "id",
            filter=Q(external_system__in=["salesforce", "hubspot", "naverp_crm"]),
        ),
    )

    page_obj = paginate_queryset(qs, request, per_page=15)

    context = {
        "links": page_obj.object_list,
        "page_obj": page_obj,
        "total_count": stats["total_count"] or 0,
        "synced_count": stats["synced_count"] or 0,
        "conflict_count": stats["conflict_count"] or 0,
        "erp_count": stats["erp_count"] or 0,
        "crm_count": stats["crm_count"] or 0,
        "system_choices": ExternalRecordLink.EXTERNAL_SYSTEM_CHOICES,
        "object_type_choices": ExternalRecordLink.OBJECT_TYPE_CHOICES,
        "status_choices": ExternalRecordLink.SYNC_STATUS_CHOICES,
        "q": q,
        "external_system": external_system,
        "external_object_type": external_object_type,
        "sync_status": sync_status,
    }
    return render(
        request,
        "documents/integration_ecosystem/external_record_link/list.html",
        context,
    )


@login_required
def external_record_link_create(request):
    if request.method == "POST":
        form = ExternalRecordLinkForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            link = form.save(commit=False)
            link.tenant = request.tenant
            link.linked_by = request.user
            link.save()
            write_audit_log(
                request.user,
                link,
                "create",
                {"detail": f"Linked {link.document.number} to {link.external_system}:{link.external_record_id}"},
                tenant=request.tenant,
            )
            messages.success(request, f"External record link {link.number} created.")
            return redirect("documents:external_record_link_detail", pk=link.pk)
    else:
        form = ExternalRecordLinkForm(tenant=request.tenant)

    return render(
        request,
        "documents/integration_ecosystem/external_record_link/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def external_record_link_detail(request, pk):
    link = documents_object(
        request,
        ExternalRecordLink,
        pk,
        select_related=(
            "connector",
            "document",
            "document_version",
            "party",
            "linked_by",
        ),
    )
    return render(
        request,
        "documents/integration_ecosystem/external_record_link/detail.html",
        {"link": link},
    )


@login_required
def external_record_link_edit(request, pk):
    link = documents_object(request, ExternalRecordLink, pk)
    if request.method == "POST":
        form = ExternalRecordLinkForm(request.POST, instance=link, tenant=request.tenant)
        if form.is_valid():
            link = form.save()
            write_audit_log(
                request.user,
                link,
                "update",
                {"detail": f"Updated external record link {link.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"External record link {link.number} updated.")
            return redirect("documents:external_record_link_detail", pk=link.pk)
    else:
        form = ExternalRecordLinkForm(instance=link, tenant=request.tenant)

    return render(
        request,
        "documents/integration_ecosystem/external_record_link/form.html",
        {"form": form, "link": link, "is_edit": True},
    )


@tenant_admin_required
@require_POST
def external_record_link_delete(request, pk):
    link = documents_object(request, ExternalRecordLink, pk)
    label = f"{link.number} ({link.external_system}:{link.external_record_id})"
    write_audit_log(
        request.user,
        link,
        "delete",
        {"detail": f"Deleted external record link {label}"},
        tenant=request.tenant,
    )
    link.delete()
    messages.success(request, f"External record link {label} deleted.")
    return redirect("documents:external_record_link_list")


@login_required
@require_POST
def external_record_link_sync_now(request, pk):
    link = documents_object(request, ExternalRecordLink, pk)
    link.mark_synced()
    link.save(update_fields=["sync_status", "last_synced_at", "updated_at"])
    write_audit_log(
        request.user,
        link,
        "update",
        {"detail": f"Synchronized external record link {link.number} (local simulation)"},
        tenant=request.tenant,
    )
    messages.success(request, f"Link {link.number} marked synchronized.")
    return redirect("documents:external_record_link_detail", pk=link.pk)
