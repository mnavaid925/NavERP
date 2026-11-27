from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.integration import api_credential_required, within_rate_limit
from apps.core.utils import write_audit_log
from apps.documents.forms.IntegrationEcosystem.DocumentApiApps import (
    DocumentApiAppForm,
)
from apps.documents.models.IntegrationEcosystem.DocumentApiApps import DocumentApiApp
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.views._common import (
    documents_object,
    documents_scope,
    paginate_queryset,
    parse_int_param,
)

GRAPHQL_SCHEMA_SDL = """type Document {
  id: ID!
  number: String!
  title: String!
  documentType: String!
  status: String!
  currentVersionLabel: String!
  classification: String!
}

type Query {
  documents(status: String, limit: Int = 20): [Document!]!
  document(id: ID!): Document
}"""


@login_required
def document_api_app_list(request):
    qs = documents_scope(
        DocumentApiApp.objects.select_related(
            "core_credential", "rate_limit_policy", "webhook_trigger", "owner"
        ).defer("description", "cors_origins_json", "sample_payload_json"),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(number__icontains=q)
            | Q(allowed_scopes__icontains=q)
            | Q(description__icontains=q)
        )

    app_type = request.GET.get("app_type", "").strip()
    if app_type:
        qs = qs.filter(app_type=app_type)

    environment = request.GET.get("environment", "").strip()
    if environment:
        qs = qs.filter(environment=environment)

    status = request.GET.get("status", "").strip()
    if status:
        qs = qs.filter(status=status)

    stats = qs.aggregate(
        total_count=Count("id"),
        live_count=Count("id", filter=Q(status="live")),
        sandbox_count=Count("id", filter=Q(environment="sandbox")),
        total_requests_30d=Sum("request_count_30d"),
    )

    page_obj = paginate_queryset(qs, request, per_page=15)

    context = {
        "apps": page_obj.object_list,
        "page_obj": page_obj,
        "total_count": stats["total_count"] or 0,
        "live_count": stats["live_count"] or 0,
        "sandbox_count": stats["sandbox_count"] or 0,
        "total_requests_30d": stats["total_requests_30d"] or 0,
        "app_type_choices": DocumentApiApp.APP_TYPE_CHOICES,
        "environment_choices": DocumentApiApp.ENVIRONMENT_CHOICES,
        "status_choices": DocumentApiApp.STATUS_CHOICES,
        "q": q,
        "app_type": app_type,
        "environment": environment,
        "status": status,
    }
    return render(
        request,
        "documents/integration_ecosystem/document_api_app/list.html",
        context,
    )


@tenant_admin_required
def document_api_app_create(request):
    if request.method == "POST":
        form = DocumentApiAppForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            api_app = form.save(commit=False)
            api_app.tenant = request.tenant
            api_app.owner = request.user
            api_app.save()
            write_audit_log(
                request.user,
                api_app,
                "create",
                {"detail": f"Registered DMS API app {api_app.number} ({api_app.name})"},
                tenant=request.tenant,
            )
            messages.success(request, f"API App {api_app.number} registered.")
            return redirect("documents:document_api_app_detail", pk=api_app.pk)
    else:
        form = DocumentApiAppForm(tenant=request.tenant)

    return render(
        request,
        "documents/integration_ecosystem/document_api_app/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def document_api_app_detail(request, pk):
    api_app = documents_object(
        request,
        DocumentApiApp,
        pk,
        select_related=(
            "core_credential",
            "rate_limit_policy",
            "webhook_trigger",
            "owner",
        ),
    )
    base_url = request.build_absolute_uri("/")[:-1]
    sdk_snippets = api_app.build_sdk_snippets(base_url=base_url)
    return render(
        request,
        "documents/integration_ecosystem/document_api_app/detail.html",
        {
            "api_app": api_app,
            "sdk_snippets": sdk_snippets,
        },
    )


@tenant_admin_required
def document_api_app_edit(request, pk):
    api_app = documents_object(request, DocumentApiApp, pk)
    if request.method == "POST":
        form = DocumentApiAppForm(request.POST, instance=api_app, tenant=request.tenant)
        if form.is_valid():
            api_app = form.save()
            write_audit_log(
                request.user,
                api_app,
                "update",
                {"detail": f"Updated DMS API app {api_app.number}"},
                tenant=request.tenant,
            )
            messages.success(request, f"API App {api_app.number} updated.")
            return redirect("documents:document_api_app_detail", pk=api_app.pk)
    else:
        form = DocumentApiAppForm(instance=api_app, tenant=request.tenant)

    return render(
        request,
        "documents/integration_ecosystem/document_api_app/form.html",
        {"form": form, "api_app": api_app, "is_edit": True},
    )


@tenant_admin_required
@require_POST
def document_api_app_delete(request, pk):
    api_app = documents_object(request, DocumentApiApp, pk)
    label = f"{api_app.number} — {api_app.name}"
    write_audit_log(
        request.user,
        api_app,
        "delete",
        {"detail": f"Deleted DMS API app {label}"},
        tenant=request.tenant,
    )
    api_app.delete()
    messages.success(request, f"API App {label} deleted.")
    return redirect("documents:document_api_app_list")


@login_required
def document_api_explorer(request):
    api_apps = documents_scope(DocumentApiApp.objects.all(), request).order_by("name")
    _, app_id = parse_int_param(request.GET.get("app"))
    selected_app = (
        api_apps.filter(pk=app_id).first() if app_id is not None else api_apps.first()
    )
    sample_documents = list(
        documents_scope(Document.objects.all(), request)
        .values("id", "number", "title", "document_type", "status", "current_version_label", "classification")[:10]
    )
    query_result = {"data": {"documents": sample_documents}, "sandbox": True}

    return render(
        request,
        "documents/integration_ecosystem/api_explorer.html",
        {
            "api_apps": api_apps,
            "selected_app": selected_app,
            "sample_documents": sample_documents,
            "graphql_schema_sdl": GRAPHQL_SCHEMA_SDL,
            "query_result": query_result,
        },
    )


_RATE_WINDOW_SECONDS = {"minute": 60, "hour": 3600, "day": 86400}


def _check_api_rate_limit(credential):
    cache_key = f"dms_api_rl:{credential.pk}"
    count = cache.get(cache_key, 0) + 1
    allowed, policy, reason = within_rate_limit(credential, count)
    if not allowed:
        return JsonResponse({"error": f"Rate limit exceeded: {reason}"}, status=429)
    ttl = _RATE_WINDOW_SECONDS.get(policy.window, 60) if policy else 60
    cache.set(cache_key, count, timeout=ttl)
    return None


@require_GET
@api_credential_required(scope="documents.read")
def api_v1_documents_list(request):
    limited = _check_api_rate_limit(request.api_credential)
    if limited is not None:
        return limited
    tenant_id = request.api_credential.tenant_id
    qs = Document.objects.filter(tenant_id=tenant_id).order_by("-updated_at")
    status = request.GET.get("status", "").strip()
    if status:
        qs = qs.filter(status=status)
    doc_type = request.GET.get("document_type", "").strip()
    if doc_type:
        qs = qs.filter(document_type=doc_type)

    rows = list(
        qs.values(
            "id",
            "number",
            "title",
            "document_type",
            "classification",
            "status",
            "current_version_label",
            "updated_at",
        )[:50]
    )
    return JsonResponse({"count": len(rows), "results": rows})


@require_GET
@api_credential_required(scope="documents.read")
def api_v1_document_detail(request, pk):
    limited = _check_api_rate_limit(request.api_credential)
    if limited is not None:
        return limited
    tenant_id = request.api_credential.tenant_id
    doc = Document.objects.filter(tenant_id=tenant_id, pk=pk).first()
    if doc is None:
        return JsonResponse({"error": "Document not found"}, status=404)
    return JsonResponse(
        {
            "id": doc.pk,
            "number": doc.number,
            "title": doc.title,
            "description": doc.description,
            "document_type": doc.document_type,
            "classification": doc.classification,
            "status": doc.status,
            "current_version_label": doc.current_version_label,
            "is_locked": doc.is_locked,
            "tags": doc.tags,
        }
    )
