from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.MobileDocumentAccess.MobileCaptureJobs import MobileCaptureJobForm
from apps.documents.models.MobileDocumentAccess.MobileCaptureJobs import MobileCaptureJob
from apps.documents.views._common import documents_object, documents_scope, paginate_queryset


@login_required
def mobile_capture_job_list(request):
    qs = documents_scope(
        MobileCaptureJob.objects.select_related("device", "document", "captured_by"),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(number__icontains=q)
            | Q(ocr_text__icontains=q)
            | Q(device__device_name__icontains=q)
        )

    source = request.GET.get("source", "").strip()
    if source:
        qs = qs.filter(source=source)

    ocr_status = request.GET.get("ocr_status", "").strip()
    if ocr_status:
        qs = qs.filter(ocr_status=ocr_status)

    status = request.GET.get("status", "").strip()
    if status:
        qs = qs.filter(status=status)

    stats = qs.aggregate(
        total_count=Count("id"),
        ocr_completed_count=Count("id", filter=Q(ocr_status="completed")),
        review_count=Count("id", filter=Q(status="review")),
        pages_total=Sum("pages_captured"),
    )
    page_obj = paginate_queryset(qs, request)

    context = {
        "jobs": page_obj.object_list,
        "page_obj": page_obj,
        "total_count": stats["total_count"] or 0,
        "ocr_completed_count": stats["ocr_completed_count"] or 0,
        "review_count": stats["review_count"] or 0,
        "pages_total": stats["pages_total"] or 0,
        "source_choices": MobileCaptureJob.SOURCE_CHOICES,
        "ocr_status_choices": MobileCaptureJob.OCR_STATUS_CHOICES,
        "status_choices": MobileCaptureJob.STATUS_CHOICES,
        "q": q,
        "source": source,
        "ocr_status": ocr_status,
        "status": status,
    }
    return render(
        request,
        "documents/mobile_document_access/mobile_capture_job/list.html",
        context,
    )


@tenant_admin_required
def mobile_capture_job_create(request):
    if request.method == "POST":
        form = MobileCaptureJobForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            job = form.save(commit=False)
            job.tenant = request.tenant
            job.captured_by = request.user
            job.save()
            write_audit_log(
                request.user,
                job,
                "create",
                {"detail": f"Created mobile capture job {job.number} ({job.title})"},
                tenant=request.tenant,
            )
            messages.success(request, f"Capture job {job.number} created.")
            return redirect("documents:mobile_capture_job_detail", pk=job.pk)
    else:
        form = MobileCaptureJobForm(tenant=request.tenant)

    return render(
        request,
        "documents/mobile_document_access/mobile_capture_job/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def mobile_capture_job_detail(request, pk):
    job = documents_object(
        request,
        MobileCaptureJob,
        pk,
        select_related=("device", "document", "captured_by"),
    )
    return render(
        request,
        "documents/mobile_document_access/mobile_capture_job/detail.html",
        {"job": job},
    )


@tenant_admin_required
def mobile_capture_job_edit(request, pk):
    job = documents_object(request, MobileCaptureJob, pk)
    if request.method == "POST":
        form = MobileCaptureJobForm(request.POST, instance=job, tenant=request.tenant)
        if form.is_valid():
            job = form.save()
            write_audit_log(
                request.user,
                job,
                "update",
                {"detail": f"Updated mobile capture job {job.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"Capture job {job.number} updated.")
            return redirect("documents:mobile_capture_job_detail", pk=job.pk)
    else:
        form = MobileCaptureJobForm(instance=job, tenant=request.tenant)

    return render(
        request,
        "documents/mobile_document_access/mobile_capture_job/form.html",
        {"form": form, "job": job, "is_edit": True},
    )


@tenant_admin_required
@require_POST
def mobile_capture_job_delete(request, pk):
    job = documents_object(request, MobileCaptureJob, pk)
    label = f"{job.number} — {job.title}"
    write_audit_log(
        request.user,
        job,
        "delete",
        {"detail": f"Deleted mobile capture job {label}"},
        tenant=request.tenant,
    )
    job.delete()
    messages.success(request, f"Capture job {label} deleted.")
    return redirect("documents:mobile_capture_job_list")
