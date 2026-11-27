# Pre-Build Contract — Sub-module 13.12: Integration & API Ecosystem (`apps/documents`)

**Date:** 2026-11-27
**Sub-module:** `13.12 Integration & API Ecosystem` (`IntegrationEcosystem`)
**URL prefix:** `integrations/` under `apps/documents/urls/` (`app_name = "documents"`)
**Template root:** `templates/documents/integration_ecosystem/`

---

## 1. Models (`apps/documents/models/IntegrationEcosystem/`)

All 4 models inherit `TenantNumbered` (`apps/documents/models/_base.py`).

### 1.1 `DocumentExternalConnector` (`DocumentExternalConnectors.py`, `NUMBER_PREFIX = "DCON"`)
- **Fields:**
  - `name`: `CharField(max_length=160)`
  - `connector_family`: `CharField(max_length=30, choices=CONNECTOR_FAMILY_CHOICES, default="erp", db_index=True)`
    - `CONNECTOR_FAMILY_CHOICES`: `("erp", "ERP System")`, `("crm", "CRM Platform")`, `("email_calendar", "Email & Calendar")`, `("cloud_storage", "Cloud Storage")`, `("esignature", "eSignature")`, `("custom", "Custom / Middleware")`
  - `provider`: `CharField(max_length=40, choices=PROVIDER_CHOICES, default="sap", db_index=True)`
    - `PROVIDER_CHOICES`: `("sap", "SAP S/4HANA / ECC")`, `("oracle_netsuite", "Oracle NetSuite")`, `("ms_dynamics", "Microsoft Dynamics 365")`, `("salesforce", "Salesforce")`, `("hubspot", "HubSpot")`, `("outlook_365", "Microsoft Outlook / 365")`, `("gmail_workspace", "Google Workspace / Gmail")`, `("onedrive_sharepoint", "OneDrive / SharePoint")`, `("google_drive", "Google Drive")`, `("dropbox", "Dropbox Business")`, `("box", "Box Content Cloud")`, `("custom_rest", "Custom REST / GraphQL")`
  - `auth_mode`: `CharField(max_length=30, choices=AUTH_MODE_CHOICES, default="oauth2")`
    - `AUTH_MODE_CHOICES`: `("oauth2", "OAuth 2.0")`, `("api_key", "API Key / Bearer Token")`, `("jwt_bearer", "JWT Bearer")`, `("service_account", "Service Account")`, `("basic_auth", "Basic Auth")`, `("webhook_only", "Webhook Only")`
  - `sync_direction`: `CharField(max_length=20, choices=SYNC_DIRECTION_CHOICES, default="bidirectional")`
    - `SYNC_DIRECTION_CHOICES`: `("inbound", "Inbound")`, `("outbound", "Outbound")`, `("bidirectional", "Bidirectional")`
  - `status`: `CharField(max_length=20, choices=STATUS_CHOICES, default="draft", db_index=True)`
    - `STATUS_CHOICES`: `("draft", "Draft")`, `("connected", "Connected")`, `("paused", "Paused")`, `("error", "Error")`, `("disconnected", "Disconnected")`
  - `base_url`: `URLField(max_length=500, blank=True)` (validated with `validate_dms_webhook_url` SSRF guard when non-empty)
  - `auth_secret`: `CharField(max_length=512, blank=True, editable=False)` (Fernet-encrypted via `apps.core.crypto.encrypt`)
  - `auth_secret_prefix`: `CharField(max_length=16, blank=True, editable=False)`
  - `inbound_email_alias`: `EmailField(max_length=180, blank=True)`
  - `remote_root_path`: `CharField(max_length=255, blank=True)`
  - `conflict_policy`: `CharField(max_length=25, choices=CONFLICT_POLICY_CHOICES, default="keep_newest")`
    - `CONFLICT_POLICY_CHOICES`: `("keep_newest", "Keep Newest")`, `("dms_wins", "DMS Wins")`, `("remote_wins", "Remote Wins")`, `("create_branch", "Create Branch")`
  - `include_shared_drives`: `BooleanField(default=True)`
  - `auto_ocr_on_capture`: `BooleanField(default=True)`
  - `deduplicate_by_hash`: `BooleanField(default=True)`
  - `sync_cursor_token`: `CharField(max_length=255, blank=True, editable=False)`
  - `is_sandbox`: `BooleanField(default=True, db_index=True)`
  - `config_json`: `JSONField(default=dict, blank=True)`
  - `last_sync_at`: `DateTimeField(null=True, blank=True, editable=False)`
  - `last_sync_status`: `CharField(max_length=30, blank=True, editable=False)`
  - `core_connector`: `ForeignKey("core.ConnectorDefinition", on_delete=models.SET_NULL, null=True, blank=True, related_name="dms_external_connectors")`
  - `mapping_template`: `ForeignKey("core.MappingTemplate", on_delete=models.SET_NULL, null=True, blank=True, related_name="dms_external_connectors")`
  - `default_folder`: `ForeignKey("documents.DocumentFolder", on_delete=models.SET_NULL, null=True, blank=True, related_name="external_connectors")`
  - `default_schema`: `ForeignKey("documents.MetadataSchema", on_delete=models.SET_NULL, null=True, blank=True, related_name="external_connectors")`
  - `on_ingest_process`: `ForeignKey("documents.DocumentProcessDefinition", on_delete=models.SET_NULL, null=True, blank=True, related_name="external_connectors")`
  - `owner`: `ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_dms_external_connectors")`
- **Badges:** `STATUS_CSS` (`draft`->`badge-slate`, `connected`->`badge-green`, `paused`->`badge-amber`, `error`->`badge-red`, `disconnected`->`badge-muted`), `FAMILY_CSS` (`erp`->`badge-info`, `crm`->`badge-green`, `email_calendar`->`badge-amber`, `cloud_storage`->`badge-info`, `esignature`->`badge-slate`, `custom`->`badge-muted`).
- **Methods/Properties:** `set_auth_secret(raw)`, `get_auth_secret()`, `generate_auth_secret()`, `masked_secret`, `status_badge`, `family_badge`.
- **Constraints/Indexes:** `UniqueConstraint(fields=["tenant", "number"], name="doc_dcon_ten_num_uniq")`, indexes on `(tenant, connector_family)`, `(tenant, provider)`, `(tenant, status)`.

### 1.2 `ExternalRecordLink` (`ExternalRecordLinks.py`, `NUMBER_PREFIX = "DERL"`)
- **Fields:**
  - `connector`: `ForeignKey("documents.DocumentExternalConnector", on_delete=models.SET_NULL, null=True, blank=True, related_name="record_links")`
  - `document`: `ForeignKey("documents.Document", on_delete=models.CASCADE, related_name="external_record_links")`
  - `document_version`: `ForeignKey("documents.DocumentVersion", on_delete=models.SET_NULL, null=True, blank=True, related_name="external_record_links")`
  - `party`: `ForeignKey("core.Party", on_delete=models.SET_NULL, null=True, blank=True, related_name="dms_external_record_links")`
  - `external_system`: `CharField(max_length=30, choices=EXTERNAL_SYSTEM_CHOICES, default="sap", db_index=True)`
    - `EXTERNAL_SYSTEM_CHOICES`: `("sap", "SAP")`, `("netsuite", "Oracle NetSuite")`, `("dynamics", "MS Dynamics")`, `("salesforce", "Salesforce")`, `("hubspot", "HubSpot")`, `("outlook", "Outlook / 365")`, `("gmail", "Gmail / Workspace")`, `("google_drive", "Google Drive")`, `("onedrive", "OneDrive / SharePoint")`, `("dropbox", "Dropbox")`, `("box", "Box")`, `("naverp_crm", "NavERP CRM")`, `("naverp_accounting", "NavERP Accounting")`, `("naverp_scm", "NavERP SCM")`, `("custom", "Custom System")`
  - `external_object_type`: `CharField(max_length=30, choices=OBJECT_TYPE_CHOICES, default="purchase_order", db_index=True)`
    - `OBJECT_TYPE_CHOICES`: `("sales_order", "Sales Order")`, `("purchase_order", "Purchase Order")`, `("invoice", "Invoice")`, `("vendor_bill", "Vendor Bill")`, `("crm_account", "CRM Account")`, `("crm_opportunity", "CRM Opportunity")`, `("crm_case", "CRM Case")`, `("email_thread", "Email Thread")`, `("calendar_event", "Calendar Event")`, `("cloud_file", "Cloud File")`, `("workspace", "Business Workspace")`, `("other", "Other")`
  - `external_record_id`: `CharField(max_length=160, db_index=True)`
  - `external_record_label`: `CharField(max_length=200, blank=True)`
  - `external_url`: `URLField(max_length=500, blank=True)` (validated with `validate_dms_webhook_url` when non-empty)
  - `sync_direction`: `CharField(max_length=20, choices=SYNC_DIRECTION_CHOICES, default="bidirectional")`
  - `sync_status`: `CharField(max_length=20, choices=SYNC_STATUS_CHOICES, default="linked", db_index=True)`
    - `SYNC_STATUS_CHOICES`: `("linked", "Linked")`, `("pending_sync", "Pending Sync")`, `("synced", "Synced")`, `("conflict", "Conflict")`, `("orphaned", "Orphaned")`, `("error", "Error")`
  - `remote_etag`: `CharField(max_length=128, blank=True)`
  - `remote_modified_at`: `DateTimeField(null=True, blank=True)`
  - `last_synced_at`: `DateTimeField(null=True, blank=True, editable=False)`
  - `metadata_snapshot_json`: `JSONField(default=dict, blank=True)`
  - `linked_by`: `ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="dms_external_record_links")`
- **Badges:** `SYNC_STATUS_CSS` (`linked`->`badge-info`, `pending_sync`->`badge-amber`, `synced`->`badge-green`, `conflict`->`badge-red`, `orphaned`->`badge-muted`, `error`->`badge-red`).
- **Constraints/Indexes:** `UniqueConstraint(fields=["tenant", "number"], name="doc_derl_ten_num_uniq")`, `UniqueConstraint(fields=["tenant", "document", "external_system", "external_object_type", "external_record_id"], name="doc_derl_tnt_doc_ext_uniq")`, indexes on `(tenant, external_system, external_object_type)`, `(tenant, sync_status)`.

### 1.3 `DocumentSyncJob` (`DocumentSyncJobs.py`, `NUMBER_PREFIX = "DSYJ"`)
- **Fields:**
  - `connector`: `ForeignKey("documents.DocumentExternalConnector", on_delete=models.CASCADE, related_name="sync_jobs")`
  - `core_schedule`: `ForeignKey("core.SyncSchedule", on_delete=models.SET_NULL, null=True, blank=True, related_name="dms_sync_jobs")`
  - `target_folder`: `ForeignKey("documents.DocumentFolder", on_delete=models.SET_NULL, null=True, blank=True, related_name="sync_jobs")`
  - `job_type`: `CharField(max_length=30, choices=JOB_TYPE_CHOICES, default="delta_sync", db_index=True)`
    - `JOB_TYPE_CHOICES`: `("full_migration", "Full Migration")`, `("delta_sync", "Delta Sync")`, `("email_ingest", "Email-to-Doc Ingest")`, `("calendar_archive", "Calendar Attachment Archive")`, `("erp_push", "ERP Metadata Push")`, `("crm_workspace_sync", "CRM Workspace Sync")`, `("dry_run", "Dry-Run Simulation")`
  - `direction`: `CharField(max_length=20, choices=DIRECTION_CHOICES, default="bidirectional")`
    - `DIRECTION_CHOICES`: `("inbound", "Inbound")`, `("outbound", "Outbound")`, `("bidirectional", "Bidirectional")`
  - `status`: `CharField(max_length=25, choices=STATUS_CHOICES, default="queued", db_index=True)`
    - `STATUS_CHOICES`: `("queued", "Queued")`, `("running", "Running")`, `("completed", "Completed")`, `("partial_success", "Partial Success")`, `("failed", "Failed")`, `("cancelled", "Cancelled")`
  - `started_at`: `DateTimeField(null=True, blank=True, editable=False)`
  - `completed_at`: `DateTimeField(null=True, blank=True, editable=False)`
  - `items_scanned`: `PositiveIntegerField(default=0)`
  - `items_created`: `PositiveIntegerField(default=0)`
  - `items_updated`: `PositiveIntegerField(default=0)`
  - `items_skipped`: `PositiveIntegerField(default=0)`
  - `conflicts_detected`: `PositiveIntegerField(default=0)`
  - `errors_count`: `PositiveIntegerField(default=0)`
  - `cursor_before`: `CharField(max_length=255, blank=True)`
  - `cursor_after`: `CharField(max_length=255, blank=True)`
  - `summary_json`: `JSONField(default=dict, blank=True)`
  - `triggered_by`: `ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="triggered_dms_sync_jobs")`
- **Badges:** `STATUS_CSS` (`queued`->`badge-slate`, `running`->`badge-info`, `completed`->`badge-green`, `partial_success`->`badge-amber`, `failed`->`badge-red`, `cancelled`->`badge-muted`).
- **Constraints/Indexes:** `UniqueConstraint(fields=["tenant", "number"], name="doc_dsyj_ten_num_uniq")`, indexes on `(tenant, connector, status)`, `(tenant, job_type)`, `(tenant, status)`.

### 1.4 `DocumentApiApp` (`DocumentApiApps.py`, `NUMBER_PREFIX = "DAPP"`)
- **Fields:**
  - `name`: `CharField(max_length=160)`
  - `description`: `TextField(blank=True)`
  - `app_type`: `CharField(max_length=30, choices=APP_TYPE_CHOICES, default="rest_client", db_index=True)`
    - `APP_TYPE_CHOICES`: `("rest_client", "REST API Client")`, `("graphql_client", "GraphQL Client")`, `("embedded_ui_widget", "Embeddable UI Widget")`, `("sdk_integration", "SDK Integration")`, `("sandbox_app", "Developer Sandbox App")`
  - `environment`: `CharField(max_length=20, choices=ENVIRONMENT_CHOICES, default="sandbox", db_index=True)`
    - `ENVIRONMENT_CHOICES`: `("sandbox", "Sandbox")`, `("staging", "Staging")`, `("production", "Production")`
  - `api_protocol`: `CharField(max_length=20, choices=PROTOCOL_CHOICES, default="rest_v1")`
    - `PROTOCOL_CHOICES`: `("rest_v1", "REST v1 JSON")`, `("graphql", "GraphQL")`, `("cmis_1_1", "CMIS 1.1")`, `("hybrid", "Hybrid REST + GraphQL")`
  - `allowed_scopes`: `CharField(max_length=255, default="documents.read search.query")`
  - `cors_origins_json`: `JSONField(default=list, blank=True)`
  - `graphql_introspection_enabled`: `BooleanField(default=True)`
  - `sandbox_test_mode`: `BooleanField(default=True)`
  - `sandbox_watermark_enabled`: `BooleanField(default=True)`
  - `sdk_language`: `CharField(max_length=20, choices=SDK_LANGUAGE_CHOICES, default="python")`
    - `SDK_LANGUAGE_CHOICES`: `("curl", "cURL")`, `("python", "Python")`, `("typescript", "TypeScript")`, `("csharp", "C# / .NET")`, `("java", "Java")`, `("php", "PHP")`, `("ruby", "Ruby")`
  - `status`: `CharField(max_length=20, choices=STATUS_CHOICES, default="sandbox_active", db_index=True)`
    - `STATUS_CHOICES`: `("draft", "Draft")`, `("sandbox_active", "Sandbox Active")`, `("review", "In Review")`, `("live", "Live")`, `("suspended", "Suspended")`
  - `last_request_at`: `DateTimeField(null=True, blank=True, editable=False)`
  - `request_count_30d`: `PositiveIntegerField(default=0, editable=False)`
  - `sample_payload_json`: `JSONField(default=dict, blank=True)`
  - `core_credential`: `ForeignKey("core.ApiCredential", on_delete=models.SET_NULL, null=True, blank=True, related_name="dms_api_apps")`
  - `rate_limit_policy`: `ForeignKey("core.RateLimitPolicy", on_delete=models.SET_NULL, null=True, blank=True, related_name="dms_api_apps")`
  - `webhook_trigger`: `ForeignKey("documents.DocumentWebhookTrigger", on_delete=models.SET_NULL, null=True, blank=True, related_name="api_apps")`
  - `owner`: `ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_dms_api_apps")`
- **Badges:** `STATUS_CSS` (`draft`->`badge-slate`, `sandbox_active`->`badge-info`, `review`->`badge-amber`, `live`->`badge-green`, `suspended`->`badge-red`), `ENV_CSS` (`sandbox`->`badge-amber`, `staging`->`badge-info`, `production`->`badge-green`).
- **Constraints/Indexes:** `UniqueConstraint(fields=["tenant", "number"], name="doc_dapp_ten_num_uniq")`, indexes on `(tenant, environment, status)`, `(tenant, app_type)`.

---

## 2. Forms (`apps/documents/forms/IntegrationEcosystem/`)

All forms inherit `TenantUniqueMixin, TenantModelForm` and use `reject_foreign` in `clean()` for all tenant-owned FKs!
- `DocumentExternalConnectorForm` (`DocumentExternalConnectors.py`):
  - `fields`: `["name", "connector_family", "provider", "auth_mode", "sync_direction", "status", "base_url", "inbound_email_alias", "remote_root_path", "conflict_policy", "include_shared_drives", "auto_ocr_on_capture", "deduplicate_by_hash", "is_sandbox", "core_connector", "mapping_template", "default_folder", "default_schema", "on_ingest_process", "config_json"]` + extra `raw_auth_secret = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False))`
  - `excludes`: `tenant`, `number`, `owner`, `auth_secret`, `auth_secret_prefix`, `sync_cursor_token`, `last_sync_at`, `last_sync_status`
- `ExternalRecordLinkForm` (`ExternalRecordLinks.py`):
  - `fields`: `["connector", "document", "document_version", "party", "external_system", "external_object_type", "external_record_id", "external_record_label", "external_url", "sync_direction", "sync_status", "remote_etag", "metadata_snapshot_json"]`
  - `excludes`: `tenant`, `number`, `linked_by`, `last_synced_at`
- `DocumentSyncJobForm` (`DocumentSyncJobs.py`):
  - `fields`: `["connector", "core_schedule", "target_folder", "job_type", "direction", "summary_json"]`
  - `excludes`: `tenant`, `number`, `status`, `started_at`, `completed_at`, `items_scanned`, `items_created`, `items_updated`, `items_skipped`, `conflicts_detected`, `errors_count`, `cursor_before`, `cursor_after`, `triggered_by`
- `DocumentApiAppForm` (`DocumentApiApps.py`):
  - `fields`: `["name", "description", "app_type", "environment", "api_protocol", "allowed_scopes", "cors_origins_json", "graphql_introspection_enabled", "sandbox_test_mode", "sandbox_watermark_enabled", "sdk_language", "status", "core_credential", "rate_limit_policy", "webhook_trigger", "sample_payload_json"]`
  - `excludes`: `tenant`, `number`, `owner`, `last_request_at`, `request_count_30d`

---

## 3. URLs & Views (`apps/documents/urls/IntegrationEcosystem/` & `views/IntegrationEcosystem/`)

### 3.1 `DocumentExternalConnectors.py`
- `integrations/connectors/` -> `external_connector_list` (context: `connectors`, `page_obj`, `total_count`, `connected_count`, `sandbox_count`, `error_count`, `family_choices`, `provider_choices`, `status_choices`, `q`, `connector_family`, `provider`, `status`)
- `integrations/connectors/create/` -> `external_connector_create` (context: `form`, `is_edit=False`)
- `integrations/connectors/<int:pk>/` -> `external_connector_detail` (context: `connector`, `recent_jobs`, `recent_links`, `revealed_secret`)
- `integrations/connectors/<int:pk>/edit/` -> `external_connector_edit` (context: `form`, `connector`, `is_edit=True`)
- `integrations/connectors/<int:pk>/delete/` -> `external_connector_delete` (POST-only)
- `integrations/connectors/<int:pk>/test-connection/` -> `external_connector_test_connection` (POST-only)
- `integrations/connectors/<int:pk>/rotate-secret/` -> `external_connector_rotate_secret` (POST-only)

### 3.2 `ExternalRecordLinks.py`
- `integrations/links/` -> `external_record_link_list` (context: `links`, `page_obj`, `total_count`, `synced_count`, `conflict_count`, `erp_count`, `crm_count`, `system_choices`, `object_type_choices`, `status_choices`, `q`, `external_system`, `external_object_type`, `sync_status`)
- `integrations/links/create/` -> `external_record_link_create` (context: `form`, `is_edit=False`)
- `integrations/links/<int:pk>/` -> `external_record_link_detail` (context: `link`)
- `integrations/links/<int:pk>/edit/` -> `external_record_link_edit` (context: `form`, `link`, `is_edit=True`)
- `integrations/links/<int:pk>/delete/` -> `external_record_link_delete` (POST-only)
- `integrations/links/<int:pk>/sync-now/` -> `external_record_link_sync_now` (POST-only)

### 3.3 `DocumentSyncJobs.py`
- `integrations/sync-jobs/` -> `document_sync_job_list` (context: `jobs`, `page_obj`, `total_count`, `completed_count`, `conflict_total`, `items_total`, `connectors`, `job_type_choices`, `status_choices`, `q`, `connector_id`, `job_type`, `status`)
- `integrations/sync-jobs/create/` -> `document_sync_job_create` (context: `form`, `is_edit=False`)
- `integrations/sync-jobs/<int:pk>/` -> `document_sync_job_detail` (context: `job`)
- `integrations/sync-jobs/<int:pk>/edit/` -> `document_sync_job_edit` (context: `form`, `job`, `is_edit=True`)
- `integrations/sync-jobs/<int:pk>/delete/` -> `document_sync_job_delete` (POST-only)
- `integrations/sync-jobs/<int:pk>/run/` -> `document_sync_job_run` (POST-only)

### 3.4 `DocumentApiApps.py`
- `integrations/api-apps/` -> `document_api_app_list` (context: `apps`, `page_obj`, `total_count`, `live_count`, `sandbox_count`, `total_requests_30d`, `app_type_choices`, `environment_choices`, `status_choices`, `q`, `app_type`, `environment`, `status`)
- `integrations/api-apps/create/` -> `document_api_app_create` (context: `form`, `is_edit=False`)
- `integrations/api-apps/<int:pk>/` -> `document_api_app_detail` (context: `api_app`, `sdk_snippets`)
- `integrations/api-apps/<int:pk>/edit/` -> `document_api_app_edit` (context: `form`, `api_app`, `is_edit=True`)
- `integrations/api-apps/<int:pk>/delete/` -> `document_api_app_delete` (POST-only)
- `integrations/api-apps/explorer/` -> `document_api_explorer` (interactive REST & GraphQL API Playground; context: `api_apps`, `selected_app`, `sample_documents`, `graphql_schema_sdl`, `query_result`)
- `integrations/api/v1/documents/` -> `api_v1_documents_list` (`@api_credential_required(scope="documents.read")` JSON REST endpoint)
- `integrations/api/v1/documents/<int:pk>/` -> `api_v1_document_detail` (`@api_credential_required(scope="documents.read")` JSON REST endpoint)

### 3.5 `IntegrationHub.py`
- `integrations/hub/` -> `integration_hub` (Unified Integration & API Ecosystem cockpit; context: `connector_stats`, `link_stats`, `job_stats`, `app_stats`, `recent_connectors`, `recent_jobs`, `recent_links`, `recent_apps`, `webhook_count`)

---

## 4. `LIVE_LINKS["13.12"]` (`apps/core/navigation.py`)

All 5 `NavERP.md` bullets + operational leaves point to distinct routes:
```python
    # 13.12 Integration & API Ecosystem
    "13.12": {
        "ERP Integration": "documents:external_record_link_list",
        "CRM Connectivity": "documents:external_record_link_list?external_system=salesforce",
        "Email & Calendar Systems": "documents:external_connector_list?connector_family=email_calendar",
        "Cloud Storage Connectors": "documents:document_sync_job_list",
        "Custom API & SDK": "documents:document_api_app_list",
        # Extra live leaves:
        "External Connectors": "documents:external_connector_list",
        "API & GraphQL Explorer": "documents:document_api_explorer",
        "Integration Hub": "documents:integration_hub",
    },
```
*(Wait: notice `ERP Integration` and `CRM Connectivity` or `External Connectors` — let's make sure every bullet/extra has a distinct URL or distinct query param so no two labels highlight identically, e.g. `ERP Integration` -> `documents:external_record_link_list?external_system=sap`, `CRM Connectivity` -> `documents:external_record_link_list?external_system=salesforce`, `External Record Links` -> `documents:external_record_link_list`, `Email & Calendar Systems` -> `documents:external_connector_list?connector_family=email_calendar`, `External Connectors` -> `documents:external_connector_list`, `Cloud Storage Connectors` -> `documents:document_sync_job_list`, `Custom API & SDK` -> `documents:document_api_app_list`, `API & GraphQL Explorer` -> `documents:document_api_explorer`, `Integration Hub` -> `documents:integration_hub`!)*
