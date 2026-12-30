from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.utils import write_audit_log
from apps.documents.forms.ArchivalPreservation.FormatMigrationJobs import FormatMigrationJobForm
from apps.documents.models.ArchivalPreservation.ArchivalPackages import ArchivalPackage
from apps.documents.models.ArchivalPreservation.FormatMigrationJobs import FormatMigrationJob
from apps.documents.models.AuditReporting.DocumentAuditTrails import DocumentAuditTrail
from apps.documents.views._common import documents_object, documents_scope, paginate_queryset


def _record_migration_audit(request, job, action_type, details=None, is_success=True, failure_reason=""):
    doc = job.document
    user = request.user if request.user.is_authenticated else None
    DocumentAuditTrail.objects.create(
        tenant=request.tenant,
        document=doc,
        version=job.target_version or job.source_version,
        document_number_snapshot=doc.number,
        document_title_snapshot=doc.title,
        actor=user,
        actor_email_snapshot=(user.email if user else "") or "",
        action_type=action_type,
        is_success=is_success,
        failure_reason=failure_reason[:100],
        ip_address=request.META.get("REMOTE_ADDR") or None,
        user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:500],
        details_json=details or {},
    )


@login_required
def format_migration_job_list(request):
    qs = documents_scope(
        FormatMigrationJob.objects.select_related(
            "document",
            "source_version",
            "target_version",
            "archival_package",
            "requested_by",
        ),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(document__number__icontains=q)
            | Q(document__title__icontains=q)
            | Q(source_pronom_puid__icontains=q)
            | Q(target_pronom_puid__icontains=q)
        )

    job_status = request.GET.get("job_status", "").strip()
    if job_status in dict(FormatMigrationJob.JOB_STATUS_CHOICES):
        qs = qs.filter(job_status=job_status)

    migration_type = request.GET.get("migration_type", "").strip()
    if migration_type in dict(FormatMigrationJob.MIGRATION_TYPE_CHOICES):
        qs = qs.filter(migration_type=migration_type)

    validation_status = request.GET.get("validation_status", "").strip()
    if validation_status in dict(FormatMigrationJob.VALIDATION_STATUS_CHOICES):
        qs = qs.filter(validation_status=validation_status)

    target_format = request.GET.get("target_format", "").strip()
    if target_format in dict(FormatMigrationJob.TARGET_FORMAT_CHOICES):
        qs = qs.filter(target_format=target_format)

    stats = qs.aggregate(
        total_count=Count("id"),
        queued_count=Count("id", filter=Q(job_status="queued")),
        completed_count=Count("id", filter=Q(job_status="completed")),
        validation_failed_count=Count("id", filter=Q(validation_status="failed")),
        warning_count=Count(
            "id",
            filter=Q(job_status="completed_with_warnings") | Q(validation_status="passed_with_warnings"),
        ),
    )
    page_obj = paginate_queryset(qs, request)

    return render(
        request,
        "documents/archival/format_migration_job/list.html",
        {
            "jobs": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": stats["total_count"] or 0,
            "queued_count": stats["queued_count"] or 0,
            "completed_count": stats["completed_count"] or 0,
            "validation_failed_count": stats["validation_failed_count"] or 0,
            "warning_count": stats["warning_count"] or 0,
            "job_status_choices": FormatMigrationJob.JOB_STATUS_CHOICES,
            "migration_type_choices": FormatMigrationJob.MIGRATION_TYPE_CHOICES,
            "validation_status_choices": FormatMigrationJob.VALIDATION_STATUS_CHOICES,
            "target_format_choices": FormatMigrationJob.TARGET_FORMAT_CHOICES,
            "q": q,
            "job_status": job_status,
            "migration_type": migration_type,
            "validation_status": validation_status,
            "target_format": target_format,
        },
    )


@login_required
def format_migration_job_create(request):
    if request.method == "POST":
        form = FormatMigrationJobForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                job = form.save(commit=False)
                job.tenant = request.tenant
                job.requested_by = request.user
                job.save()
                write_audit_log(
                    request.user,
                    job,
                    "create",
                    {"detail": f"Created format migration job {job.number} ({job.target_format})"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Format migration job {job.number} created.")
            return redirect("documents:format_migration_job_detail", pk=job.pk)
    else:
        form = FormatMigrationJobForm(tenant=request.tenant)

    return render(
        request,
        "documents/archival/format_migration_job/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def format_migration_job_detail(request, pk):
    job = documents_object(
        request,
        FormatMigrationJob,
        pk,
        select_related=(
            "document",
            "source_version",
            "target_version",
            "archival_package",
            "policy",
            "requested_by",
        ),
    )
    can_complete = job.job_status in ("queued", "running")
    can_cancel = job.job_status in ("queued", "running")
    return render(
        request,
        "documents/archival/format_migration_job/detail.html",
        {
            "job": job,
            "can_complete": can_complete,
            "can_cancel": can_cancel,
            "validation_status_choices": FormatMigrationJob.VALIDATION_STATUS_CHOICES,
        },
    )


@login_required
def format_migration_job_edit(request, pk):
    job = documents_object(request, FormatMigrationJob, pk)
    if request.method == "POST":
        form = FormatMigrationJobForm(request.POST, instance=job, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                job = form.save()
                write_audit_log(
                    request.user,
                    job,
                    "update",
                    {"detail": f"Updated format migration job {job.number}"},
                    tenant=request.tenant,
                )
            messages.success(request, f"Format migration job {job.number} updated.")
            return redirect("documents:format_migration_job_detail", pk=job.pk)
    else:
        form = FormatMigrationJobForm(instance=job, tenant=request.tenant)

    return render(
        request,
        "documents/archival/format_migration_job/form.html",
        {"form": form, "job": job, "is_edit": True},
    )


@login_required
@require_POST
def format_migration_job_delete(request, pk):
    job = documents_object(request, FormatMigrationJob, pk)
    label = job.number
    with transaction.atomic():
        write_audit_log(
            request.user,
            job,
            "delete",
            {"detail": f"Deleted format migration job {label}"},
            tenant=request.tenant,
        )
        job.delete()
    messages.success(request, f"Format migration job {label} deleted.")
    return redirect("documents:format_migration_job_list")


@login_required
@require_POST
def format_migration_job_complete(request, pk):
    val_status = request.POST.get("validation_status", "").strip()
    valid_statuses = dict(FormatMigrationJob.VALIDATION_STATUS_CHOICES)

    with transaction.atomic():
        job = get_object_or_404(
            FormatMigrationJob.objects.select_for_update()
            .select_related("document", "source_version", "target_version", "archival_package")
            .filter(tenant=request.tenant),
            pk=pk,
        )
        if job.job_status not in ("queued", "running"):
            messages.error(request, f"Job {job.number} cannot be completed from status '{job.get_job_status_display()}'.")
            return redirect("documents:format_migration_job_detail", pk=job.pk)

        if val_status in valid_statuses:
            job.validation_status = val_status

        now = timezone.now()
        if not job.started_at:
            job.started_at = now
        job.completed_at = now

        if job.validation_status == "failed":
            job.job_status = "failed"
        elif job.validation_status == "passed_with_warnings":
            job.job_status = "completed_with_warnings"
        else:
            job.job_status = "completed"

        if job.archival_package_id:
            pkg = ArchivalPackage.objects.select_for_update().filter(
                pk=job.archival_package_id,
                tenant=request.tenant,
            ).first()
            if pkg is not None:
                actor_name = request.user.get_full_name() or request.user.username
                pkg.append_premis_event(
                    "format_migration",
                    job.validation_status,
                    f"Recorded migration {job.number} to {job.get_target_format_display()} via {job.get_conversion_engine_display()}.",
                    actor_name=actor_name,
                )
                pkg.save(update_fields=["premis_events_json", "updated_at"])
                job.premis_event_recorded = True

        job.save()
        write_audit_log(
            request.user,
            job,
            "update",
            {"detail": f"Recorded completion of format migration {job.number} ({job.job_status})."},
            tenant=request.tenant,
        )
        _record_migration_audit(
            request,
            job,
            "format_migrated",
            {
                "job_number": job.number,
                "target_format": job.target_format,
                "validation_status": job.validation_status,
            },
            is_success=(job.job_status != "failed"),
            failure_reason="validation_failed" if job.job_status == "failed" else "",
        )

    messages.success(request, f"Format migration job {job.number} recorded as {job.get_job_status_display()}.")
    return redirect("documents:format_migration_job_detail", pk=job.pk)


@login_required
@require_POST
def format_migration_job_cancel(request, pk):
    with transaction.atomic():
        job = get_object_or_404(
            FormatMigrationJob.objects.select_for_update().filter(tenant=request.tenant),
            pk=pk,
        )
        if job.job_status not in ("queued", "running"):
            messages.error(request, f"Job {job.number} cannot be cancelled from status '{job.get_job_status_display()}'.")
            return redirect("documents:format_migration_job_detail", pk=job.pk)
        job.job_status = "cancelled"
        job.save(update_fields=["job_status", "updated_at"])
        write_audit_log(
            request.user,
            job,
            "update",
            {"detail": f"Cancelled format migration job {job.number}."},
            tenant=request.tenant,
        )
    messages.success(request, f"Format migration job {job.number} cancelled.")
    return redirect("documents:format_migration_job_detail", pk=job.pk)
