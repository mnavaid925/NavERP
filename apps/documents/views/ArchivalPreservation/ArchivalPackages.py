import hashlib
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.ArchivalPreservation.ArchivalPackages import ArchivalPackageForm
from apps.documents.models.ArchivalPreservation.ArchivalPackages import ArchivalPackage
from apps.documents.models.ArchivalPreservation.ArchivePolicies import ArchivePolicy
from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.views._common import (
    documents_object,
    documents_scope,
    paginate_queryset,
    parse_int_param,
)
from apps.documents.views.ArchivalPreservation._audit import record_archival_audit

MAX_FIXITY_FILE_BYTES = 100 * 1024 * 1024  # 100 MB sync cap


def _apply_sensitive_headers(response):
    response["Cache-Control"] = "no-store, private"
    response["Pragma"] = "no-cache"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _record_dms_audit(request, package, action_type, details=None, is_success=True, failure_reason=""):
    return record_archival_audit(
        request,
        tenant=request.tenant,
        document=package.document if package and package.document_id else None,
        version=package.version if package and package.version_id else None,
        action_type=action_type,
        details=details,
        is_success=is_success,
        failure_reason=failure_reason,
    )


@login_required
def archival_package_list(request):
    hold_exists = DocumentLegalHold.objects.filter(
        tenant=request.tenant,
        document_id=OuterRef("document_id"),
        is_active=True,
    )
    qs = documents_scope(
        ArchivalPackage.objects.select_related("document", "version", "storage_volume", "archived_by").defer(
            "anchor_proof_json",
            "premis_events_json",
            "premis_agents_json",
            "premis_rights_json",
            "bag_manifest_json",
        ),
        request,
    ).annotate(has_active_hold=Exists(hold_exists))

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(title__icontains=q)
            | Q(document__number__icontains=q)
            | Q(document__title__icontains=q)
            | Q(pronom_puid__icontains=q)
        )

    oais_status = request.GET.get("oais_status", "").strip()
    if oais_status in dict(ArchivalPackage.OAIS_STATUS_CHOICES):
        qs = qs.filter(oais_status=oais_status)

    fixity_status = request.GET.get("fixity_status", "").strip()
    if fixity_status in dict(ArchivalPackage.FIXITY_STATUS_CHOICES):
        qs = qs.filter(fixity_status=fixity_status)

    worm_mode = request.GET.get("worm_mode", "").strip()
    if worm_mode in dict(ArchivalPackage.WORM_MODE_CHOICES):
        qs = qs.filter(worm_mode=worm_mode)

    format_risk = request.GET.get("format_risk", "").strip()
    if format_risk in dict(ArchivalPackage.FORMAT_RISK_CHOICES):
        qs = qs.filter(format_risk_level=format_risk)

    package_type = request.GET.get("package_type", "").strip()
    if package_type in dict(ArchivalPackage.PACKAGE_TYPE_CHOICES):
        qs = qs.filter(package_type=package_type)

    volume, volume_id = parse_int_param(request.GET.get("volume"))
    if volume_id is not None:
        qs = qs.filter(storage_volume_id=volume_id)

    policy, policy_id = parse_int_param(request.GET.get("policy"))
    if policy_id is not None:
        qs = qs.filter(policy_id=policy_id)

    stats = qs.aggregate(
        total_count=Count("id"),
        preserved_count=Count("id", filter=Q(oais_status="preserved_aip")),
        worm_locked_count=Count("id", filter=Q(is_worm_locked=True)),
        fixity_mismatch_count=Count("id", filter=Q(fixity_status="mismatch")),
        obsolete_risk_count=Count("id", filter=Q(format_risk_level__in=["high", "obsolete"])),
    )
    page_obj = paginate_queryset(qs, request, total_count=stats["total_count"] or 0)
    volumes = StorageVolume.objects.filter(tenant=request.tenant).only("id", "name").order_by("name")
    policies = ArchivePolicy.objects.filter(tenant=request.tenant).only("id", "code").order_by("code")

    return render(
        request,
        "documents/archival/archival_package/list.html",
        {
            "packages": page_obj.object_list,
            "page_obj": page_obj,
            "total_count": stats["total_count"] or 0,
            "preserved_count": stats["preserved_count"] or 0,
            "worm_locked_count": stats["worm_locked_count"] or 0,
            "fixity_mismatch_count": stats["fixity_mismatch_count"] or 0,
            "obsolete_risk_count": stats["obsolete_risk_count"] or 0,
            "oais_status_choices": ArchivalPackage.OAIS_STATUS_CHOICES,
            "fixity_status_choices": ArchivalPackage.FIXITY_STATUS_CHOICES,
            "worm_mode_choices": ArchivalPackage.WORM_MODE_CHOICES,
            "format_risk_choices": ArchivalPackage.FORMAT_RISK_CHOICES,
            "package_type_choices": ArchivalPackage.PACKAGE_TYPE_CHOICES,
            "volumes": volumes,
            "policies": policies,
            "q": q,
            "oais_status": oais_status,
            "fixity_status": fixity_status,
            "worm_mode": worm_mode,
            "format_risk": format_risk,
            "package_type": package_type,
            "volume": volume,
            "policy": policy,
        },
    )


@login_required
def archival_package_create(request):
    if request.method == "POST":
        form = ArchivalPackageForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            with transaction.atomic():
                pkg = form.save(commit=False)
                pkg.tenant = request.tenant
                pkg.archived_by = request.user
                if pkg.package_type == "dip":
                    pkg.oais_status = "disseminated_dip"
                elif pkg.package_type == "sip":
                    pkg.oais_status = "ingesting_sip"
                else:
                    # AIPs enter validating until live fixity verification / approval completes (I13).
                    pkg.oais_status = "validating"
                pkg.archived_at = None
                pkg.append_premis_event(
                    "ingestion",
                    "success",
                    f"Registered {pkg.get_package_type_display()} ({pkg.get_package_format_display()}).",
                    actor_name=request.user.get_full_name() or request.user.username,
                )
                pkg.save()
                write_audit_log(
                    request.user,
                    pkg,
                    "create",
                    {"detail": f"Created archival package {pkg.number} for {pkg.document.number}"},
                    tenant=request.tenant,
                )
                _record_dms_audit(
                    request,
                    pkg,
                    "archived",
                    {"package_number": pkg.number, "package_type": pkg.package_type, "worm_mode": pkg.worm_mode},
                )
            messages.success(request, f"Archival package {pkg.number} created.")
            return redirect("documents:archival_package_detail", pk=pkg.pk)
    else:
        form = ArchivalPackageForm(tenant=request.tenant)

    return render(
        request,
        "documents/archival/archival_package/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def archival_package_detail(request, pk):
    pkg = documents_object(
        request,
        ArchivalPackage,
        pk,
        select_related=(
            "document",
            "version",
            "policy",
            "storage_volume",
            "original_folder",
            "record_declaration",
            "core_data_archive",
            "encryption_key",
            "archived_by",
            "vault_locked_by",
        ),
    )
    migration_jobs = (
        pkg.migration_jobs.filter(tenant=request.tenant)
        .select_related("source_version", "target_version", "requested_by")
        .defer("validation_report_json")
        .order_by("-created_at")[:10]
    )
    retrieval_requests = (
        pkg.retrieval_requests.filter(tenant=request.tenant)
        .select_related("requested_by", "approved_by")
        .defer("passcode_hash", "business_justification", "rejection_reason", "notes")
        .order_by("-requested_at")[:10]
    )
    active_legal_holds = list(
        DocumentLegalHold.objects.filter(
            tenant=request.tenant,
            document=pkg.document,
            is_active=True,
        ).select_related("placed_by")
    )
    has_holds = bool(active_legal_holds)
    is_admin = bool(request.user.is_superuser or getattr(request.user, "is_tenant_admin", False))
    can_advance_vault_lock = (
        is_admin
        and pkg.worm_mode != "none"
        and pkg.vault_lock_state in ("unlocked", "lock_in_progress")
    )
    can_delete = not pkg.is_compliance_locked and not has_holds and (
        is_admin or (not pkg.is_worm_locked and pkg.worm_mode not in ("governance", "compliance"))
    )
    can_anchor = is_admin and not pkg.is_compliance_locked and pkg.anchor_status != "anchored"
    bag_manifest_pretty = json.dumps(pkg.bag_manifest_json, indent=2, sort_keys=True) if pkg.bag_manifest_json else ""
    premis_agents_pretty = json.dumps(pkg.premis_agents_json, indent=2, sort_keys=True) if pkg.premis_agents_json else ""
    premis_rights_pretty = json.dumps(pkg.premis_rights_json, indent=2, sort_keys=True) if pkg.premis_rights_json else ""
    return render(
        request,
        "documents/archival/archival_package/detail.html",
        {
            "package": pkg,
            "migration_jobs": migration_jobs,
            "retrieval_requests": retrieval_requests,
            "active_legal_holds": active_legal_holds,
            "can_advance_vault_lock": can_advance_vault_lock,
            "can_delete": can_delete,
            "can_anchor": can_anchor,
            "bag_manifest_pretty": bag_manifest_pretty,
            "premis_agents_pretty": premis_agents_pretty,
            "premis_rights_pretty": premis_rights_pretty,
            "anchor_method_choices": [
                (k, v) for k, v in ArchivalPackage.ANCHOR_METHOD_CHOICES if k != "none"
            ],
        },
    )


@login_required
def archival_package_edit(request, pk):
    is_admin = bool(request.user.is_superuser or getattr(request.user, "is_tenant_admin", False))
    if request.method == "POST":
        with transaction.atomic():
            pkg = get_object_or_404(
                ArchivalPackage.objects.select_for_update().filter(tenant=request.tenant),
                pk=pk,
            )
            if not is_admin and (pkg.is_worm_locked or pkg.worm_mode in ("governance", "compliance")):
                raise PermissionDenied("Only a tenant administrator can edit WORM-protected archival packages.")
            form = ArchivalPackageForm(request.POST, instance=pkg, tenant=request.tenant)
            if form.is_valid():
                try:
                    pkg = form.save()
                    write_audit_log(
                        request.user,
                        pkg,
                        "update",
                        {"detail": f"Updated archival package {pkg.number}"},
                        tenant=request.tenant,
                    )
                except ValidationError as exc:
                    messages.error(request, "; ".join(exc.messages))
                else:
                    messages.success(request, f"Archival package {pkg.number} updated.")
                    return redirect("documents:archival_package_detail", pk=pkg.pk)
    else:
        pkg = documents_object(request, ArchivalPackage, pk)
        if not is_admin and (pkg.is_worm_locked or pkg.worm_mode in ("governance", "compliance")):
            raise PermissionDenied("Only a tenant administrator can edit WORM-protected archival packages.")
        form = ArchivalPackageForm(instance=pkg, tenant=request.tenant)

    return render(
        request,
        "documents/archival/archival_package/form.html",
        {"form": form, "package": pkg, "is_edit": True},
    )


@login_required
@require_POST
def archival_package_delete(request, pk):
    is_admin = bool(request.user.is_superuser or getattr(request.user, "is_tenant_admin", False))
    with transaction.atomic():
        pkg = get_object_or_404(
            ArchivalPackage.objects.select_for_update().filter(tenant=request.tenant),
            pk=pk,
        )
        if not is_admin and (pkg.is_worm_locked or pkg.worm_mode in ("governance", "compliance")):
            raise PermissionDenied("Only a tenant administrator can delete WORM-protected archival packages.")
        if pkg.is_compliance_locked:
            messages.error(request, f"{pkg.number} is compliance-locked and cannot be deleted.")
            return redirect("documents:archival_package_detail", pk=pkg.pk)
        if pkg.is_under_legal_hold:
            messages.error(request, f"{pkg.number} is under an active legal hold and cannot be deleted.")
            return redirect("documents:archival_package_detail", pk=pkg.pk)
        label = f"{pkg.number} — {pkg.title}"
        try:
            write_audit_log(
                request.user,
                pkg,
                "delete",
                {"detail": f"Deleted archival package {label}"},
                tenant=request.tenant,
            )
            pkg.delete()
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
            return redirect("documents:archival_package_detail", pk=pkg.pk)
    messages.success(request, f"Archival package {label} deleted.")
    return redirect("documents:archival_package_list")


@login_required
@require_POST
def archival_package_verify_fixity(request, pk):
    pkg_snapshot = documents_object(
        request,
        ArchivalPackage,
        pk,
        select_related=("document", "version"),
    )
    actor_name = request.user.get_full_name() or request.user.username
    algo_name = ArchivalPackage.HASHLIB_MAP.get(pkg_snapshot.checksum_algorithm)
    expected = (pkg_snapshot.expected_checksum or "").strip().lower()
    orig_version_id = pkg_snapshot.version_id
    orig_algo = pkg_snapshot.checksum_algorithm

    computed = ""
    if not algo_name or not expected or not orig_version_id or not pkg_snapshot.version.file:
        status = "unverified"
        detail = "No readable bitstream file or expected checksum available for live verification."
    else:
        try:
            file_field = pkg_snapshot.version.file
            if file_field.size and file_field.size > MAX_FIXITY_FILE_BYTES:
                status = "error"
                detail = f"Bitstream exceeds {MAX_FIXITY_FILE_BYTES // (1024 * 1024)} MB synchronous fixity verification limit."
            else:
                hasher = hashlib.new(algo_name)
                with file_field.open("rb") as fh:
                    bytes_read = 0
                    for chunk in iter(lambda: fh.read(65536), b""):
                        bytes_read += len(chunk)
                        if bytes_read > MAX_FIXITY_FILE_BYTES:
                            raise ValueError("Bitstream exceeded 100 MB synchronous verification cap.")
                        hasher.update(chunk)
                computed = hasher.hexdigest().lower()
        except (FileNotFoundError, OSError, ValueError) as exc:
            status = "error"
            detail = f"Failed to read bitstream file: {exc}"
        else:
            if computed == expected:
                status = "valid"
                detail = f"Live {orig_algo} digest matched expected checksum."
            else:
                status = "mismatch"
                detail = f"Checksum mismatch: expected {expected[:16]}..., got {computed[:16]}..."

    now = timezone.now()
    with transaction.atomic():
        pkg = get_object_or_404(
            ArchivalPackage.objects.select_for_update()
            .select_related("document", "version")
            .filter(tenant=request.tenant),
            pk=pk,
        )
        if (
            pkg.version_id != orig_version_id
            or pkg.checksum_algorithm != orig_algo
            or (pkg.expected_checksum or "").strip().lower() != expected
        ):
            messages.warning(
                request,
                f"Package {pkg.number} changed during fixity verification; please re-run the check.",
            )
            return redirect("documents:archival_package_detail", pk=pkg.pk)

        pkg.last_computed_checksum = computed
        pkg.fixity_status = status
        pkg.last_fixity_check_at = now
        pkg.fixity_check_count = (pkg.fixity_check_count or 0) + 1
        pkg.append_premis_event("fixity_check", status, detail, actor_name=actor_name)
        pkg.save(
            update_fields=[
                "last_computed_checksum",
                "fixity_status",
                "last_fixity_check_at",
                "fixity_check_count",
                "premis_events_json",
                "updated_at",
            ]
        )
        write_audit_log(
            request.user,
            pkg,
            "update",
            {"detail": f"Fixity check on {pkg.number} returned '{status}'."},
            tenant=request.tenant,
        )
        if status == "valid":
            _record_dms_audit(
                request,
                pkg,
                "fixity_verified",
                {"package_number": pkg.number, "event": "fixity_verified", "algorithm": pkg.checksum_algorithm},
            )
        elif status == "mismatch":
            _record_dms_audit(
                request,
                pkg,
                "fixity_mismatch",
                {"package_number": pkg.number, "event": "fixity_mismatch", "algorithm": pkg.checksum_algorithm},
                is_success=False,
                failure_reason="checksum_mismatch",
            )
        else:
            _record_dms_audit(
                request,
                pkg,
                "fixity_verified",
                {"package_number": pkg.number, "event": f"fixity_check_{status}", "fixity_status": status},
                is_success=False,
                failure_reason=f"fixity_{status}",
            )

    if status == "valid":
        messages.success(request, f"Fixity verified for {pkg.number}: live bitstream matched expected checksum.")
    elif status == "mismatch":
        messages.error(request, f"Fixity MISMATCH detected on {pkg.number}! Inspect package immediately.")
    else:
        messages.warning(
            request,
            f"Fixity check status for {pkg.number}: {status}. Live hash requires a readable local DocumentVersion file and expected checksum.",
        )
    return redirect("documents:archival_package_detail", pk=pkg.pk)


@tenant_admin_required
@require_POST
def archival_package_advance_vault_lock(request, pk):
    with transaction.atomic():
        pkg = get_object_or_404(
            ArchivalPackage.objects.select_for_update().select_related("document").filter(tenant=request.tenant),
            pk=pk,
        )
        try:
            new_state = pkg.advance_vault_lock(request.user)
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
            return redirect("documents:archival_package_detail", pk=pkg.pk)
        write_audit_log(
            request.user,
            pkg,
            "update",
            {"detail": f"Advanced vault lock on {pkg.number} to '{new_state}' ({pkg.worm_mode})."},
            tenant=request.tenant,
        )
        _record_dms_audit(
            request,
            pkg,
            "worm_locked" if new_state == "locked_immutable" else "archived",
            {
                "package_number": pkg.number,
                "event": "vault_lock_completed" if new_state == "locked_immutable" else "vault_lock_initiated",
                "vault_lock_state": new_state,
                "worm_mode": pkg.worm_mode,
            },
        )

    messages.success(request, f"Vault lock state for {pkg.number} is now {pkg.get_vault_lock_state_display()}.")
    return redirect("documents:archival_package_detail", pk=pkg.pk)


@tenant_admin_required
@require_POST
def archival_package_anchor(request, pk):
    allowed_methods = {k: v for k, v in ArchivalPackage.ANCHOR_METHOD_CHOICES if k != "none"}
    method = request.POST.get("anchor_method", "").strip()
    if method not in allowed_methods:
        messages.error(request, "Select a valid anchoring method.")
        return redirect("documents:archival_package_detail", pk=pk)

    with transaction.atomic():
        pkg = get_object_or_404(
            ArchivalPackage.objects.select_for_update().select_related("document").filter(tenant=request.tenant),
            pk=pk,
        )
        if pkg.anchor_status == "anchored":
            messages.error(request, f"{pkg.number} is already anchored and cannot be re-anchored.")
            return redirect("documents:archival_package_detail", pk=pkg.pk)
        if pkg.is_compliance_locked:
            messages.error(request, f"{pkg.number} is compliance-locked and its anchor metadata cannot be modified.")
            return redirect("documents:archival_package_detail", pk=pkg.pk)
        merkle_root = pkg.compute_merkle_root()
        pkg.anchor_method = method
        pkg.anchor_merkle_root = merkle_root
        now = timezone.now()
        if method == "internal_chain_hash":
            pkg.anchor_status = "anchored"
            pkg.anchored_at = now
            outcome_note = "Recorded deterministic SHA-256 internal chain anchor (no external network submission)."
        else:
            pkg.anchor_status = "pending_confirmation"
            pkg.anchored_at = None
            outcome_note = (
                f"Prepared Merkle root for {allowed_methods[method]}. "
                "External TSA/blockchain submission is not executed inside NavERP."
            )
        pkg.anchor_proof_json = {
            "method": method,
            "merkle_root": merkle_root,
            "prepared_at": now.isoformat(),
            "external_submitted": False,
            "note": outcome_note,
        }
        pkg.append_premis_event(
            "cryptographic_anchor",
            pkg.anchor_status,
            outcome_note,
            actor_name=request.user.get_full_name() or request.user.username,
        )
        pkg.save()
        write_audit_log(
            request.user,
            pkg,
            "update",
            {"detail": f"Anchored {pkg.number} via {method} ({pkg.anchor_status})."},
            tenant=request.tenant,
        )
        _record_dms_audit(
            request,
            pkg,
            "archived",
            {
                "package_number": pkg.number,
                "event": "cryptographic_anchor",
                "anchor_method": method,
                "anchor_status": pkg.anchor_status,
            },
        )

    messages.success(request, f"Anchor metadata recorded for {pkg.number} ({pkg.get_anchor_status_display()}).")
    return redirect("documents:archival_package_detail", pk=pkg.pk)


@login_required
def archival_package_export_manifest(request, pk):
    pkg = documents_object(
        request,
        ArchivalPackage,
        pk,
        select_related=("document", "version", "storage_volume"),
    )
    payload = {
        "package_number": pkg.number,
        "title": pkg.title,
        "document_number": pkg.document.number,
        "version_label": pkg.version.version_label if pkg.version else None,
        "package_type": pkg.package_type,
        "package_format": pkg.package_format,
        "oais_status": pkg.oais_status,
        "storage_volume": pkg.storage_volume.code if pkg.storage_volume else None,
        "storage_location": pkg.storage_location,
        "archive_size_bytes": pkg.archive_size_bytes,
        "detected_mime_type": pkg.detected_mime_type,
        "pronom_puid": pkg.pronom_puid,
        "preservation_format": pkg.preservation_format,
        "format_risk_level": pkg.format_risk_level,
        "checksum_algorithm": pkg.checksum_algorithm,
        "expected_checksum": pkg.expected_checksum,
        "last_computed_checksum": pkg.last_computed_checksum,
        "fixity_status": pkg.fixity_status,
        "last_fixity_check_at": pkg.last_fixity_check_at.isoformat() if pkg.last_fixity_check_at else None,
        "worm_mode": pkg.worm_mode,
        "worm_retain_until": pkg.worm_retain_until.isoformat() if pkg.worm_retain_until else None,
        "vault_lock_state": pkg.vault_lock_state,
        "vault_locked_at": pkg.vault_locked_at.isoformat() if pkg.vault_locked_at else None,
        "anchor_method": pkg.anchor_method,
        "anchor_status": pkg.anchor_status,
        "anchor_merkle_root": pkg.anchor_merkle_root,
        "anchor_reference": pkg.anchor_reference,
        "anchor_proof": pkg.anchor_proof_json,
        "audit_chain_hash_ref": pkg.audit_chain_hash_ref,
        "premis_events": pkg.premis_events_json,
        "premis_agents": pkg.premis_agents_json,
        "premis_rights": pkg.premis_rights_json,
        "bag_manifest": pkg.bag_manifest_json,
        "exported_at": timezone.now().isoformat(),
    }
    _record_dms_audit(
        request,
        pkg,
        "downloaded",
        {"package_number": pkg.number, "event": "manifest_exported"},
    )
    safe_name = "".join(c for c in pkg.number if c.isalnum() or c in ("-", "_")) or "package"
    encoder = json.JSONEncoder(indent=2, sort_keys=True)
    response = StreamingHttpResponse(
        encoder.iterencode(payload),
        content_type="application/json",
    )
    response["Content-Disposition"] = f'attachment; filename="{safe_name}-manifest.json"'
    return _apply_sensitive_headers(response)
