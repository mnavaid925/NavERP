from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.MobileDocumentAccess.MobileNotifications import MobileNotificationForm
from apps.documents.models.MobileDocumentAccess.MobileNotifications import MobileNotification
from apps.documents.views._common import documents_object, documents_scope, paginate_queryset


@login_required
def mobile_notification_list(request):
    qs = documents_scope(
        MobileNotification.objects.select_related("device", "recipient", "document"),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(number__icontains=q)
            | Q(message__icontains=q)
            | Q(recipient__username__icontains=q)
        )

    category = request.GET.get("category", "").strip()
    if category:
        qs = qs.filter(category=category)

    priority = request.GET.get("priority", "").strip()
    if priority:
        qs = qs.filter(priority=priority)

    status = request.GET.get("status", "").strip()
    if status:
        qs = qs.filter(status=status)

    stats = qs.aggregate(
        total_count=Count("id"),
        unread_count=Count("id", filter=Q(status__in=["sent", "delivered"])),
        critical_count=Count("id", filter=Q(priority="critical")),
        queued_count=Count("id", filter=Q(status="queued")),
    )
    page_obj = paginate_queryset(qs, request)

    context = {
        "notifications": page_obj.object_list,
        "page_obj": page_obj,
        "total_count": stats["total_count"] or 0,
        "unread_count": stats["unread_count"] or 0,
        "critical_count": stats["critical_count"] or 0,
        "queued_count": stats["queued_count"] or 0,
        "category_choices": MobileNotification.CATEGORY_CHOICES,
        "priority_choices": MobileNotification.PRIORITY_CHOICES,
        "status_choices": MobileNotification.STATUS_CHOICES,
        "q": q,
        "category": category,
        "priority": priority,
        "status": status,
    }
    return render(
        request,
        "documents/mobile_document_access/mobile_notification/list.html",
        context,
    )


@tenant_admin_required
def mobile_notification_create(request):
    if request.method == "POST":
        form = MobileNotificationForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            notification = form.save(commit=False)
            notification.tenant = request.tenant
            notification.save()
            write_audit_log(
                request.user,
                notification,
                "create",
                {"detail": f"Queued mobile notification {notification.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"Notification {notification.number} queued.")
            return redirect("documents:mobile_notification_detail", pk=notification.pk)
    else:
        form = MobileNotificationForm(tenant=request.tenant)

    return render(
        request,
        "documents/mobile_document_access/mobile_notification/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def mobile_notification_detail(request, pk):
    notification = documents_object(
        request,
        MobileNotification,
        pk,
        select_related=("device", "recipient", "document"),
    )
    return render(
        request,
        "documents/mobile_document_access/mobile_notification/detail.html",
        {"notification": notification},
    )


@tenant_admin_required
def mobile_notification_edit(request, pk):
    notification = documents_object(request, MobileNotification, pk)
    if request.method == "POST":
        form = MobileNotificationForm(request.POST, instance=notification, tenant=request.tenant)
        if form.is_valid():
            notification = form.save()
            write_audit_log(
                request.user,
                notification,
                "update",
                {"detail": f"Updated mobile notification {notification.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"Notification {notification.number} updated.")
            return redirect("documents:mobile_notification_detail", pk=notification.pk)
    else:
        form = MobileNotificationForm(instance=notification, tenant=request.tenant)

    return render(
        request,
        "documents/mobile_document_access/mobile_notification/form.html",
        {"form": form, "notification": notification, "is_edit": True},
    )


@tenant_admin_required
@require_POST
def mobile_notification_delete(request, pk):
    notification = documents_object(request, MobileNotification, pk)
    label = f"{notification.number} — {notification.title}"
    write_audit_log(
        request.user,
        notification,
        "delete",
        {"detail": f"Deleted mobile notification {label}"},
        tenant=request.tenant,
    )
    notification.delete()
    messages.success(request, f"Notification {label} deleted.")
    return redirect("documents:mobile_notification_list")
