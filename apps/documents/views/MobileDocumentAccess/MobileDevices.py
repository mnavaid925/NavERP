from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.MobileDocumentAccess.MobileDevices import MobileDeviceForm
from apps.documents.models.MobileDocumentAccess.MobileDevices import MobileDevice
from apps.documents.views._common import documents_object, documents_scope, paginate_queryset


@login_required
def mobile_device_list(request):
    qs = documents_scope(MobileDevice.objects.select_related("owner"), request)

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(device_name__icontains=q)
            | Q(number__icontains=q)
            | Q(owner__username__icontains=q)
            | Q(os_version__icontains=q)
        )

    platform = request.GET.get("platform", "").strip()
    if platform:
        qs = qs.filter(platform=platform)

    managed_mode = request.GET.get("managed_mode", "").strip()
    if managed_mode:
        qs = qs.filter(managed_mode=managed_mode)

    status = request.GET.get("status", "").strip()
    if status:
        qs = qs.filter(status=status)

    stats = qs.aggregate(
        total_count=Count("id"),
        active_count=Count("id", filter=Q(status="active")),
        managed_count=Count("id", filter=Q(managed_mode="corporate")),
        wipe_pending_count=Count("id", filter=Q(status="wipe_requested")),
    )
    page_obj = paginate_queryset(qs, request)

    context = {
        "devices": page_obj.object_list,
        "page_obj": page_obj,
        "total_count": stats["total_count"] or 0,
        "active_count": stats["active_count"] or 0,
        "managed_count": stats["managed_count"] or 0,
        "wipe_pending_count": stats["wipe_pending_count"] or 0,
        "platform_choices": MobileDevice.PLATFORM_CHOICES,
        "managed_mode_choices": MobileDevice.MANAGED_MODE_CHOICES,
        "status_choices": MobileDevice.STATUS_CHOICES,
        "q": q,
        "platform": platform,
        "managed_mode": managed_mode,
        "status": status,
    }
    return render(request, "documents/mobile_document_access/mobile_device/list.html", context)


@tenant_admin_required
def mobile_device_create(request):
    if request.method == "POST":
        form = MobileDeviceForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            device = form.save(commit=False)
            device.tenant = request.tenant
            device.save()
            write_audit_log(
                request.user,
                device,
                "create",
                {"detail": f"Enrolled mobile device {device.number} ({device.device_name})"},
                tenant=request.tenant,
            )
            messages.success(request, f"Mobile device {device.number} enrolled.")
            return redirect("documents:mobile_device_detail", pk=device.pk)
    else:
        form = MobileDeviceForm(tenant=request.tenant)

    return render(
        request,
        "documents/mobile_document_access/mobile_device/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def mobile_device_detail(request, pk):
    device = documents_object(request, MobileDevice, pk, select_related=("owner",))
    capture_jobs = device.capture_jobs.select_related("document")[:5]
    approval_actions = device.approval_actions.select_related("approval_request")[:5]
    notifications = device.notifications.select_related("recipient")[:5]
    return render(
        request,
        "documents/mobile_document_access/mobile_device/detail.html",
        {
            "device": device,
            "capture_jobs": capture_jobs,
            "approval_actions": approval_actions,
            "notifications": notifications,
        },
    )


@tenant_admin_required
def mobile_device_edit(request, pk):
    device = documents_object(request, MobileDevice, pk)
    if request.method == "POST":
        form = MobileDeviceForm(request.POST, instance=device, tenant=request.tenant)
        if form.is_valid():
            device = form.save()
            write_audit_log(
                request.user,
                device,
                "update",
                {"detail": f"Updated mobile device {device.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"Mobile device {device.number} updated.")
            return redirect("documents:mobile_device_detail", pk=device.pk)
    else:
        form = MobileDeviceForm(instance=device, tenant=request.tenant)

    return render(
        request,
        "documents/mobile_document_access/mobile_device/form.html",
        {"form": form, "device": device, "is_edit": True},
    )


@tenant_admin_required
@require_POST
def mobile_device_delete(request, pk):
    device = documents_object(request, MobileDevice, pk)
    label = f"{device.number} — {device.device_name}"
    write_audit_log(
        request.user,
        device,
        "delete",
        {"detail": f"Deleted mobile device {label}"},
        tenant=request.tenant,
    )
    device.delete()
    messages.success(request, f"Mobile device {label} deleted.")
    return redirect("documents:mobile_device_list")
