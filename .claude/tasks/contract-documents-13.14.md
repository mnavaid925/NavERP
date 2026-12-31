# Contract — documents 13.14 Document Archival & Long-Term Preservation

App: `apps/documents` (existing, 53 pre-existing / 57 total models after 13.14, latest migration `0027_mobiledevice_mobilecapturejob_mobileapprovalaction_and_more.py` pre-13.14) · `BASE`: `d6d750b0a5326bbd16f291ab867534cbfb3f4036`
Do **NOT** modify `config/settings.py` or `config/urls.py`.

## Scope & `LIVE_LINKS["13.14"]` (5 exact `NavERP.md` bullets → 5 distinct pages + 2 extra leaves)
- `Archive Policies & Automation` → `documents:archive_policy_list`
- `Format Migration & Normalization` → `documents:format_migration_job_list`
- `Digital Preservation Standards` → `documents:archival_package_list`
- `WORM Storage & Tamper-Proofing` → `documents:archival_worm_vault`
- `Retrieval & Rehydration` → `documents:archive_retrieval_request_list`
- Extra live leaves:
  - `Archived Document Search` → `documents:archival_search`
  - `Preservation Health Dashboard` → `documents:archival_dashboard`

## Shared Additive Edit — `DocumentAuditTrail` (`apps/documents/models/AuditReporting/DocumentAuditTrails.py`)
Append to `ACTION_TYPE_CHOICES` (all ≤ 22 chars; field `max_length=40`):
- `("archived", "Document Archived")`
- `("fixity_verified", "Fixity Check Verified")`
- `("fixity_mismatch", "Fixity Check Mismatch")`
- `("worm_locked", "WORM Vault Locked")`
- `("format_migrated", "Format Migrated / Normalized")`
- `("rehydration_requested", "Archive Rehydration Requested")`
- `("archive_access_granted", "Temporary Archive Access Granted")`

Append to `ACTION_TYPE_CSS` (colour-named `theme.css` classes only, L33):
- `"archived": "badge-slate"`
- `"fixity_verified": "badge-green"`
- `"fixity_mismatch": "badge-red"`
- `"worm_locked": "badge-info"`
- `"format_migrated": "badge-info"`
- `"rehydration_requested": "badge-amber"`
- `"archive_access_granted": "badge-amber"`

## Models (`apps/documents/models/ArchivalPreservation/`, all inherit `TenantNumbered`)

Verified spine & sibling FKs: `core.Tenant`, `core.OrgUnit`, `core.Party`, `core.DataArchive`, `core.RestoreRecord`, `tenants.EncryptionKey`, `documents.Document`, `documents.DocumentVersion`, `documents.DocumentFolder`, `documents.StorageVolume` (field `tier`, no `is_read_only`), `documents.RetentionSchedule`, `documents.RecordDeclaration`, `documents.DocumentProcessDefinition`, `AUTH_USER_MODEL`.

### 1. `ArchivePolicy` [`DARC-`] — `ArchivePolicies.py`
- `name` CharField(200)
- `code` CharField(50) — uppercased & stripped in `clean()`/`save()`; unique per tenant
- `description` TextField(blank=True)
- `trigger_type` CharField(32) — `TRIGGER_TYPE_CHOICES`: `age_created`, `age_modified`, `age_published`, `event_superseded`, `event_cutoff`, `event_workflow_completed`, `event_contract_closed`, `manual` (default `age_modified`)
- `age_threshold_days` PositiveIntegerField(null=True, blank=True) — required > 0 when `trigger_type.startswith("age_")`
- `target_folder` FK(`documents.DocumentFolder`, SET_NULL, null=True, blank=True, related_name=`archive_policies`)
- `target_document_type` CharField(40) — `TARGET_DOCUMENT_TYPE_CHOICES`: `("all", "All Document Types") + Document.DOCUMENT_TYPE_CHOICES` (default `"all"`)
- `min_classification` CharField(20) — `MIN_CLASSIFICATION_CHOICES`: `public`, `internal`, `confidential`, `restricted` (default `"internal"`)
- `retention_schedule` FK(`documents.RetentionSchedule`, SET_NULL, null=True, blank=True, related_name=`archive_policies`)
- `target_volume` FK(`documents.StorageVolume`, SET_NULL, null=True, blank=True, related_name=`archive_policies`)
- `workflow_definition` FK(`documents.DocumentProcessDefinition`, SET_NULL, null=True, blank=True, related_name=`archive_policies`)
- `department` FK(`core.OrgUnit`, SET_NULL, null=True, blank=True, related_name=`dms_archive_policies`)
- `default_target_format` CharField(25) — `TARGET_FORMAT_CHOICES`: `original`, `pdf_a_1b`, `pdf_a_2b`, `pdf_a_3b`, `tiff_uncompressed`, `xml_utf8` (default `"pdf_a_2b"`)
- `default_package_format` CharField(20) — `PACKAGE_FORMAT_CHOICES`: `bagit`, `mets_premis`, `zip_manifest`, `native_flat` (default `"bagit"`)
- `default_worm_mode` CharField(16) — `WORM_MODE_CHOICES`: `none`, `governance`, `compliance` (default `"governance"`)
- `default_worm_retention_years` PositiveIntegerField(default=7)
- `auto_normalize_on_archive` BooleanField(default=True)
- `auto_anchor_on_archive` BooleanField(default=False)
- `requires_approval` BooleanField(default=False)
- `default_rehydration_tier` CharField(20) — `REHYDRATION_TIER_CHOICES`: `instant`, `expedited`, `standard`, `high_priority`, `bulk` (default `"standard"`)
- `cooldown_days` PositiveIntegerField(default=120)
- `fixity_check_interval_days` PositiveIntegerField(default=90)
- `is_active` BooleanField(default=True, db_index=True)
- `priority` PositiveIntegerField(default=100)
- `owner` FK(`settings.AUTH_USER_MODEL`, PROTECT, related_name=`owned_archive_policies`)
- `notes` TextField(blank=True)
- Badges: `TRIGGER_TYPE_CSS`, `WORM_MODE_CSS`, `status_badge` (`is_active` -> `badge-green` / `badge-muted`), `worm_mode_badge`, `trigger_type_badge`.
- Meta ordering: `["priority", "code"]`; Constraints: `doc_darc_ten_num_uniq`, `doc_darc_tnt_code_uniq`; Indexes: `doc_darc_tnt_trg_idx`, `doc_darc_tnt_act_idx`, `doc_darc_tnt_vol_idx`.
- `clean()`: uppercase `code`, validate `age_threshold_days` for age triggers, cross-tenant FK validation for all non-null FKs.
- Helper: `get_eligible_documents()` — tenant-scoped `Document` queryset matching `target_document_type`, `min_classification` (at or above rank), `trigger_type` / `age_threshold_days` (annotates `has_active_hold` without shadowing a `@property`), excluding already `archived` docs for preview summary clarity (returns dict or queryset + counts).

### 2. `ArchivalPackage` [`DAIP-`] — `ArchivalPackages.py`
- `title` CharField(255)
- `document` FK(`documents.Document`, PROTECT, related_name=`archival_packages`)
- `version` FK(`documents.DocumentVersion`, SET_NULL, null=True, blank=True, related_name=`archival_packages`)
- `policy` FK(`documents.ArchivePolicy`, SET_NULL, null=True, blank=True, related_name=`archival_packages`)
- `storage_volume` FK(`documents.StorageVolume`, SET_NULL, null=True, blank=True, related_name=`archival_packages`)
- `original_folder` FK(`documents.DocumentFolder`, SET_NULL, null=True, blank=True, related_name=`archived_packages`)
- `record_declaration` FK(`documents.RecordDeclaration`, SET_NULL, null=True, blank=True, related_name=`archival_packages`)
- `core_data_archive` FK(`core.DataArchive`, SET_NULL, null=True, blank=True, related_name=`dms_archival_packages`)
- `encryption_key` FK(`tenants.EncryptionKey`, SET_NULL, null=True, blank=True, related_name=`dms_archival_packages`)
- `package_type` CharField(8) — `PACKAGE_TYPE_CHOICES`: `sip`, `aip`, `dip` (default `"aip"`)
- `package_format` CharField(20) — `PACKAGE_FORMAT_CHOICES`: `bagit`, `mets_premis`, `zip_manifest`, `native_flat` (default `"bagit"`)
- `oais_status` CharField(24) — `OAIS_STATUS_CHOICES`: `ingesting_sip`, `validating`, `preserved_aip`, `rehydrating`, `disseminated_dip`, `quarantined`, `expired`, `destroyed` (default `"ingesting_sip"`)
- `storage_location` CharField(255, blank=True)
- `archive_size_bytes` BigIntegerField(null=True, blank=True) — **NULL != 0**
- `detected_mime_type` CharField(100, blank=True)
- `pronom_puid` CharField(32, blank=True)
- `preservation_format` CharField(25) — `PRESERVATION_FORMAT_CHOICES`: `original`, `pdf_a_1b`, `pdf_a_2b`, `pdf_a_3b`, `tiff_uncompressed`, `xml_utf8`, `csv_utf8`, `other` (default `"original"`)
- `format_risk_level` CharField(16) — `FORMAT_RISK_CHOICES`: `low`, `moderate`, `high`, `obsolete` (default `"low"`)
- `checksum_algorithm` CharField(16) — `CHECKSUM_ALGORITHM_CHOICES`: `sha256`, `sha512`, `sha3_256`, `md5_legacy` (default `"sha256"`)
- `expected_checksum` CharField(128, blank=True)
- `last_computed_checksum` CharField(128, blank=True)
- `fixity_status` CharField(16) — `FIXITY_STATUS_CHOICES`: `unverified`, `valid`, `mismatch`, `error` (default `"unverified"`)
- `last_fixity_check_at` DateTimeField(null=True, blank=True)
- `fixity_check_count` PositiveIntegerField(default=0)
- `worm_mode` CharField(16) — `WORM_MODE_CHOICES`: `none`, `governance`, `compliance` (default `"none"`)
- `worm_retain_until` DateField(null=True, blank=True)
- `vault_lock_state` CharField(24) — `VAULT_LOCK_STATE_CHOICES`: `unlocked`, `lock_in_progress`, `locked_immutable` (default `"unlocked"`)
- `vault_locked_at` DateTimeField(null=True, blank=True)
- `vault_locked_by` FK(`settings.AUTH_USER_MODEL`, SET_NULL, null=True, blank=True, related_name=`locked_archival_packages`)
- `is_worm_locked` BooleanField(default=False, db_index=True)
- `anchor_method` CharField(28) — `ANCHOR_METHOD_CHOICES`: `none`, `rfc_3161_tsa`, `opentimestamps_btc`, `ksi_hash_tree`, `evm_merkle_anchor`, `internal_chain_hash` (default `"none"`)
- `anchor_status` CharField(28) — `ANCHOR_STATUS_CHOICES`: `not_anchored`, `pending_confirmation`, `anchored`, `verification_failed` (default `"not_anchored"`)
- `anchor_reference` CharField(255, blank=True)
- `anchor_merkle_root` CharField(128, blank=True)
- `anchored_at` DateTimeField(null=True, blank=True)
- `anchor_proof_json` JSONField(default=dict, blank=True)
- `premis_events_json` JSONField(default=list, blank=True)
- `premis_agents_json` JSONField(default=list, blank=True)
- `premis_rights_json` JSONField(default=dict, blank=True)
- `bag_manifest_json` JSONField(default=dict, blank=True)
- `audit_chain_hash_ref` CharField(64, blank=True)
- `archived_by` FK(`settings.AUTH_USER_MODEL`, PROTECT, related_name=`archived_packages`)
- `archived_at` DateTimeField(null=True, blank=True)
- `expires_at` DateField(null=True, blank=True)
- `notes` TextField(blank=True)
- Badges: `oais_status_badge`, `fixity_status_badge`, `format_risk_badge`, `worm_mode_badge`, `vault_lock_badge`, `anchor_status_badge`, `package_type_badge`.
- Properties: `is_under_legal_hold` (live check on `self.document.legal_holds.filter(is_active=True).exists()` — NEVER shadow with `.annotate()`!), `display_size` (returns `"—"` if `archive_size_bytes is None`), `is_compliance_locked` (`worm_mode == "compliance" and vault_lock_state == "locked_immutable"`).
- Methods: `verify_fixity(actor=None)` (hashes actual readable `self.version.file` bytes only; never fakes `"valid"` when missing/unreadable), `compute_merkle_root()` (deterministic SHA-256 over `number`, `expected_checksum`, `audit_chain_hash_ref`, sorted `bag_manifest_json`), `append_premis_event(event_type, outcome, detail, actor_name="")`, `advance_vault_lock(user)` (two-step: `unlocked` → `lock_in_progress` → `locked_immutable`).
- Guardrails in `clean()`/`save()`/`delete()`: cross-tenant FKs, `version.document_id == document_id`, `record_declaration.document_id == document_id`, auto-snapshot `expected_checksum` from `version.file_hash` when blank and `checksum_algorithm == "sha256"`, auto-snapshot latest `audit_chain_hash_ref`, block changing `document_id` while original doc is under hold or linked jobs/requests exist, freeze all integrity/identity fields (`document_id`, `version_id`, `checksum_algorithm`, `expected_checksum` even if blank, `package_type`, `package_format`, `storage_volume_id`, `storage_location`, `archive_size_bytes`, `anchor_method`, `anchor_reference`, `oais_status` not in `expired`/`destroyed`) once `is_compliance_locked`, block `oais_status in ("expired", "destroyed")` while `is_under_legal_hold` in both `clean()` and `save()`, block deleting once `is_compliance_locked` or `is_under_legal_hold`.
- Meta ordering: `["-created_at"]`; Constraints: `doc_daip_ten_num_uniq`; Indexes: `doc_daip_tnt_oais_idx`, `doc_daip_tnt_fix_idx`, `doc_daip_tnt_worm_idx`, `doc_daip_tnt_risk_idx`, `doc_daip_tnt_anch_idx`, `doc_daip_tnt_doc_idx`, `doc_daip_tnt_at_idx`.

### 3. `FormatMigrationJob` [`DMIG-`] — `FormatMigrationJobs.py`
- `document` FK(`documents.Document`, PROTECT, related_name=`format_migration_jobs`)
- `source_version` FK(`documents.DocumentVersion`, PROTECT, related_name=`migration_jobs_as_source`)
- `target_version` FK(`documents.DocumentVersion`, SET_NULL, null=True, blank=True, related_name=`migration_jobs_as_target`)
- `archival_package` FK(`documents.ArchivalPackage`, SET_NULL, null=True, blank=True, related_name=`migration_jobs`)
- `policy` FK(`documents.ArchivePolicy`, SET_NULL, null=True, blank=True, related_name=`migration_jobs`)
- `migration_type` CharField(32) — `MIGRATION_TYPE_CHOICES`: `normalization_ingest`, `obsolescence_migration`, `pdf_a_conversion`, `pdf_a_validation`, `access_derivative` (default `"pdf_a_conversion"`)
- `job_status` CharField(32) — `JOB_STATUS_CHOICES`: `queued`, `running`, `completed`, `completed_with_warnings`, `failed`, `cancelled` (default `"queued"`)
- `source_format` CharField(60, blank=True)
- `source_pronom_puid` CharField(32, blank=True)
- `source_checksum_snapshot` CharField(128, blank=True)
- `target_format` CharField(25) — `TARGET_FORMAT_CHOICES`: `pdf_a_1b`, `pdf_a_2b`, `pdf_a_3b`, `pdf_ua`, `tiff_uncompressed`, `xml_utf8`, `csv_utf8`, `png`, `flac`, `mkv_ffv1` (default `"pdf_a_2b"`)
- `target_pronom_puid` CharField(32, blank=True)
- `target_checksum_snapshot` CharField(128, blank=True)
- `keep_original_bitstream` BooleanField(default=True)
- `conversion_engine` CharField(28) — `CONVERSION_ENGINE_CHOICES`: `manual_upload`, `verapdf_validator`, `libreoffice_headless`, `ghostscript`, `ffmpeg`, `imagemagick`, `external_service` (default `"manual_upload"`)
- `engine_version` CharField(60, blank=True)
- `validation_status` CharField(28) — `VALIDATION_STATUS_CHOICES`: `not_validated`, `passed`, `passed_with_warnings`, `failed` (default `"not_validated"`)
- `validation_profile` CharField(120, blank=True)
- `validation_report_json` JSONField(default=dict, blank=True)
- `premis_event_recorded` BooleanField(default=False)
- `requested_by` FK(`settings.AUTH_USER_MODEL`, PROTECT, related_name=`requested_format_migrations`)
- `started_at` DateTimeField(null=True, blank=True)
- `completed_at` DateTimeField(null=True, blank=True)
- `error_message` TextField(blank=True)
- `notes` TextField(blank=True)
- Badges: `job_status_badge`, `validation_status_badge`, `migration_type_badge`.
- Guardrails: cross-tenant FKs, `source_version.document_id == document_id`, `target_version.document_id == document_id` (if set), `target_version_id != source_version_id` (if set), `archival_package.document_id == document_id` (if set), auto-snapshot `source_checksum_snapshot`/`target_checksum_snapshot` from `DocumentVersion.file_hash` when blank.
- Meta ordering: `["-created_at"]`; Constraints: `doc_dmig_ten_num_uniq`; Indexes: `doc_dmig_tnt_sts_idx`, `doc_dmig_tnt_pkg_idx`, `doc_dmig_tnt_val_idx`, `doc_dmig_tnt_doc_idx`.

### 4. `ArchiveRetrievalRequest` [`DRHY-`] — `ArchiveRetrievalRequests.py`
- `title` CharField(255)
- `archival_package` FK(`documents.ArchivalPackage`, PROTECT, related_name=`retrieval_requests`)
- `document` FK(`documents.Document`, PROTECT, related_name=`archive_retrieval_requests`)
- `request_type` CharField(32) — `REQUEST_TYPE_CHOICES`: `search_preview`, `temporary_rehydration`, `permanent_unarchive`, `dip_export`, `external_access_grant` (default `"temporary_rehydration"`)
- `retrieval_tier` CharField(20) — `RETRIEVAL_TIER_CHOICES`: `instant`, `expedited`, `standard`, `high_priority`, `bulk` (default `"standard"`)
- `estimated_sla_hours` DecimalField(max_digits=6, decimal_places=2, null=True, blank=True) — **NULL != 0**, validate finite & >= 0 & < 10000 (L35)
- `status` CharField(24) — `STATUS_CHOICES`: `requested`, `pending_approval`, `approved`, `rehydrating`, `ready`, `expired`, `rejected`, `cancelled`, `revoked` (default `"requested"`)
- `target_volume` FK(`documents.StorageVolume`, SET_NULL, null=True, blank=True, related_name=`retrieval_requests`)
- `business_justification` TextField()
- `access_duration_hours` PositiveIntegerField(default=72) — validate >= 1
- `requested_by` FK(`settings.AUTH_USER_MODEL`, PROTECT, related_name=`requested_archive_retrievals`)
- `requested_at` DateTimeField(default=timezone.now)
- `approved_by` FK(`settings.AUTH_USER_MODEL`, SET_NULL, null=True, blank=True, related_name=`approved_archive_retrievals`)
- `approved_at` DateTimeField(null=True, blank=True)
- `rehydrated_at` DateTimeField(null=True, blank=True)
- `ready_at` DateTimeField(null=True, blank=True)
- `re_archive_due_at` DateTimeField(null=True, blank=True)
- `cooldown_until` DateTimeField(null=True, blank=True)
- `rejection_reason` TextField(blank=True)
- `legal_hold_checked` BooleanField(default=False)
- `recipient_party` FK(`core.Party`, SET_NULL, null=True, blank=True, related_name=`dms_archive_retrieval_requests`)
- `recipient_name` CharField(150, blank=True)
- `recipient_email` EmailField(blank=True)
- `access_token` CharField(64, blank=True) — unique (`doc_drhy_tok_uniq` when non-blank? Better: always generated as `secrets.token_urlsafe(32)` in `save()` with 5-attempt collision check raising `IntegrityError` per L62, `unique=True` via constraint `doc_drhy_tok_uniq`)
- `passcode_hash` CharField(128, blank=True) — `make_password` only, never plaintext
- `grant_expires_at` DateTimeField(null=True, blank=True)
- `allow_download` BooleanField(default=False)
- `max_downloads` PositiveIntegerField(default=5) — validate >= 1
- `download_count` PositiveIntegerField(default=0)
- `last_accessed_at` DateTimeField(null=True, blank=True)
- `is_grant_active` BooleanField(default=False)
- `revoked_by` FK(`settings.AUTH_USER_MODEL`, SET_NULL, null=True, blank=True, related_name=`revoked_archive_retrievals`)
- `revoked_at` DateTimeField(null=True, blank=True)
- `core_restore_record` FK(`core.RestoreRecord`, SET_NULL, null=True, blank=True, related_name=`dms_archive_retrieval_requests`)
- `notes` TextField(blank=True)
- Badges: `status_badge`, `retrieval_tier_badge`, `request_type_badge`.
- Properties: `is_grant_expired`, `is_grant_exhausted`, `is_grant_usable`, `display_sla_hours` (`"—"` when `None`).
- Methods: `set_passcode(raw)` (hashes with `make_password`), `check_passcode(raw)` (constant-time `check_password`), `issue_grant(raw_passcode, duration_hours=None, max_downloads=None, allow_download=None)` (rotates `access_token`, hashes passcode, sets expiry & active), `revoke_grant(user)`, `mark_ready(now=None)` (sets `rehydrated_at`, `ready_at`, `re_archive_due_at`, `cooldown_until` from `archival_package.policy.cooldown_days` or default `120`).
- Meta ordering: `["-requested_at"]`; Constraints: `doc_drhy_ten_num_uniq`, `doc_drhy_tok_uniq`; Indexes: `doc_drhy_tnt_sts_idx`, `doc_drhy_tnt_pkg_idx`, `doc_drhy_tnt_tier_idx`, `doc_drhy_tnt_due_idx`.

## Forms (`apps/documents/forms/ArchivalPreservation/`, all inherit `TenantUniqueMixin, TenantModelForm`)

1. `ArchivePolicyForm`:
   - `Meta.fields`: `name`, `code`, `description`, `trigger_type`, `age_threshold_days`, `target_folder`, `target_document_type`, `min_classification`, `retention_schedule`, `target_volume`, `workflow_definition`, `department`, `default_target_format`, `default_package_format`, `default_worm_mode`, `default_worm_retention_years`, `auto_normalize_on_archive`, `auto_anchor_on_archive`, `requires_approval`, `default_rehydration_tier`, `cooldown_days`, `fixity_check_interval_days`, `is_active`, `priority`, `notes`.
   - Excludes: `tenant`, `number`, `owner`, `created_at`, `updated_at`.
   - Tenant-scoped FK querysets + `reject_foreign`.
2. `ArchivalPackageForm`:
   - `Meta.fields`: `title`, `document`, `version`, `policy`, `storage_volume`, `original_folder`, `record_declaration`, `core_data_archive`, `encryption_key`, `package_type`, `package_format`, `storage_location`, `archive_size_bytes`, `detected_mime_type`, `pronom_puid`, `preservation_format`, `format_risk_level`, `checksum_algorithm`, `expected_checksum`, `worm_mode`, `worm_retain_until`, `expires_at`, `notes`.
   - Excludes (L20, L22): `tenant`, `number`, `oais_status`, `last_computed_checksum`, `fixity_status`, `last_fixity_check_at`, `fixity_check_count`, `vault_lock_state`, `vault_locked_at`, `vault_locked_by`, `is_worm_locked`, `anchor_method`, `anchor_reference`, `anchor_status`, `anchored_at`, `anchor_proof_json`, `anchor_merkle_root`, `premis_events_json`, `premis_agents_json`, `premis_rights_json`, `bag_manifest_json`, `audit_chain_hash_ref`, `archived_by`, `archived_at`, `created_at`, `updated_at`.
   - Tenant-scoped FK querysets + `reject_foreign` (note: `encryption_key` is tenant-scoped via `tenants.EncryptionKey.objects.filter(tenant=tenant)`).
   - `clean()`: validates `version.document_id == document_id`, `record_declaration.document_id == document_id`, blocks `md5_legacy` on new `compliance` packages; compliance-lock immutability is enforced in `ArchivalPackage.clean()` / `save()` (not duplicated solely in form).
3. `FormatMigrationJobForm`:
   - `Meta.fields`: `document`, `source_version`, `target_version`, `archival_package`, `policy`, `migration_type`, `source_format`, `source_pronom_puid`, `target_format`, `target_pronom_puid`, `keep_original_bitstream`, `conversion_engine`, `engine_version`, `validation_status`, `validation_profile`, `validation_report_json`, `notes`.
   - Excludes (L22): `tenant`, `number`, `job_status`, `source_checksum_snapshot`, `target_checksum_snapshot`, `premis_event_recorded`, `requested_by`, `started_at`, `completed_at`, `error_message`, `created_at`, `updated_at`.
   - Tenant-scoped FK querysets + `reject_foreign`.
4. `ArchiveRetrievalRequestForm`:
   - `Meta.fields`: `title`, `archival_package`, `document`, `request_type`, `retrieval_tier`, `estimated_sla_hours`, `target_volume`, `business_justification`, `access_duration_hours`, `recipient_party`, `recipient_name`, `recipient_email`, `allow_download`, `max_downloads`, `core_restore_record`, `notes`.
   - Excludes (L20, L22): `tenant`, `number`, `status`, `requested_by`, `requested_at`, `approved_by`, `approved_at`, `rehydrated_at`, `ready_at`, `re_archive_due_at`, `cooldown_until`, `rejection_reason`, `legal_hold_checked`, `access_token`, `passcode_hash`, `grant_expires_at`, `download_count`, `last_accessed_at`, `is_grant_active`, `revoked_by`, `revoked_at`, `created_at`, `updated_at`.
   - Tenant-scoped FK querysets + `reject_foreign`.
5. `ArchiveGrantIssueForm` (plain `forms.Form`, write-only passcode, never bound on edit!):
   - `grant_passcode` CharField(min_length=12, max_length=64, required=False, widget=PasswordInput) — if blank, view generates a secure random passcode via `secrets.token_urlsafe(12)`.
   - `duration_hours` IntegerField(min_value=1, max_value=720, required=False)
   - `max_downloads` IntegerField(min_value=1, max_value=100, required=False)
   - `allow_download` BooleanField(required=False)

## URLs (`apps/documents/urls/ArchivalPreservation/`, literal routes BEFORE `<int:pk>/`)
- `ArchivePolicies.py`:
  - `archival/policies/` → `archive_policy_list`
  - `archival/policies/create/` → `archive_policy_create`
  - `archival/policies/<int:pk>/` → `archive_policy_detail`
  - `archival/policies/<int:pk>/edit/` → `archive_policy_edit`
  - `archival/policies/<int:pk>/delete/` → `archive_policy_delete`
  - `archival/policies/<int:pk>/preview/` → `archive_policy_preview`
- `ArchivalPackages.py`:
  - `archival/packages/` → `archival_package_list`
  - `archival/packages/create/` → `archival_package_create`
  - `archival/packages/<int:pk>/` → `archival_package_detail`
  - `archival/packages/<int:pk>/edit/` → `archival_package_edit`
  - `archival/packages/<int:pk>/delete/` → `archival_package_delete`
  - `archival/packages/<int:pk>/verify-fixity/` → `archival_package_verify_fixity`
  - `archival/packages/<int:pk>/vault-lock/` → `archival_package_advance_vault_lock`
  - `archival/packages/<int:pk>/anchor/` → `archival_package_anchor`
  - `archival/packages/<int:pk>/export-manifest/` → `archival_package_export_manifest`
- `FormatMigrationJobs.py`:
  - `archival/migrations/` → `format_migration_job_list`
  - `archival/migrations/create/` → `format_migration_job_create`
  - `archival/migrations/<int:pk>/` → `format_migration_job_detail`
  - `archival/migrations/<int:pk>/edit/` → `format_migration_job_edit`
  - `archival/migrations/<int:pk>/delete/` → `format_migration_job_delete`
  - `archival/migrations/<int:pk>/complete/` → `format_migration_job_complete`
  - `archival/migrations/<int:pk>/cancel/` → `format_migration_job_cancel`
- `ArchiveRetrievalRequests.py`:
  - `archival/retrievals/` → `archive_retrieval_request_list`
  - `archival/retrievals/create/` → `archive_retrieval_request_create`
  - `archival/retrievals/grant/<str:token>/` → `archive_retrieval_request_grant_view` (literal `grant/` prefix — NOT a first-component converter!)
  - `archival/retrievals/<int:pk>/` → `archive_retrieval_request_detail`
  - `archival/retrievals/<int:pk>/edit/` → `archive_retrieval_request_edit`
  - `archival/retrievals/<int:pk>/delete/` → `archive_retrieval_request_delete`
  - `archival/retrievals/<int:pk>/approve/` → `archive_retrieval_request_approve`
  - `archival/retrievals/<int:pk>/reject/` → `archive_retrieval_request_reject`
  - `archival/retrievals/<int:pk>/mark-ready/` → `archive_retrieval_request_mark_ready`
  - `archival/retrievals/<int:pk>/issue-grant/` → `archive_retrieval_request_issue_grant`
  - `archival/retrievals/<int:pk>/revoke-grant/` → `archive_retrieval_request_revoke_grant`
- `ArchivalCockpit.py`:
  - `archival/worm-vault/` → `archival_worm_vault`
  - `archival/search/` → `archival_search`
  - `archival/dashboard/` → `archival_dashboard`

## View Context Keys (PINNED — L7, L8)

- `archive_policy_list`: `policies`, `page_obj`, `total_count`, `active_count`, `age_trigger_count`, `worm_compliance_count`, `trigger_type_choices`, `worm_mode_choices`, `volumes`, `q`, `trigger_type`, `worm_mode`, `is_active`, `volume`
- `archive_policy_detail`: `policy`, `packages`, `migration_jobs`, `eligible_preview_count`
- `archive_policy_create` / `archive_policy_edit`: `form`, `policy` (edit only), `is_edit`
- `archive_policy_preview`: `policy`, `eligible_docs`, `total_eligible`, `on_hold_count`, `page_obj`
- `archival_package_list`: `packages`, `page_obj`, `total_count`, `preserved_count`, `worm_locked_count`, `fixity_mismatch_count`, `obsolete_risk_count`, `oais_status_choices`, `fixity_status_choices`, `worm_mode_choices`, `format_risk_choices`, `package_type_choices`, `volumes`, `policies`, `q`, `oais_status`, `fixity_status`, `worm_mode`, `format_risk`, `package_type`, `volume`, `policy`
- `archival_package_detail`: `package`, `migration_jobs`, `retrieval_requests`, `active_legal_holds`, `can_advance_vault_lock`, `can_delete`, `can_anchor`, `bag_manifest_pretty`, `premis_agents_pretty`, `premis_rights_pretty`, `anchor_method_choices`
- `archival_package_create` / `archival_package_edit`: `form`, `package` (edit only), `is_edit`
- `format_migration_job_list`: `jobs`, `page_obj`, `total_count`, `queued_count`, `completed_count`, `validation_failed_count`, `warning_count`, `job_status_choices`, `migration_type_choices`, `validation_status_choices`, `target_format_choices`, `q`, `job_status`, `migration_type`, `validation_status`, `target_format`, `is_admin`
- `format_migration_job_detail`: `job`, `can_complete`, `can_cancel`, `can_edit_delete`, `validation_status_choices`, `validation_report_pretty`
- `format_migration_job_create` / `format_migration_job_edit`: `form`, `job` (edit only), `is_edit`
- `archive_retrieval_request_list`: `requests_list`, `page_obj`, `total_count`, `pending_count`, `ready_count`, `active_grants_count`, `overdue_rearchive_count`, `status_choices`, `request_type_choices`, `retrieval_tier_choices`, `q`, `status`, `request_type`, `retrieval_tier`, `is_admin`
- `archive_retrieval_request_detail`: `req`, `grant_form`, `grant_reveal` (pop-once from `request.session.pop("_drhy_grant_reveal", None)` matching `req.pk`, `user_id`, and `tenant_id`, never via `messages`, L25!), `active_legal_holds`, `now`, `can_edit_delete`
- `archive_retrieval_request_create` / `archive_retrieval_request_edit`: `form`, `req` (edit only), `is_edit`
- `archive_retrieval_request_grant_view`: `req`, `unlocked`, `error_message`, `package` (when unlocked), `expired_or_revoked`
- `archival_worm_vault`: `packages`, `page_obj`, `total_count`, `compliance_locked_count`, `lock_in_progress_count`, `governance_count`, `anchored_count`, `legal_hold_count`, `vault_lock_state_choices`, `worm_mode_choices`, `anchor_status_choices`, `q`, `vault_lock_state`, `worm_mode`, `anchor_status`
- `archival_search`: `packages`, `page_obj`, `total_results`, `volumes`, `policies`, `oais_status_choices`, `format_risk_choices`, `worm_mode_choices`, `fixity_status_choices`, `q`, `volume`, `policy`, `oais_status`, `format_risk`, `worm_mode`, `fixity_status`, `pronom_puid`
- `archival_dashboard`: `total_packages`, `preserved_count`, `total_size_display` (`"—"` if all `NULL`), `sized_package_count`, `unsized_package_count`, `fixity_valid_count`, `fixity_mismatch_count`, `fixity_unverified_count`, `worm_locked_count`, `compliance_locked_count`, `anchored_count`, `high_risk_count`, `obsolete_count`, `open_migrations_count`, `failed_migrations_count`, `open_retrievals_count`, `active_grants_count`, `risk_breakdown`, `oais_breakdown`, `recent_packages`, `recent_retrievals`

## Access Control (RBAC)
- `@login_required`: all list/detail/preview/search/dashboard/export-manifest reads; `archival_package_create/edit/delete` (delete still refuses compliance lock), `archival_package_verify_fixity`, `format_migration_job_create/edit/delete/complete/cancel`, `archive_retrieval_request_create/edit/delete`.
- `@tenant_admin_required`: `archive_policy_create/edit/delete`, `archival_package_advance_vault_lock`, `archival_package_anchor`, `archive_retrieval_request_approve/reject/mark_ready/issue_grant/revoke_grant`.
- Public/token+passcode gate: `archive_retrieval_request_grant_view` (deliberately NOT `@login_required`, resolves strictly by `access_token`, requires POST passcode verification via constant-time `check_password()`, enforces active + unrevoked + unexpired + atomic `F("download_count") + 1` cap against `max_downloads`, reveals NO tenant/internal fields before unlock!).

## Templates (`templates/documents/archival/`)
- `archive_policy/{list,detail,form,preview}.html`
- `archival_package/{list,detail,form}.html`
- `format_migration_job/{list,detail,form}.html`
- `archive_retrieval_request/{list,detail,form,grant_view}.html`
- `worm_vault/list.html`
- `search/list.html`
- `dashboard/index.html`

Total expected templates: **17** HTML files.
Total expected new Python files in `ArchivalPreservation/` (excluding `__init__.py`): 4 models + 4 forms + 5 views + 5 urls = **18** files (+ 4 `__init__.py` = **22** files).

## Audit Logging
Every mutating view calls `write_audit_log(request.user, obj, action, changes=..., tenant=request.tenant)` (L66). Archival/fixity/WORM/migration/rehydration/grant actions also append a `DocumentAuditTrail` entry (inside `transaction.atomic()`).
