import csv
import hashlib
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import (
    Avg,
    Case,
    Count,
    DurationField,
    Exists,
    ExpressionWrapper,
    F,
    IntegerField,
    Max,
    OuterRef,
    Q,
    Sum,
    Value,
    When,
)
from django.http import HttpResponseForbidden, StreamingHttpResponse
from django.urls import reverse
from django.utils.text import slugify

from apps.documents.forms.ContractLifecycle.ClmContracts import (
    ClmContractAssembleForm,
    ClmContractEnvelopeForm,
    ClmContractForm,
    ClmContractStageForm,
)
from apps.documents.models.ApprovalWorkflow.DocumentSignatures import DocumentSignature
from apps.documents.models.ArchivalPreservation.ArchivePolicies import ArchivePolicy
from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause
from apps.documents.models.ContractLifecycle.ClmContracts import ClmContract
from apps.documents.models.ContractLifecycle.ClmNegotiationRounds import ClmNegotiationRound
from apps.documents.models.ContractLifecycle.ClmObligations import ClmObligation
from apps.documents.models.DocumentAuthoring.DocumentDrafts import DocumentDraft
from apps.documents.models.DocumentAuthoring.DocumentTemplates import DocumentTemplate
from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold
from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
from apps.documents.services.audit import log_document_event
from apps.documents.services.contract_lifecycle import (
    ADMIN_ONLY_STAGES,
    ALLOWED_ENVELOPE_TRANSITIONS,
    ALLOWED_STAGE_TRANSITIONS,
    EXECUTABLE_STAGES,
    IMMUTABLE_CONTRACT_STAGES,
    MAX_CSV_ROWS,
    PRE_EXECUTION_STAGES,
    TERMINAL_CONTRACT_STAGES,
    assemble_contract_text,
    contract_deletion_block_reason,
    csv_safe,
    transition_contract_stage,
)
from apps.documents.views._common import (
    documents_object,
    login_required,
    messages,
    paginate_queryset,
    redirect,
    render,
    require_POST,
    tenant_admin_required,
    timezone,
    write_audit_log,
)


def _is_clm_admin(user) -> bool:
    return bool(user and user.is_authenticated and (user.is_superuser or getattr(user, "is_tenant_admin", False)))


def _duration_to_days(duration) -> float | None:
    if duration is None:
        return None
    return round(duration.total_seconds() / 86400.0, 1)


@login_required
def clm_contract_list(request):
    tenant = request.tenant
    base_qs = ClmContract.objects.filter(tenant=tenant)
    today = timezone.localdate()

    q = (request.GET.get("q") or "").strip()
    contract_type = (request.GET.get("contract_type") or "").strip()
    direction = (request.GET.get("direction") or "").strip()
    lifecycle_stage = (request.GET.get("lifecycle_stage") or "").strip()
    execution_method = (request.GET.get("execution_method") or "").strip()
    risk_tier = (request.GET.get("risk_tier") or "").strip()
    expiring_window = (request.GET.get("expiring_window") or "").strip()
    source_module = (request.GET.get("source_module") or "").strip()

    valid_types = {val for val, _ in ClmContract.CONTRACT_TYPE_CHOICES}
    valid_directions = {val for val, _ in ClmContract.DIRECTION_CHOICES}
    valid_stages = {val for val, _ in ClmContract.LIFECYCLE_STAGE_CHOICES}
    valid_methods = {val for val, _ in ClmContract.EXECUTION_METHOD_CHOICES}
    valid_tiers = {val for val, _ in ClmContract.RISK_TIER_CHOICES}
    valid_sources = {val for val, _ in ClmContract.SOURCE_MODULE_CHOICES}

    qs = base_qs.select_related(
        "counterparty",
        "currency",
        "parent_contract",
        "active_version",
    ).defer(
        "selected_clauses_json",
        "assembly_notes",
        "termination_reason",
        "active_version__extracted_text",
    )

    if q:
        version_match = DocumentVersion.objects.filter(
            tenant=tenant,
            document_id=OuterRef("document_id"),
            is_official=True,
            extracted_text__icontains=q,
        )
        qs = qs.annotate(_has_ver_match=Exists(version_match)).filter(
            Q(title__icontains=q)
            | Q(number__icontains=q)
            | Q(counterparty__name__icontains=q)
            | Q(governing_law__icontains=q)
            | Q(jurisdiction__icontains=q)
            | Q(source_ref_number__icontains=q)
            | (Q(document_id__isnull=False) & Q(_has_ver_match=True))
            | (Q(active_version_id__isnull=False) & Q(active_version__extracted_text__icontains=q))
        )
    if contract_type in valid_types:
        qs = qs.filter(contract_type=contract_type)
    else:
        contract_type = ""
    if direction in valid_directions:
        qs = qs.filter(direction=direction)
    else:
        direction = ""
    if lifecycle_stage in valid_stages:
        qs = qs.filter(lifecycle_stage=lifecycle_stage)
    else:
        lifecycle_stage = ""
    if execution_method in valid_methods:
        qs = qs.filter(execution_method=execution_method)
    else:
        execution_method = ""
    if risk_tier in valid_tiers:
        qs = qs.filter(risk_tier=risk_tier)
    else:
        risk_tier = ""
    if source_module in valid_sources:
        qs = qs.filter(source_module=source_module)
    else:
        source_module = ""

    if expiring_window in ("30", "60", "90"):
        qs = qs.filter(
            lifecycle_stage__in=ClmContract.ACTIVE_STAGES,
            expiration_date__gte=today,
            expiration_date__lte=today + timedelta(days=int(expiring_window)),
        )
    elif expiring_window == "notice":
        qs = qs.filter(
            lifecycle_stage__in=ClmContract.ACTIVE_STAGES,
            notice_deadline__isnull=False,
            notice_deadline__lte=today,
            expiration_date__gte=today,
        )
    else:
        expiring_window = ""

    stats = base_qs.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(lifecycle_stage__in=ClmContract.ACTIVE_STAGES)),
        pending_signature=Count("id", filter=Q(lifecycle_stage="pending_signature")),
        expiring_60=Count(
            "id",
            filter=Q(
                lifecycle_stage__in=ClmContract.ACTIVE_STAGES,
                expiration_date__gte=today,
                expiration_date__lte=today + timedelta(days=60),
            ),
        ),
        high_risk=Count("id", filter=Q(risk_tier__in=("high", "critical"))),
    )

    has_filters = any((q, contract_type, direction, lifecycle_stage, execution_method, risk_tier, expiring_window, source_module))
    total_count = qs.count() if has_filters else stats["total"]
    page_obj = paginate_queryset(qs, request, per_page=15, total_count=total_count)

    return render(
        request,
        "documents/contract_lifecycle/clm_contract/list.html",
        {
            "contracts": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": total_count,
            "contract_type_choices": ClmContract.CONTRACT_TYPE_CHOICES,
            "direction_choices": ClmContract.DIRECTION_CHOICES,
            "lifecycle_stage_choices": ClmContract.LIFECYCLE_STAGE_CHOICES,
            "execution_method_choices": ClmContract.EXECUTION_METHOD_CHOICES,
            "risk_tier_choices": ClmContract.RISK_TIER_CHOICES,
            "source_module_choices": ClmContract.SOURCE_MODULE_CHOICES,
            "stats": stats,
            "q": q,
            "contract_type": contract_type,
            "direction": direction,
            "lifecycle_stage": lifecycle_stage,
            "execution_method": execution_method,
            "risk_tier": risk_tier,
            "expiring_window": expiring_window,
            "source_module": source_module,
            "is_clm_admin": _is_clm_admin(request.user),
        },
    )


@login_required
def clm_contract_create(request):
    if request.tenant is None:
        return HttpResponseForbidden("Select a tenant workspace before creating contracts.")
    if request.method == "POST":
        form = ClmContractForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                obj = form.save(commit=False)
                obj.tenant = request.tenant
                obj.owner = request.user
                obj.save()
                write_audit_log(
                    request.user,
                    obj,
                    "create",
                    changes={"number": obj.number, "contract_type": obj.contract_type},
                    tenant=request.tenant,
                )
                log_document_event(
                    request.tenant,
                    "contract_created",
                    document=obj.document,
                    version=obj.active_version,
                    actor=request.user,
                    request=request,
                    details={"contract_number": obj.number, "contract_type": obj.contract_type},
                )
            messages.success(request, f"Contract {obj.number} created.")
            return redirect("documents:clm_contract_detail", pk=obj.pk)
    else:
        form = ClmContractForm(tenant=request.tenant)

    return render(
        request,
        "documents/contract_lifecycle/clm_contract/form.html",
        {
            "form": form,
            "obj": None,
            "is_edit": False,
            "title": "New CLM Contract",
            "cancel_url": reverse("documents:clm_contract_list"),
        },
    )


@login_required
def clm_contract_detail(request, pk):
    obj = documents_object(
        request,
        ClmContract,
        pk,
        select_related=(
            "parent_contract",
            "document",
            "active_version",
            "template",
            "draft",
            "intake_submission",
            "approval_workflow",
            "esign_connector",
            "certificate_document",
            "counterparty",
            "org_unit",
            "owner",
            "legal_counsel",
            "currency",
            "payment_term",
        ),
    )
    child_contracts = (
        ClmContract.objects.filter(tenant=request.tenant, parent_contract=obj)
        .select_related("counterparty", "currency")
        .order_by("number")
    )
    negotiation_rounds = (
        ClmNegotiationRound.objects.filter(tenant=request.tenant, contract=obj)
        .select_related("clause", "submitted_by", "share", "approval_workflow")
        .order_by("-round_number", "-id")
    )
    obligations = (
        ClmObligation.objects.filter(tenant=request.tenant, contract=obj)
        .select_related("owner", "currency", "task", "evidence_document")
        .order_by("due_date", "-risk_level", "-id")
    )
    if obj.document_id:
        retention_records = (
            RecordDeclaration.objects.filter(tenant=request.tenant, document=obj.document)
            .select_related("retention_schedule")
            .order_by("-declaration_date")[:10]
        )
        holds_qs = DocumentLegalHold.objects.filter(
            tenant=request.tenant, document=obj.document, is_active=True
        )
        active_holds_count = holds_qs.count()
        active_holds = holds_qs.order_by("-placed_at")[:10]
        internal_signatures = (
            DocumentSignature.objects.filter(tenant=request.tenant, document=obj.document)
            .select_related("signer")
            .order_by("-signed_at")[:10]
        )
    else:
        retention_records = []
        active_holds_count = 0
        active_holds = []
        internal_signatures = []

    archive_policies = (
        ArchivePolicy.objects.filter(tenant=request.tenant, is_active=True, trigger_type="event_contract_closed")
        .order_by("priority", "name")[:5]
    )

    is_admin = _is_clm_admin(request.user)
    allowed_stages = ALLOWED_STAGE_TRANSITIONS.get(obj.lifecycle_stage, ())
    if not is_admin:
        allowed_stages = tuple(s for s in allowed_stages if s not in ADMIN_ONLY_STAGES)
    allowed_envelope_statuses = ALLOWED_ENVELOPE_TRANSITIONS.get(obj.external_envelope_status, ())
    can_edit = obj.lifecycle_stage not in TERMINAL_CONTRACT_STAGES
    can_assemble = obj.lifecycle_stage in PRE_EXECUTION_STAGES
    can_update_envelope = obj.lifecycle_stage not in TERMINAL_CONTRACT_STAGES
    can_delete = is_admin and obj.lifecycle_stage not in IMMUTABLE_CONTRACT_STAGES

    stage_form = ClmContractStageForm()
    envelope_form = ClmContractEnvelopeForm(
        instance=obj, tenant=request.tenant, can_edit_esign_connector=is_admin
    )

    return render(
        request,
        "documents/contract_lifecycle/clm_contract/detail.html",
        {
            "obj": obj,
            "child_contracts": child_contracts,
            "negotiation_rounds": negotiation_rounds,
            "obligations": obligations,
            "retention_records": retention_records,
            "active_holds": active_holds,
            "active_holds_count": active_holds_count,
            "archive_policies": archive_policies,
            "internal_signatures": internal_signatures,
            "stage_form": stage_form,
            "envelope_form": envelope_form,
            "allowed_stages": allowed_stages,
            "allowed_envelope_statuses": allowed_envelope_statuses,
            "stage_choices": ClmContract.LIFECYCLE_STAGE_CHOICES,
            "envelope_status_choices": ClmContract.ENVELOPE_STATUS_CHOICES,
            "can_edit": can_edit,
            "can_assemble": can_assemble,
            "can_update_envelope": can_update_envelope,
            "can_delete": can_delete,
            "is_clm_admin": is_admin,
        },
    )


@login_required
def clm_contract_edit(request, pk):
    obj = documents_object(request, ClmContract, pk)
    if obj.lifecycle_stage in TERMINAL_CONTRACT_STAGES:
        messages.error(
            request,
            f"Contract {obj.number} is {obj.get_lifecycle_stage_display()} and cannot be edited.",
        )
        return redirect("documents:clm_contract_detail", pk=obj.pk)
    is_admin = _is_clm_admin(request.user)
    if request.method == "POST":
        if not is_admin and "esign_connector" in request.POST:
            raw_connector = (request.POST.get("esign_connector") or "").strip()
            orig_connector = str(obj.esign_connector_id or "")
            if raw_connector != orig_connector:
                return HttpResponseForbidden("Only tenant admins may change or override the eSignature connector.")
        form = ClmContractForm(
            request.POST,
            instance=obj,
            tenant=request.tenant,
            can_edit_esign_connector=is_admin,
        )
        if form.is_valid():
            with transaction.atomic():
                locked = (
                    ClmContract.objects.select_for_update()
                    .filter(tenant=request.tenant, pk=obj.pk)
                    .first()
                )
                if locked is None:
                    messages.error(request, "Contract not found.")
                    return redirect("documents:clm_contract_list")
                if locked.lifecycle_stage in TERMINAL_CONTRACT_STAGES:
                    messages.error(
                        request,
                        f"Contract {locked.number} is {locked.get_lifecycle_stage_display()} and cannot be edited.",
                    )
                    return redirect("documents:clm_contract_detail", pk=locked.pk)
                if not is_admin and "esign_connector" in request.POST:
                    raw_connector = (request.POST.get("esign_connector") or "").strip()
                    if raw_connector != str(locked.esign_connector_id or ""):
                        return HttpResponseForbidden(
                            "Only tenant admins may change or override the eSignature connector."
                        )
                allowed_fields = list(form.fields.keys())
                changed_fields = []
                for field_name in allowed_fields:
                    new_val = form.cleaned_data[field_name]
                    if getattr(locked, field_name) != new_val:
                        changed_fields.append(field_name)
                    setattr(locked, field_name, new_val)
                locked.save(update_fields=[*allowed_fields, "notice_deadline", "risk_tier", "updated_at"])
                write_audit_log(
                    request.user,
                    locked,
                    "update",
                    changes={"changed_fields": changed_fields},
                    tenant=request.tenant,
                )
            messages.success(request, f"Contract {locked.number} updated.")
            return redirect("documents:clm_contract_detail", pk=locked.pk)
    else:
        form = ClmContractForm(
            instance=obj, tenant=request.tenant, can_edit_esign_connector=is_admin
        )

    return render(
        request,
        "documents/contract_lifecycle/clm_contract/form.html",
        {
            "form": form,
            "obj": obj,
            "is_edit": True,
            "is_clm_admin": is_admin,
            "title": f"Edit {obj.number}",
            "cancel_url": reverse("documents:clm_contract_detail", kwargs={"pk": obj.pk}),
        },
    )


@tenant_admin_required
@require_POST
def clm_contract_delete(request, pk):
    with transaction.atomic():
        obj = documents_object(
            request,
            ClmContract,
            pk,
            queryset=ClmContract.objects.select_for_update(),
        )
        block_reason = contract_deletion_block_reason(request.tenant, obj)
        if block_reason:
            messages.error(request, block_reason)
            return redirect("documents:clm_contract_detail", pk=obj.pk)
        number = obj.number
        write_audit_log(request.user, obj, "delete", changes={"number": number}, tenant=request.tenant)
        obj.delete()
    messages.success(request, f"Contract {number} deleted.")
    return redirect("documents:clm_contract_list")


class _ReassembleNeeded(Exception):
    def __init__(self, new_text: str):
        self.new_text = new_text


class _AssembleAborted(Exception):
    def __init__(self, level: str, message: str, redirect_url: str, redirect_kwargs: dict | None = None):
        self.level = level
        self.message = message
        self.redirect_url = redirect_url
        self.redirect_kwargs = redirect_kwargs or {}


def _contract_default_tokens(contract) -> dict:
    """Return reserved contract metadata tokens (authoritative over custom tokens_json)."""
    return {
        "contract_number": contract.number,
        "contract_title": contract.title,
        "counterparty_name": contract.counterparty.name if contract.counterparty_id else "",
        "governing_law": contract.governing_law,
        "jurisdiction": contract.jurisdiction,
        "effective_date": contract.effective_date.isoformat() if contract.effective_date else "",
        "expiration_date": contract.expiration_date.isoformat() if contract.expiration_date else "",
    }


def _document_version_block_reason(tenant, doc) -> str | None:
    if doc.is_locked:
        return f"Document {doc.number} is locked. Unlock it before assembling a new version."
    if DocumentLegalHold.objects.filter(tenant=tenant, document_id=doc.pk, is_active=True).exists():
        return f"Document {doc.number} is under an active legal hold and cannot receive a new assembled version."
    if RecordDeclaration.objects.filter(tenant=tenant, document_id=doc.pk, is_locked=True).exists():
        return f"Document {doc.number} is a locked record declaration and cannot receive a new assembled version."
    return None


def _save_version_payload(file_name: str, payload_bytes: bytes) -> tuple[str, object]:
    dv_field = DocumentVersion._meta.get_field("file")
    storage = dv_field.storage
    upload_path = timezone.now().strftime(f"documents/versions/%Y/%m/{file_name}")
    saved_name = storage.save(upload_path, ContentFile(payload_bytes))
    return saved_name, storage


@login_required
def clm_contract_assemble(request, pk):
    obj = documents_object(
        request,
        ClmContract,
        pk,
        select_related=("template", "document", "draft", "counterparty", "org_unit"),
    )
    if obj.lifecycle_stage not in PRE_EXECUTION_STAGES:
        messages.error(
            request,
            f"Contract {obj.number} is in stage '{obj.get_lifecycle_stage_display()}' and can only be assembled before execution.",
        )
        return redirect("documents:clm_contract_detail", pk=obj.pk)

    assembled_preview = None

    if request.method == "POST":
        form = ClmContractAssembleForm(request.POST, tenant=request.tenant)
        mode = (request.POST.get("mode") or "assemble").strip().lower()
        if form.is_valid():
            raw_template = form.cleaned_data.get("template")
            template = (
                DocumentTemplate.objects.filter(tenant=request.tenant, pk=raw_template.pk)
                .only("id", "number", "name", "version", "content", "tenant_id")
                .first()
                if raw_template is not None
                else None
            )
            raw_clause_ids = [c.pk for c in (form.cleaned_data.get("clauses") or [])]
            if raw_clause_ids:
                clause_map = {
                    c.pk: c
                    for c in ClmClause.objects.filter(
                        tenant=request.tenant, status="approved", pk__in=raw_clause_ids
                    ).only(
                        "id",
                        "number",
                        "code",
                        "title",
                        "version",
                        "preferred_text",
                        "fallback_tier_1_text",
                        "fallback_tier_2_text",
                        "walk_away_position",
                        "tenant_id",
                    )
                }
                selected_clauses = [clause_map[cid] for cid in raw_clause_ids if cid in clause_map]
            else:
                selected_clauses = []
            tier = form.cleaned_data.get("clause_tier") or "preferred"
            tokens = form.cleaned_data.get("tokens_json") or {}
            output_target = form.cleaned_data.get("output_target") or "draft"
            assembly_notes = (form.cleaned_data.get("assembly_notes") or "").strip()

            clause_selections = [{"clause": c, "tier": tier} for c in selected_clauses]
            # Reserved metadata tokens always win over custom tokens_json (M5).
            pre_tokens = dict(tokens)
            pre_tokens.update(_contract_default_tokens(obj))
            pre_result = assemble_contract_text(template, clause_selections, pre_tokens, escape_html=False)

            if mode == "preview":
                assembled_preview = pre_result
            else:
                expected_text = pre_result["assembled_text"]
                result = pre_result
                for attempt in range(2):
                    saved_file_name = None
                    storage = None
                    committed = False
                    payload_bytes = b""
                    digest = ""
                    if output_target == "version":
                        payload_bytes = expected_text.encode("utf-8")
                        digest = hashlib.sha256(payload_bytes).hexdigest()
                        tmp_name = f"{obj.number.lower()}-assembled.txt"
                        saved_file_name, storage = _save_version_payload(tmp_name, payload_bytes)
                    try:
                        with transaction.atomic():
                            locked = (
                                ClmContract.objects.select_for_update()
                                .select_related("counterparty", "org_unit")
                                .filter(tenant=request.tenant, pk=obj.pk)
                                .first()
                            )
                            if locked is None:
                                raise _AssembleAborted("error", "Contract not found.", "documents:clm_contract_list")
                            if locked.lifecycle_stage not in PRE_EXECUTION_STAGES:
                                raise _AssembleAborted(
                                    "error",
                                    f"Contract {locked.number} is in stage '{locked.get_lifecycle_stage_display()}' and cannot be assembled.",
                                    "documents:clm_contract_detail",
                                    {"pk": locked.pk},
                                )

                            merged_tokens = dict(tokens)
                            merged_tokens.update(_contract_default_tokens(locked))
                            result = assemble_contract_text(
                                template, clause_selections, merged_tokens, escape_html=False
                            )
                            assembled_text = result["assembled_text"]
                            if output_target == "version" and assembled_text != expected_text:
                                if attempt == 0:
                                    raise _ReassembleNeeded(assembled_text)
                                raise _AssembleAborted(
                                    "error",
                                    "Contract changed concurrently during assembly; please retry.",
                                    "documents:clm_contract_detail",
                                    {"pk": locked.pk},
                                )

                            locked.selected_clauses_json = result["selected_clauses_json"]
                            locked.template = template
                            locked.assembly_notes = assembly_notes
                            update_fields = ["selected_clauses_json", "template", "assembly_notes", "updated_at"]

                            if output_target == "draft":
                                draft = DocumentDraft.objects.create(
                                    tenant=request.tenant,
                                    title=f"{locked.number} — {locked.title} Draft"[:255],
                                    document_type="contract",
                                    template=template,
                                    content=assembled_text,
                                    content_format="plain",
                                    word_count=len(assembled_text.split()),
                                    author=request.user,
                                    department=locked.org_unit,
                                    related_party=locked.counterparty,
                                )
                                locked.draft = draft
                                update_fields.append("draft")
                            elif output_target == "version":
                                doc = locked.document
                                if doc is None:
                                    base_slug = slugify(locked.title)[:80] or locked.number.lower()
                                    doc = Document.objects.create(
                                        tenant=request.tenant,
                                        title=locked.title[:255],
                                        slug=f"{base_slug}-{locked.number.lower()}"[:120],
                                        document_type="contract",
                                        status="draft",
                                        current_version_no=0,
                                        owner=request.user,
                                        department=locked.org_unit,
                                    )
                                    locked.document = doc
                                    update_fields.append("document")

                                doc = Document.objects.select_for_update().get(pk=doc.pk, tenant=request.tenant)
                                block_reason = _document_version_block_reason(request.tenant, doc)
                                if block_reason:
                                    raise _AssembleAborted(
                                        "error",
                                        block_reason,
                                        "documents:clm_contract_detail",
                                        {"pk": locked.pk},
                                    )

                                existing_labels = set(
                                    DocumentVersion.objects.filter(
                                        tenant=request.tenant, document=doc
                                    ).values_list("version_label", flat=True)
                                )
                                max_minor = (
                                    DocumentVersion.objects.filter(
                                        tenant=request.tenant, document=doc
                                    ).aggregate(m=Max("minor_number"))["m"]
                                    or 0
                                )
                                next_minor = max_minor + 1
                                dv = None
                                label = ""
                                for _retry in range(3):
                                    while f"1.{next_minor}" in existing_labels:
                                        next_minor += 1
                                    label = f"1.{next_minor}"
                                    file_name = f"{locked.number.lower()}-v1-{next_minor}.txt"
                                    try:
                                        with transaction.atomic():
                                            dv = DocumentVersion(
                                                tenant=request.tenant,
                                                document=doc,
                                                version_label=label,
                                                major_number=1,
                                                minor_number=next_minor,
                                                patch_number=0,
                                                version_type="minor",
                                                file=saved_file_name,
                                                file_name=file_name,
                                                file_size=len(payload_bytes),
                                                file_hash=digest,
                                                mime_type="text/plain",
                                                change_summary=(
                                                    f"Assembled via CLM 13.16 "
                                                    f"({len(selected_clauses)} clause(s), tier={tier})"
                                                ),
                                                extracted_text=assembled_text,
                                                is_official=False,
                                                status="draft",
                                                author=request.user,
                                            )
                                            dv.save()
                                        break
                                    except IntegrityError:
                                        existing_labels.add(label)
                                        next_minor += 1
                                if dv is None:
                                    raise _AssembleAborted(
                                        "error",
                                        "Could not allocate a unique document version label; please retry.",
                                        "documents:clm_contract_detail",
                                        {"pk": locked.pk},
                                    )

                                locked.active_version = dv
                                update_fields.append("active_version")
                                doc.current_version_label = label
                                doc.current_version_no = (doc.current_version_no or 0) + 1
                                doc.save(update_fields=["current_version_label", "current_version_no", "updated_at"])

                            locked.save(update_fields=update_fields)

                            if selected_clauses:
                                clause_ids = [c.pk for c in selected_clauses]
                                ClmClause.objects.filter(tenant=request.tenant, pk__in=clause_ids).update(
                                    usage_count=F("usage_count") + 1
                                )

                            write_audit_log(
                                request.user,
                                locked,
                                "assemble",
                                changes={
                                    "output_target": output_target,
                                    "clause_count": len(selected_clauses),
                                    "tier": tier,
                                },
                                tenant=request.tenant,
                            )
                            log_document_event(
                                request.tenant,
                                "contract_assembled",
                                document=locked.document,
                                version=locked.active_version,
                                actor=request.user,
                                request=request,
                                details={
                                    "contract_number": locked.number,
                                    "output_target": output_target,
                                    "clause_count": len(selected_clauses),
                                    "missing_clauses": result["missing_clauses"],
                                },
                            )
                        committed = True
                        break
                    except _ReassembleNeeded as exc:
                        expected_text = exc.new_text
                        continue
                    except _AssembleAborted as abort:
                        getattr(messages, abort.level)(request, abort.message)
                        return redirect(abort.redirect_url, **abort.redirect_kwargs)
                    finally:
                        if saved_file_name and not committed and storage is not None:
                            try:
                                storage.delete(saved_file_name)
                            except Exception:
                                pass

                if result["missing_clauses"]:
                    messages.warning(
                        request,
                        f"Contract assembled with blank text for tier '{tier}' on: {', '.join(result['missing_clauses'])}.",
                    )
                else:
                    messages.success(request, f"Contract {obj.number} assembled ({output_target}).")
                return redirect("documents:clm_contract_detail", pk=obj.pk)
    else:
        initial = {"template": obj.template_id, "assembly_notes": obj.assembly_notes}
        form = ClmContractAssembleForm(initial=initial, tenant=request.tenant)

    approved_clauses = list(form.fields["clauses"].queryset)
    form.fields["clauses"].choices = [(c.pk, f"{c.number} — {c.code} ({c.title})") for c in approved_clauses]

    return render(
        request,
        "documents/contract_lifecycle/clm_contract/assemble.html",
        {
            "obj": obj,
            "form": form,
            "assembled_preview": assembled_preview,
            "approved_clauses": approved_clauses,
            "existing_selection": obj.selected_clauses_json or [],
            "cancel_url": reverse("documents:clm_contract_detail", kwargs={"pk": obj.pk}),
        },
    )


@login_required
@require_POST
def clm_contract_transition(request, pk):
    form = ClmContractStageForm(request.POST)

    with transaction.atomic():
        obj = documents_object(
            request,
            ClmContract,
            pk,
            queryset=ClmContract.objects.select_for_update(),
        )
        if not form.is_valid():
            messages.error(request, "Invalid lifecycle stage request.")
            return redirect("documents:clm_contract_detail", pk=obj.pk)

        target_stage = form.cleaned_data["target_stage"]
        reason = form.cleaned_data.get("termination_reason") or ""

        if target_stage in ADMIN_ONLY_STAGES and not _is_clm_admin(request.user):
            return HttpResponseForbidden("Only tenant admins may terminate or archive contracts.")

        old_stage = obj.lifecycle_stage
        try:
            transition_contract_stage(obj, target_stage, actor=request.user, reason=reason, save=True)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("documents:clm_contract_detail", pk=obj.pk)

        audit_verb = "execute" if target_stage == "executed" else "stage"
        doc_event = "contract_executed" if target_stage == "executed" else "contract_stage_changed"
        write_audit_log(
            request.user,
            obj,
            audit_verb,
            changes={"from_stage": old_stage, "to_stage": target_stage},
            tenant=request.tenant,
        )
        log_document_event(
            request.tenant,
            doc_event,
            document=obj.document,
            version=obj.active_version,
            actor=request.user,
            request=request,
            details={"contract_number": obj.number, "from_stage": old_stage, "to_stage": target_stage},
        )
    messages.success(request, f"Contract {obj.number} moved to {obj.get_lifecycle_stage_display()}.")
    return redirect("documents:clm_contract_detail", pk=obj.pk)


@login_required
@require_POST
def clm_contract_update_envelope(request, pk):
    is_admin = _is_clm_admin(request.user)
    with transaction.atomic():
        obj = documents_object(
            request,
            ClmContract,
            pk,
            queryset=ClmContract.objects.select_for_update(),
        )
        original_connector_id = obj.esign_connector_id
        original_status = obj.external_envelope_status
        if obj.lifecycle_stage in TERMINAL_CONTRACT_STAGES:
            messages.error(
                request,
                f"Cannot update envelope metadata while contract is {obj.get_lifecycle_stage_display()}.",
            )
            return redirect("documents:clm_contract_detail", pk=obj.pk)
        if not is_admin and "esign_connector" in request.POST:
            raw_connector = (request.POST.get("esign_connector") or "").strip()
            if raw_connector != str(original_connector_id or ""):
                return HttpResponseForbidden(
                    "Only tenant admins may change or override the eSignature connector."
                )

        form = ClmContractEnvelopeForm(
            request.POST,
            instance=obj,
            tenant=request.tenant,
            can_edit_esign_connector=is_admin,
        )
        if not form.is_valid():
            err_bits = [f"{k}: {', '.join(v)}" for k, v in form.errors.items()]
            messages.error(request, "Could not update envelope metadata. " + " | ".join(err_bits))
            return redirect("documents:clm_contract_detail", pk=obj.pk)

        target_env_status = form.cleaned_data.get("external_envelope_status")
        if target_env_status == "completed" and obj.lifecycle_stage not in EXECUTABLE_STAGES:
            messages.error(
                request,
                f"Contract must be in an executable stage before marking envelope completed "
                f"(current stage: {obj.get_lifecycle_stage_display()}).",
            )
            return redirect("documents:clm_contract_detail", pk=obj.pk)

        allowed_fields = list(form.fields.keys())
        for field_name in allowed_fields:
            setattr(obj, field_name, form.cleaned_data[field_name])

        now = timezone.now()
        update_fields = [*allowed_fields, "updated_at"]
        if (
            obj.external_envelope_status in ("sent", "delivered", "signed", "completed")
            and obj.sent_for_signature_at is None
        ):
            obj.sent_for_signature_at = now
            update_fields.append("sent_for_signature_at")
        if obj.external_envelope_status == "completed" and obj.executed_at is None:
            obj.executed_at = now
            update_fields.append("executed_at")
        obj.save(update_fields=update_fields)

        if obj.external_envelope_status == "sent" and original_status != "sent":
            audit_verb = "send_sign"
            doc_event = "contract_sent_for_sign"
        elif obj.external_envelope_status == "completed" and original_status != "completed":
            audit_verb = "execute"
            doc_event = "contract_executed"
        else:
            audit_verb = "envelope"
            doc_event = "contract_stage_changed"

        write_audit_log(
            request.user,
            obj,
            audit_verb,
            changes={
                "from_envelope_status": original_status,
                "to_envelope_status": obj.external_envelope_status,
                "execution_method": obj.execution_method,
            },
            tenant=request.tenant,
        )
        log_document_event(
            request.tenant,
            doc_event,
            document=obj.document,
            version=obj.active_version,
            actor=request.user,
            request=request,
            details={
                "contract_number": obj.number,
                "envelope_status": obj.external_envelope_status,
                "execution_method": obj.execution_method,
                "external_envelope_id": obj.external_envelope_id,
            },
        )
    messages.success(request, f"Envelope metadata updated for {obj.number}.")
    return redirect("documents:clm_contract_detail", pk=obj.pk)


@login_required
def clm_execution_queue(request):
    tenant = request.tenant
    base_qs = ClmContract.objects.filter(tenant=tenant)

    q = (request.GET.get("q") or "").strip()
    execution_method = (request.GET.get("execution_method") or "").strip()
    external_envelope_status = (request.GET.get("external_envelope_status") or "").strip()
    lifecycle_stage = (request.GET.get("lifecycle_stage") or "").strip()

    valid_methods = {val for val, _ in ClmContract.EXECUTION_METHOD_CHOICES}
    valid_env = {val for val, _ in ClmContract.ENVELOPE_STATUS_CHOICES}
    valid_stages = {val for val, _ in ClmContract.LIFECYCLE_STAGE_CHOICES}

    qs = base_qs.select_related(
        "counterparty",
        "esign_connector",
    ).defer("selected_clauses_json", "assembly_notes", "termination_reason").order_by(
        "-sent_for_signature_at", "-updated_at", "-id"
    )

    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(number__icontains=q)
            | Q(external_envelope_id__icontains=q)
            | Q(counterparty__name__icontains=q)
        )
    if execution_method in valid_methods:
        qs = qs.filter(execution_method=execution_method)
    else:
        execution_method = ""
    if external_envelope_status in valid_env:
        qs = qs.filter(external_envelope_status=external_envelope_status)
    else:
        external_envelope_status = ""
    if lifecycle_stage in valid_stages:
        qs = qs.filter(lifecycle_stage=lifecycle_stage)
    else:
        lifecycle_stage = ""

    stats = base_qs.aggregate(
        total=Count("id"),
        pending_signature=Count("id", filter=Q(lifecycle_stage="pending_signature")),
        sent_or_delivered=Count("id", filter=Q(external_envelope_status__in=("sent", "delivered"))),
        completed=Count("id", filter=Q(external_envelope_status="completed")),
        declined_or_voided=Count("id", filter=Q(external_envelope_status__in=("declined", "voided"))),
    )

    has_filters = any((q, execution_method, external_envelope_status, lifecycle_stage))
    total_count = qs.count() if has_filters else stats["total"]
    page_obj = paginate_queryset(qs, request, per_page=15, total_count=total_count)

    return render(
        request,
        "documents/contract_lifecycle/execution_queue/list.html",
        {
            "contracts": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": total_count,
            "execution_method_choices": ClmContract.EXECUTION_METHOD_CHOICES,
            "envelope_status_choices": ClmContract.ENVELOPE_STATUS_CHOICES,
            "lifecycle_stage_choices": ClmContract.LIFECYCLE_STAGE_CHOICES,
            "stats": stats,
            "q": q,
            "execution_method": execution_method,
            "external_envelope_status": external_envelope_status,
            "lifecycle_stage": lifecycle_stage,
            "is_clm_admin": _is_clm_admin(request.user),
        },
    )


@login_required
def clm_dashboard(request):
    tenant = request.tenant
    today = timezone.localdate()
    contracts_qs = ClmContract.objects.filter(tenant=tenant)
    rounds_qs = ClmNegotiationRound.objects.filter(tenant=tenant)
    obligations_qs = ClmObligation.objects.filter(tenant=tenant)

    stage_agg_kwargs = {
        f"stage_{val}": Count("id", filter=Q(lifecycle_stage=val))
        for val, _ in ClmContract.LIFECYCLE_STAGE_CHOICES
    }
    summary = contracts_qs.aggregate(
        total_contracts=Count("id"),
        active_contracts=Count("id", filter=Q(lifecycle_stage__in=ClmContract.ACTIVE_STAGES)),
        expiring_30_count=Count(
            "id",
            filter=Q(
                lifecycle_stage__in=ClmContract.ACTIVE_STAGES,
                expiration_date__gte=today,
                expiration_date__lte=today + timedelta(days=30),
            ),
        ),
        expiring_60_count=Count(
            "id",
            filter=Q(
                lifecycle_stage__in=ClmContract.ACTIVE_STAGES,
                expiration_date__gte=today,
                expiration_date__lte=today + timedelta(days=60),
            ),
        ),
        expiring_90_count=Count(
            "id",
            filter=Q(
                lifecycle_stage__in=ClmContract.ACTIVE_STAGES,
                expiration_date__gte=today,
                expiration_date__lte=today + timedelta(days=90),
            ),
        ),
        notice_window_count=Count(
            "id",
            filter=Q(
                lifecycle_stage__in=ClmContract.ACTIVE_STAGES,
                notice_deadline__isnull=False,
                notice_deadline__lte=today,
                expiration_date__gte=today,
            ),
        ),
        high_risk_count=Count("id", filter=Q(risk_tier__in=("high", "critical"))),
        **stage_agg_kwargs,
    )

    expiring_90_rows = contracts_qs.filter(
        lifecycle_stage__in=ClmContract.ACTIVE_STAGES,
        expiration_date__gte=today,
        expiration_date__lte=today + timedelta(days=90),
    ).values_list("expiration_date", "currency__code", "total_contract_value", "annual_contract_value")
    buckets: dict[int, dict[str, dict]] = {30: {}, 60: {}, 90: {}}
    for exp_date, curr_code, tcv, acv in expiring_90_rows:
        days_left = (exp_date - today).days
        curr = curr_code or "UNSPECIFIED"
        for win_days in (30, 60, 90):
            if days_left <= win_days:
                entry = buckets[win_days].setdefault(
                    curr, {"currency": curr, "count": 0, "tcv_sum": None, "acv_sum": None}
                )
                entry["count"] += 1
                if tcv is not None:
                    entry["tcv_sum"] = (entry["tcv_sum"] or Decimal("0")) + tcv
                if acv is not None:
                    entry["acv_sum"] = (entry["acv_sum"] or Decimal("0")) + acv

    expiring_windows = [
        {
            "label": f"Next {days} Days",
            "count": summary[f"expiring_{days}_count"],
            "by_currency": sorted(buckets[days].values(), key=lambda r: r["currency"]),
        }
        for days in (30, 60, 90)
    ]

    notice_contracts = (
        contracts_qs.filter(
            lifecycle_stage__in=ClmContract.ACTIVE_STAGES,
            notice_deadline__isnull=False,
            notice_deadline__lte=today,
            expiration_date__gte=today,
        )
        .select_related("counterparty")
        .only("id", "number", "title", "notice_deadline", "expiration_date", "counterparty_id", "counterparty__name")
        .order_by("notice_deadline", "expiration_date")[:15]
    )

    obligation_stats = obligations_qs.aggregate(
        overdue=Count(
            "id",
            filter=Q(status__in=ClmObligation.OPEN_STATUSES, due_date__lt=today),
        ),
        due_soon_30=Count(
            "id",
            filter=Q(
                status__in=ClmObligation.OPEN_STATUSES,
                due_date__gte=today,
                due_date__lte=today + timedelta(days=30),
            ),
        ),
        in_alert_window=Count(
            "id",
            filter=Q(
                status__in=ClmObligation.OPEN_STATUSES,
                alert_trigger_date__isnull=False,
                alert_trigger_date__lte=today,
                due_date__gte=today,
            ),
        ),
        at_risk=Count("id", filter=Q(status="at_risk")),
        breached=Count("id", filter=Q(status="breached")),
        completed=Count("id", filter=Q(status="completed")),
    )

    risk_rank = Case(
        When(risk_level="critical", then=Value(3)),
        When(risk_level="high", then=Value(2)),
        When(risk_level="medium", then=Value(1)),
        default=Value(0),
        output_field=IntegerField(),
    )
    urgent_obligations = (
        obligations_qs.filter(
            Q(status__in=("at_risk", "breached"))
            | Q(status__in=ClmObligation.OPEN_STATUSES, due_date__lte=today + timedelta(days=30))
        )
        .select_related("contract")
        .only("id", "number", "title", "due_date", "status", "risk_level", "contract_id", "contract__number")
        .annotate(_risk_rank=risk_rank)
        .order_by("due_date", "-_risk_rank", "-id")[:15]
    )

    exposure_rows = (
        obligations_qs.filter(
            status__in=("pending", "in_progress", "at_risk", "breached"),
            financial_exposure__isnull=False,
        )
        .values("currency__code")
        .annotate(exposure_sum=Sum("financial_exposure"), count=Count("id"))
        .order_by("currency__code")
    )
    exposure_by_currency = [
        {
            "currency": row["currency__code"] or "UNSPECIFIED",
            "exposure_sum": row["exposure_sum"],
            "count": row["count"],
        }
        for row in exposure_rows
    ]

    neg_agg = rounds_qs.aggregate(
        total_rounds=Count("id"),
        deviation_count=Count(
            "id",
            filter=Q(playbook_position_used__in=("custom_deviation", "walk_away_breach")),
        ),
        avg_turnaround_hours=Avg("turnaround_hours"),
    )
    total_contracts = summary["total_contracts"] or 0
    total_rounds = neg_agg["total_rounds"] or 0
    avg_rounds_per_contract = round(total_rounds / total_contracts, 2) if total_contracts > 0 else None
    deviation_rate_pct = round((neg_agg["deviation_count"] / total_rounds) * 100.0, 1) if total_rounds > 0 else None
    avg_turnaround = (
        Decimal(str(neg_agg["avg_turnaround_hours"])).quantize(Decimal("0.01"))
        if neg_agg["avg_turnaround_hours"] is not None
        else None
    )
    negotiation_metrics = {
        "total_rounds": total_rounds,
        "avg_rounds_per_contract": avg_rounds_per_contract,
        "deviation_count": neg_agg["deviation_count"],
        "deviation_rate_pct": deviation_rate_pct,
        "avg_turnaround_hours": avg_turnaround,
    }

    cycle_agg = contracts_qs.aggregate(
        total_cycle=Avg(
            ExpressionWrapper(F("executed_at") - F("created_at"), output_field=DurationField()),
            filter=Q(executed_at__isnull=False, executed_at__gte=F("created_at")),
        ),
        review_cycle=Avg(
            ExpressionWrapper(F("approved_at") - F("submitted_for_review_at"), output_field=DurationField()),
            filter=Q(
                submitted_for_review_at__isnull=False,
                approved_at__isnull=False,
                approved_at__gte=F("submitted_for_review_at"),
            ),
        ),
        sign_cycle=Avg(
            ExpressionWrapper(F("executed_at") - F("sent_for_signature_at"), output_field=DurationField()),
            filter=Q(
                sent_for_signature_at__isnull=False,
                executed_at__isnull=False,
                executed_at__gte=F("sent_for_signature_at"),
            ),
        ),
    )
    cycle_metrics = {
        "avg_total_cycle_days": _duration_to_days(cycle_agg["total_cycle"]),
        "avg_review_to_approval_days": _duration_to_days(cycle_agg["review_cycle"]),
        "avg_sign_to_execute_days": _duration_to_days(cycle_agg["sign_cycle"]),
    }

    stage_breakdown = [
        {
            "stage": val,
            "label": label,
            "count": summary[f"stage_{val}"],
            "badge": ClmContract.STAGE_CSS.get(val, "badge-slate"),
        }
        for val, label in ClmContract.LIFECYCLE_STAGE_CHOICES
    ]

    return render(
        request,
        "documents/contract_lifecycle/dashboard/index.html",
        {
            "summary": summary,
            "expiring_windows": expiring_windows,
            "notice_contracts": notice_contracts,
            "obligation_stats": obligation_stats,
            "urgent_obligations": urgent_obligations,
            "exposure_by_currency": exposure_by_currency,
            "negotiation_metrics": negotiation_metrics,
            "cycle_metrics": cycle_metrics,
            "stage_breakdown": stage_breakdown,
            "today": today,
            "is_clm_admin": _is_clm_admin(request.user),
        },
    )


class _Echo:
    def write(self, value):
        return value


@tenant_admin_required
def clm_dashboard_export(request):
    tenant = request.tenant
    if tenant is None:
        return HttpResponseForbidden("Select a tenant workspace before exporting contracts.")

    type_labels = dict(ClmContract.CONTRACT_TYPE_CHOICES)
    dir_labels = dict(ClmContract.DIRECTION_CHOICES)
    stage_labels = dict(ClmContract.LIFECYCLE_STAGE_CHOICES)
    term_labels = dict(ClmContract.TERM_TYPE_CHOICES)
    method_labels = dict(ClmContract.EXECUTION_METHOD_CHOICES)
    env_labels = dict(ClmContract.ENVELOPE_STATUS_CHOICES)

    header = [
        "Number",
        "Title",
        "Type",
        "Direction",
        "Lifecycle Stage",
        "Counterparty",
        "Org Unit",
        "Owner",
        "Currency",
        "Total Contract Value",
        "Annual Contract Value",
        "Effective Date",
        "Expiration Date",
        "Term Type",
        "Notice Deadline",
        "Execution Method",
        "Envelope Status",
        "External Envelope ID",
        "Risk Score",
        "Risk Tier",
        "Source Module",
        "Source Ref",
    ]

    fields = (
        "number",
        "title",
        "contract_type",
        "direction",
        "lifecycle_stage",
        "counterparty__name",
        "org_unit__name",
        "owner__first_name",
        "owner__last_name",
        "owner__username",
        "currency__code",
        "total_contract_value",
        "annual_contract_value",
        "effective_date",
        "expiration_date",
        "term_type",
        "notice_deadline",
        "execution_method",
        "external_envelope_status",
        "external_envelope_id",
        "risk_score",
        "risk_tier",
        "source_module",
        "source_ref_number",
    )

    def _rows():
        writer = csv.writer(_Echo())
        yield writer.writerow([csv_safe(h) for h in header])
        exported_count = 0
        last_number = ""
        try:
            while exported_count < MAX_CSV_ROWS:
                batch_limit = min(500, MAX_CSV_ROWS - exported_count)
                batch_qs = ClmContract.objects.filter(tenant=tenant)
                if last_number:
                    batch_qs = batch_qs.filter(number__gt=last_number)
                batch = list(batch_qs.order_by("number").values_list(*fields)[:batch_limit])
                if not batch:
                    break
                for row in batch:
                    (
                        number,
                        title,
                        c_type,
                        direction,
                        stage,
                        counterparty_name,
                        org_unit_name,
                        owner_first,
                        owner_last,
                        owner_user,
                        curr_code,
                        tcv,
                        acv,
                        eff_date,
                        exp_date,
                        term_type,
                        notice_dl,
                        exec_method,
                        env_status,
                        env_id,
                        risk_score,
                        risk_tier,
                        src_mod,
                        src_ref,
                    ) = row
                    owner_display = f"{owner_first or ''} {owner_last or ''}".strip() or (owner_user or "")
                    yield writer.writerow(
                        [
                            csv_safe(number),
                            csv_safe(title),
                            csv_safe(type_labels.get(c_type, c_type)),
                            csv_safe(dir_labels.get(direction, direction)),
                            csv_safe(stage_labels.get(stage, stage)),
                            csv_safe(counterparty_name or ""),
                            csv_safe(org_unit_name or ""),
                            csv_safe(owner_display),
                            csv_safe(curr_code or ""),
                            csv_safe(tcv),
                            csv_safe(acv),
                            csv_safe(eff_date),
                            csv_safe(exp_date),
                            csv_safe(term_labels.get(term_type, term_type)),
                            csv_safe(notice_dl),
                            csv_safe(method_labels.get(exec_method, exec_method)),
                            csv_safe(env_labels.get(env_status, env_status)),
                            csv_safe(env_id),
                            csv_safe(risk_score),
                            csv_safe(risk_tier),
                            csv_safe(src_mod),
                            csv_safe(src_ref),
                        ]
                    )
                    exported_count += 1
                    last_number = number
                if len(batch) < batch_limit:
                    break
        finally:
            write_audit_log(
                request.user,
                tenant,
                "export",
                changes={
                    "export": "clm_contracts_csv",
                    "row_count": exported_count,
                    "max_rows": MAX_CSV_ROWS,
                },
                tenant=tenant,
            )
            log_document_event(
                tenant,
                "downloaded",
                actor=request.user,
                request=request,
                details={
                    "export": "clm_contracts_csv",
                    "row_count": exported_count,
                    "max_rows": MAX_CSV_ROWS,
                },
            )

    response = StreamingHttpResponse(_rows(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="clm-contracts-export.csv"'
    return response
