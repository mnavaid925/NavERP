import hashlib
import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.documents.models._base import TenantNumbered
from apps.documents.models.AuditReporting.DocumentAuditTrails import DocumentAuditTrail
from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold


class ArchivalPackage(TenantNumbered):
    """OAIS SIP/AIP/DIP archival package with PREMIS metadata, fixity, WORM vault lock, and anchor proofs."""

    NUMBER_PREFIX = "DAIP"

    PACKAGE_TYPE_CHOICES = (
        ("sip", "SIP (Submission)"),
        ("aip", "AIP (Archival)"),
        ("dip", "DIP (Dissemination)"),
    )

    PACKAGE_FORMAT_CHOICES = (
        ("bagit", "BagIt (RFC 8493)"),
        ("mets_premis", "METS + PREMIS"),
        ("zip_manifest", "ZIP + JSON Manifest"),
        ("native_flat", "Native Flat Package"),
    )

    OAIS_STATUS_CHOICES = (
        ("ingesting_sip", "Ingesting SIP"),
        ("validating", "Validating"),
        ("preserved_aip", "Preserved AIP"),
        ("rehydrating", "Rehydrating"),
        ("disseminated_dip", "Disseminated DIP"),
        ("quarantined", "Quarantined"),
        ("expired", "Expired"),
        ("destroyed", "Destroyed"),
    )

    PRESERVATION_FORMAT_CHOICES = (
        ("original", "Original Bitstream"),
        ("pdf_a_1b", "PDF/A-1b"),
        ("pdf_a_2b", "PDF/A-2b"),
        ("pdf_a_3b", "PDF/A-3b"),
        ("tiff_uncompressed", "TIFF Uncompressed"),
        ("xml_utf8", "XML (UTF-8)"),
        ("csv_utf8", "CSV (UTF-8)"),
        ("other", "Other Open Format"),
    )

    FORMAT_RISK_CHOICES = (
        ("low", "Low Risk"),
        ("moderate", "Moderate Risk"),
        ("high", "High Risk"),
        ("obsolete", "Obsolete / At Risk"),
    )

    CHECKSUM_ALGORITHM_CHOICES = (
        ("sha256", "SHA-256"),
        ("sha512", "SHA-512"),
        ("sha3_256", "SHA3-256"),
        ("md5_legacy", "MD5 (Legacy Only)"),
    )

    HASHLIB_MAP = {
        "sha256": "sha256",
        "sha512": "sha512",
        "sha3_256": "sha3_256",
        "md5_legacy": "md5",
    }

    FIXITY_STATUS_CHOICES = (
        ("unverified", "Unverified"),
        ("valid", "Valid"),
        ("mismatch", "Mismatch"),
        ("error", "Error"),
    )

    WORM_MODE_CHOICES = (
        ("none", "None"),
        ("governance", "Governance"),
        ("compliance", "Compliance"),
    )

    VAULT_LOCK_STATE_CHOICES = (
        ("unlocked", "Unlocked"),
        ("lock_in_progress", "Lock In Progress"),
        ("locked_immutable", "Locked (Immutable)"),
    )

    ANCHOR_METHOD_CHOICES = (
        ("none", "None"),
        ("rfc_3161_tsa", "RFC 3161 TSA"),
        ("opentimestamps_btc", "OpenTimestamps (Bitcoin)"),
        ("ksi_hash_tree", "KSI Hash Tree"),
        ("evm_merkle_anchor", "EVM Merkle Anchor"),
        ("internal_chain_hash", "Internal Chain Hash"),
    )

    ANCHOR_STATUS_CHOICES = (
        ("not_anchored", "Not Anchored"),
        ("pending_confirmation", "Pending Confirmation"),
        ("anchored", "Anchored"),
        ("verification_failed", "Verification Failed"),
    )

    OAIS_STATUS_CSS = {
        "ingesting_sip": "badge-info",
        "validating": "badge-amber",
        "preserved_aip": "badge-green",
        "rehydrating": "badge-amber",
        "disseminated_dip": "badge-info",
        "quarantined": "badge-red",
        "expired": "badge-muted",
        "destroyed": "badge-muted",
    }

    FIXITY_STATUS_CSS = {
        "unverified": "badge-slate",
        "valid": "badge-green",
        "mismatch": "badge-red",
        "error": "badge-amber",
    }

    FORMAT_RISK_CSS = {
        "low": "badge-green",
        "moderate": "badge-info",
        "high": "badge-amber",
        "obsolete": "badge-red",
    }

    WORM_MODE_CSS = {
        "none": "badge-muted",
        "governance": "badge-amber",
        "compliance": "badge-red",
    }

    VAULT_LOCK_CSS = {
        "unlocked": "badge-slate",
        "lock_in_progress": "badge-amber",
        "locked_immutable": "badge-green",
    }

    ANCHOR_STATUS_CSS = {
        "not_anchored": "badge-muted",
        "pending_confirmation": "badge-amber",
        "anchored": "badge-green",
        "verification_failed": "badge-red",
    }

    PACKAGE_TYPE_CSS = {
        "sip": "badge-info",
        "aip": "badge-green",
        "dip": "badge-slate",
    }

    title = models.CharField(max_length=255)
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.PROTECT,
        related_name="archival_packages",
    )
    version = models.ForeignKey(
        "documents.DocumentVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="archival_packages",
    )
    policy = models.ForeignKey(
        "documents.ArchivePolicy",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="archival_packages",
    )
    storage_volume = models.ForeignKey(
        "documents.StorageVolume",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="archival_packages",
    )
    original_folder = models.ForeignKey(
        "documents.DocumentFolder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="archived_packages",
    )
    record_declaration = models.ForeignKey(
        "documents.RecordDeclaration",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="archival_packages",
    )
    core_data_archive = models.ForeignKey(
        "core.DataArchive",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_archival_packages",
    )
    encryption_key = models.ForeignKey(
        "tenants.EncryptionKey",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_archival_packages",
        help_text="Reference to EncryptionKey metadata handle only (never stores plaintext secrets).",
    )
    package_type = models.CharField(
        max_length=8,
        choices=PACKAGE_TYPE_CHOICES,
        default="aip",
    )
    package_format = models.CharField(
        max_length=20,
        choices=PACKAGE_FORMAT_CHOICES,
        default="bagit",
    )
    oais_status = models.CharField(
        max_length=24,
        choices=OAIS_STATUS_CHOICES,
        default="ingesting_sip",
    )
    storage_location = models.CharField(max_length=255, blank=True)
    archive_size_bytes = models.BigIntegerField(
        null=True,
        blank=True,
        help_text="Recorded package size in bytes. Leave blank when unknown (NULL != 0).",
    )
    detected_mime_type = models.CharField(max_length=100, blank=True)
    pronom_puid = models.CharField(max_length=32, blank=True, help_text="PRONOM registry identifier, e.g. fmt/477.")
    preservation_format = models.CharField(
        max_length=25,
        choices=PRESERVATION_FORMAT_CHOICES,
        default="original",
    )
    format_risk_level = models.CharField(
        max_length=16,
        choices=FORMAT_RISK_CHOICES,
        default="low",
    )
    checksum_algorithm = models.CharField(
        max_length=16,
        choices=CHECKSUM_ALGORITHM_CHOICES,
        default="sha256",
    )
    expected_checksum = models.CharField(max_length=128, blank=True)
    last_computed_checksum = models.CharField(max_length=128, blank=True)
    fixity_status = models.CharField(
        max_length=16,
        choices=FIXITY_STATUS_CHOICES,
        default="unverified",
    )
    last_fixity_check_at = models.DateTimeField(null=True, blank=True)
    fixity_check_count = models.PositiveIntegerField(default=0)
    worm_mode = models.CharField(
        max_length=16,
        choices=WORM_MODE_CHOICES,
        default="none",
    )
    worm_retain_until = models.DateField(null=True, blank=True)
    vault_lock_state = models.CharField(
        max_length=24,
        choices=VAULT_LOCK_STATE_CHOICES,
        default="unlocked",
    )
    vault_locked_at = models.DateTimeField(null=True, blank=True)
    vault_locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="locked_archival_packages",
    )
    is_worm_locked = models.BooleanField(default=False, db_index=True)
    anchor_method = models.CharField(
        max_length=28,
        choices=ANCHOR_METHOD_CHOICES,
        default="none",
    )
    anchor_status = models.CharField(
        max_length=28,
        choices=ANCHOR_STATUS_CHOICES,
        default="not_anchored",
    )
    anchor_reference = models.CharField(max_length=255, blank=True)
    anchor_merkle_root = models.CharField(max_length=128, blank=True)
    anchored_at = models.DateTimeField(null=True, blank=True)
    anchor_proof_json = models.JSONField(default=dict, blank=True)
    premis_events_json = models.JSONField(default=list, blank=True)
    premis_agents_json = models.JSONField(default=list, blank=True)
    premis_rights_json = models.JSONField(default=dict, blank=True)
    bag_manifest_json = models.JSONField(default=dict, blank=True)
    audit_chain_hash_ref = models.CharField(max_length=64, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="archived_packages",
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Archival Package"
        verbose_name_plural = "Archival Packages"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"],
                name="doc_daip_ten_num_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "oais_status"], name="doc_daip_tnt_oais_idx"),
            models.Index(fields=["tenant", "fixity_status"], name="doc_daip_tnt_fix_idx"),
            models.Index(fields=["tenant", "is_worm_locked"], name="doc_daip_tnt_worm_idx"),
            models.Index(fields=["tenant", "format_risk_level"], name="doc_daip_tnt_risk_idx"),
            models.Index(fields=["tenant", "anchor_status"], name="doc_daip_tnt_anch_idx"),
            models.Index(fields=["tenant", "document"], name="doc_daip_tnt_doc_idx"),
            models.Index(fields=["tenant", "-created_at"], name="doc_daip_tnt_at_idx"),
            models.Index(fields=["tenant", "-is_worm_locked", "-created_at"], name="doc_daip_tnt_wl_at_idx"),
            models.Index(fields=["tenant", "worm_mode", "vault_lock_state"], name="doc_daip_tnt_wm_vl_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.title}"

    @property
    def oais_status_badge(self):
        return self.OAIS_STATUS_CSS.get(self.oais_status, "badge-slate")

    @property
    def fixity_status_badge(self):
        return self.FIXITY_STATUS_CSS.get(self.fixity_status, "badge-slate")

    @property
    def format_risk_badge(self):
        return self.FORMAT_RISK_CSS.get(self.format_risk_level, "badge-slate")

    @property
    def worm_mode_badge(self):
        return self.WORM_MODE_CSS.get(self.worm_mode, "badge-slate")

    @property
    def vault_lock_badge(self):
        return self.VAULT_LOCK_CSS.get(self.vault_lock_state, "badge-slate")

    @property
    def anchor_status_badge(self):
        return self.ANCHOR_STATUS_CSS.get(self.anchor_status, "badge-slate")

    @property
    def package_type_badge(self):
        return self.PACKAGE_TYPE_CSS.get(self.package_type, "badge-slate")

    @property
    def is_compliance_locked(self):
        return self.worm_mode == "compliance" and self.vault_lock_state == "locked_immutable"

    @property
    def is_under_legal_hold(self):
        if not self.document_id or not self.tenant_id:
            return False
        return DocumentLegalHold.objects.filter(
            tenant_id=self.tenant_id,
            document_id=self.document_id,
            is_active=True,
        ).exists()

    @property
    def display_size(self):
        size = self.archive_size_bytes
        if size is None:
            return "—"
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        if size < 1024 * 1024 * 1024:
            return f"{size / (1024 * 1024):.1f} MB"
        return f"{size / (1024 * 1024 * 1024):.2f} GB"

    _COMPLIANCE_PROTECTED_FIELDS = frozenset({
        "worm_mode",
        "vault_lock_state",
        "worm_retain_until",
        "expected_checksum",
        "checksum_algorithm",
        "document",
        "document_id",
        "version",
        "version_id",
        "package_type",
        "package_format",
        "storage_volume",
        "storage_volume_id",
        "storage_location",
        "archive_size_bytes",
        "anchor_method",
        "anchor_reference",
        "oais_status",
    })

    def _check_compliance_immutability(self, errors=None):
        if not self.pk:
            return errors or {}
        orig = (
            ArchivalPackage.objects.filter(pk=self.pk)
            .values(
                "tenant_id",
                "worm_mode",
                "vault_lock_state",
                "worm_retain_until",
                "expected_checksum",
                "checksum_algorithm",
                "document_id",
                "version_id",
                "package_type",
                "package_format",
                "storage_volume_id",
                "storage_location",
                "archive_size_bytes",
                "anchor_method",
                "anchor_reference",
            )
            .first()
        )
        if not orig:
            return errors or {}
        errs = errors if errors is not None else {}
        if orig["document_id"] and self.document_id != orig["document_id"]:
            orig_on_hold = DocumentLegalHold.objects.filter(
                tenant_id=orig["tenant_id"],
                document_id=orig["document_id"],
                is_active=True,
            ).exists()
            if orig_on_hold:
                errs["document"] = "Cannot change document while the original document is under an active legal hold."
            elif self.migration_jobs.exists() or self.retrieval_requests.exists():
                errs["document"] = "Cannot change document when linked format migration jobs or retrieval requests exist."
        is_locked = orig["worm_mode"] == "compliance" and orig["vault_lock_state"] == "locked_immutable"
        if not is_locked:
            return errs
        if self.worm_mode != "compliance":
            errs["worm_mode"] = "Compliance-locked WORM packages cannot downgrade WORM mode."
        if self.vault_lock_state != "locked_immutable":
            errs["vault_lock_state"] = "Immutable vault lock cannot be unlocked."
        if orig["worm_retain_until"]:
            if not self.worm_retain_until or self.worm_retain_until < orig["worm_retain_until"]:
                errs["worm_retain_until"] = "Compliance-locked retention date cannot be shortened or cleared."
        if (self.expected_checksum or "") != (orig["expected_checksum"] or ""):
            errs["expected_checksum"] = "Expected checksum cannot be altered on a compliance-locked package."
        if self.checksum_algorithm != orig["checksum_algorithm"]:
            errs["checksum_algorithm"] = "Checksum algorithm cannot be altered on a compliance-locked package."
        if self.document_id != orig["document_id"]:
            errs.setdefault("document", "Document cannot be altered on a compliance-locked package.")
        if self.version_id != orig["version_id"]:
            errs["version"] = "Version cannot be altered on a compliance-locked package."
        if self.package_type != orig["package_type"]:
            errs["package_type"] = "Package type cannot be altered on a compliance-locked package."
        if self.package_format != orig["package_format"]:
            errs["package_format"] = "Package format cannot be altered on a compliance-locked package."
        if self.storage_volume_id != orig["storage_volume_id"]:
            errs["storage_volume"] = "Storage volume cannot be altered on a compliance-locked package."
        if (self.storage_location or "") != (orig["storage_location"] or ""):
            errs["storage_location"] = "Storage location cannot be altered on a compliance-locked package."
        if self.archive_size_bytes != orig["archive_size_bytes"]:
            errs["archive_size_bytes"] = "Archive size cannot be altered on a compliance-locked package."
        if self.anchor_method != orig["anchor_method"]:
            errs["anchor_method"] = "Anchor method cannot be altered on a compliance-locked package."
        if (self.anchor_reference or "") != (orig["anchor_reference"] or ""):
            errs["anchor_reference"] = "Anchor reference cannot be altered on a compliance-locked package."
        if self.oais_status in ("expired", "destroyed"):
            errs["oais_status"] = "Compliance-locked packages cannot be marked expired or destroyed."
        return errs

    def clean(self):
        super().clean()
        errors = {}
        if self.archive_size_bytes is not None and self.archive_size_bytes < 0:
            errors["archive_size_bytes"] = "Archive size cannot be negative."
        if self.tenant_id:
            for field_name in (
                "document",
                "version",
                "policy",
                "storage_volume",
                "original_folder",
                "record_declaration",
                "core_data_archive",
                "encryption_key",
            ):
                related = getattr(self, field_name, None)
                if related is not None and getattr(related, "tenant_id", None) != self.tenant_id:
                    errors[field_name] = "Selected record belongs to another workspace."
        if self.version_id and self.document_id and self.version.document_id != self.document_id:
            errors["version"] = "Selected version does not belong to the chosen document."
        if (
            self.record_declaration_id
            and self.document_id
            and self.record_declaration.document_id != self.document_id
        ):
            errors["record_declaration"] = "Selected record declaration does not belong to the chosen document."
        self._check_compliance_immutability(errors)
        if self.oais_status in ("expired", "destroyed") and self.is_under_legal_hold:
            errors["oais_status"] = "Package cannot be marked expired or destroyed while its document is under an active legal hold."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        check_protected = update_fields is None or bool(self._COMPLIANCE_PROTECTED_FIELDS.intersection(update_fields))
        if self.pk and check_protected:
            lock_errors = self._check_compliance_immutability({})
            if lock_errors:
                raise ValidationError(lock_errors)
        if check_protected and self.oais_status in ("expired", "destroyed") and self.is_under_legal_hold:
            raise ValidationError(
                {"oais_status": "Package cannot be marked expired or destroyed while its document is under an active legal hold."}
            )
        if (
            (update_fields is None or "expected_checksum" in update_fields)
            and not self.expected_checksum
            and self.version_id
            and self.checksum_algorithm == "sha256"
        ):
            if self.version.file_hash:
                self.expected_checksum = self.version.file_hash.strip().lower()
        if (
            (update_fields is None or "audit_chain_hash_ref" in update_fields)
            and not self.audit_chain_hash_ref
            and self.document_id
            and self.tenant_id
        ):
            latest_hash = (
                DocumentAuditTrail.objects.filter(
                    tenant_id=self.tenant_id,
                    document_id=self.document_id,
                )
                .order_by("-event_timestamp", "-pk")
                .values_list("chain_hash", flat=True)
                .first()
            )
            if latest_hash:
                self.audit_chain_hash_ref = latest_hash
        if update_fields is None or {"vault_lock_state", "worm_mode", "is_worm_locked"}.intersection(update_fields):
            self.is_worm_locked = self.vault_lock_state == "locked_immutable" and self.worm_mode != "none"
        if update_fields is None or {"oais_status", "archived_at"}.intersection(update_fields):
            if self.oais_status == "preserved_aip" and not self.archived_at:
                self.archived_at = timezone.now()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.is_compliance_locked:
            raise ValidationError("Compliance-locked archival packages cannot be deleted.")
        if self.is_under_legal_hold:
            raise ValidationError("Archival packages under an active legal hold cannot be deleted.")
        return super().delete(*args, **kwargs)

    def append_premis_event(self, event_type, outcome, detail, actor_name=""):
        events = list(self.premis_events_json or [])
        events.append(
            {
                "event_type": event_type,
                "outcome": outcome,
                "detail": detail,
                "actor": actor_name,
                "timestamp": timezone.now().isoformat(),
            }
        )
        self.premis_events_json = events

    def compute_merkle_root(self):
        payload = {
            "number": self.number,
            "document_id": self.document_id,
            "version_id": self.version_id,
            "checksum_algorithm": self.checksum_algorithm,
            "expected_checksum": self.expected_checksum,
            "worm_mode": self.worm_mode,
            "worm_retain_until": self.worm_retain_until.isoformat() if self.worm_retain_until else None,
            "audit_chain_hash_ref": self.audit_chain_hash_ref,
            "bag_manifest_json": self.bag_manifest_json or {},
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def verify_fixity(self, actor=None):
        """Compute live fixity hash only when DocumentVersion.file is physically readable.

        Never marks fixity_status='valid' unless actual file bytes were read and matched.
        """
        actor_name = ""
        if actor is not None:
            actor_name = actor.get_full_name() or actor.username

        now = timezone.now()
        self.last_fixity_check_at = now
        self.fixity_check_count = (self.fixity_check_count or 0) + 1

        algo_name = self.HASHLIB_MAP.get(self.checksum_algorithm)
        if not algo_name or not self.expected_checksum or not self.version_id or not self.version.file:
            self.last_computed_checksum = ""
            self.fixity_status = "unverified"
            self.append_premis_event(
                "fixity_check",
                "unverified",
                "No readable bitstream file or expected checksum available for live verification.",
                actor_name=actor_name,
            )
            self.save(
                update_fields=[
                    "last_computed_checksum",
                    "fixity_status",
                    "last_fixity_check_at",
                    "fixity_check_count",
                    "premis_events_json",
                    "updated_at",
                ]
            )
            return self.fixity_status

        try:
            hasher = hashlib.new(algo_name)
            with self.version.file.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    hasher.update(chunk)
            computed = hasher.hexdigest().lower()
        except (FileNotFoundError, OSError, ValueError) as exc:
            self.last_computed_checksum = ""
            self.fixity_status = "error"
            self.append_premis_event(
                "fixity_check",
                "error",
                f"Failed to read bitstream file: {exc}",
                actor_name=actor_name,
            )
        else:
            self.last_computed_checksum = computed
            if computed == self.expected_checksum.strip().lower():
                self.fixity_status = "valid"
                outcome_detail = f"Live {self.checksum_algorithm} digest matched expected checksum."
            else:
                self.fixity_status = "mismatch"
                outcome_detail = f"Checksum mismatch: expected {self.expected_checksum[:16]}..., got {computed[:16]}..."
            self.append_premis_event(
                "fixity_check",
                self.fixity_status,
                outcome_detail,
                actor_name=actor_name,
            )

        self.save(
            update_fields=[
                "last_computed_checksum",
                "fixity_status",
                "last_fixity_check_at",
                "fixity_check_count",
                "premis_events_json",
                "updated_at",
            ]
        )
        return self.fixity_status

    def advance_vault_lock(self, user):
        """Two-step Glacier-style vault lock: unlocked -> lock_in_progress -> locked_immutable."""
        if self.worm_mode == "none":
            raise ValidationError("Select governance or compliance WORM mode before locking the vault.")
        actor_name = (user.get_full_name() or user.username) if user is not None else ""
        if self.vault_lock_state == "unlocked":
            self.vault_lock_state = "lock_in_progress"
            self.append_premis_event(
                "vault_lock_initiated",
                "pending",
                f"Initiated two-step WORM vault lock ({self.worm_mode}).",
                actor_name=actor_name,
            )
        elif self.vault_lock_state == "lock_in_progress":
            if self.worm_mode == "compliance":
                if not self.worm_retain_until or self.worm_retain_until < timezone.localdate():
                    raise ValidationError(
                        "Compliance vault lock requires a WORM retention date on or after today."
                    )
                if not (self.expected_checksum or "").strip():
                    raise ValidationError(
                        "Compliance vault lock requires a non-empty expected checksum before finalizing."
                    )
            self.vault_lock_state = "locked_immutable"
            self.vault_locked_at = timezone.now()
            self.vault_locked_by = user
            self.is_worm_locked = True
            self.append_premis_event(
                "vault_lock_completed",
                "locked",
                f"Vault lock finalized ({self.worm_mode}, retain until {self.worm_retain_until or 'unspecified'}).",
                actor_name=actor_name,
            )
        else:
            raise ValidationError("Vault lock is already immutable.")
        self.save()
        return self.vault_lock_state
