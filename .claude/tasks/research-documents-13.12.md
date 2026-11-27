# Research — Sub-module 13.12: Integration & API Ecosystem (Module 13 — Document Management System, `documents`)

## Repo state checked first

- **LIVE_LINKS built so far in module 13 (`apps/core/navigation.py:3526-3630`):**
  - `13.1` Document Creation & Authoring (`DocumentTemplate` `DTMPL`, `TemplateSection` `DSEC`, `DocumentDraft` `DDFT`, `DraftCollaboration` `DCMT`)
  - `13.2` Version Control & Revision Management (`Document` `DOC`, `DocumentVersion` `DVER`, `DocumentLock` `DLOCK`, `DocumentBranch` `DBRN`)
  - `13.3` Document Approval & Review Workflow (`DocumentApprovalWorkflow` `DWF`, `DocumentApprovalRequest` `DAPR`, `DocumentSignature` `DSIG`, `DocumentReviewComment` `DREV`)
  - `13.4` Document Storage & Repository (`DocumentFolder` `DFLD`, `StorageVolume` `DSTG`, `DocumentRelationship` `DREL`, `DocumentBatchImport` `DBLK`)
  - `13.5` Metadata & Indexing (`MetadataSchema` `DSCH`, `DocumentMetadataValue` `DMETA`, `TaxonomyTerm` `DTAX`, `DocumentOcrJob` `DOCR`)
  - `13.6` Search & Discovery (`DocumentSavedSearch` `DSVD`, `DocumentSearchAlert` `DALT`, `DocumentSearchSynonym` `DSYN`, `DocumentSearchQueryLog` `DQRY`)
  - `13.7` Document Security & Access Control (`DocumentAccessPermission` `DPRM`, `WatermarkPolicy` `DWTR`, `DocumentDrmPolicy` `DDRM`, `DlpPolicy` `DDLP`, `DlpIncident` `DINC`)
  - `13.8` Collaboration & Sharing (`DocumentShare` `DSHR`, `CoauthorSession` `DCOA`, `DocumentTask` `DTSK`, `DocumentActivity` `DACT`)
  - `13.9` Records Management & Compliance (`RetentionSchedule` `DRTN`, `RecordDeclaration` `DRCD`, `DocumentLegalHold` `DHLD`, `DestructionCertificate` `DDST`)
  - `13.10` Audit Trail & Reporting (`DocumentAuditTrail` `DAUD`, `AuditReportDefinition` `DRPT`, `DocumentSecurityAlert` `DANM`, `ChainOfCustodyExport` `DCOC`)
  - `13.11` Workflow Automation & BPM (`DocumentProcessDefinition` `DBPM`, `DocumentRoutingRule` `DRUL`, `DocumentProcessInstance` `DPIN`, `DocumentWebhookTrigger` `DWHK`)

- **Existing integration machinery — DO NOT DUPLICATE:**
  - **`core` 0.13 (`apps/core/models/Integration.py`):**
    - `core.ApiCredential` (prefix + SHA-256 `key_hash`, `kind` = `api_key`/`oauth_client`/`service_account`, `scopes`, `expires_at`, `last_used_at`).
    - `core.RateLimitPolicy` (`max_requests`, `window`, optional `credential` FK).
    - `core.ConnectorDefinition` (marketplace catalog: `name`, `vendor`, `category` = `erp`/`crm`/`accounting`/`logistics`/`payments`/`messaging`/`storage`/`other`, `engine_label`, `is_installed`).
    - `core.MappingTemplate` (`direction`, `source_format`, `target_label`, `mappings` JSON).
    - `core.SyncSchedule` (`direction`, `transport`, `frequency`, `entity_label`, `mapping_template` FK, `connector` FK).
  - **`documents` 13.11 (`apps/documents/models/WorkflowAutomation/DocumentWebhookTriggers.py`):**
    - `documents.DocumentWebhookTrigger` (`DWHK`): DMS-scoped inbound/outbound event triggers & webhook subscriptions (`direction`, `trigger_event`, `process_definition` FK, `connector_ref` -> `core.ConnectorDefinition`, encrypted `signing_secret` + `signing_secret_prefix`, SSRF-hardened `target_url`, `delivery_history_json`).

- **Spine & sibling entities verified to exist (grep evidence):**
  - `core.Tenant` (`apps/core/models/Tenant.py:17`) — multi-tenant isolation anchor.
  - `core.Party` (`apps/core/models/Party.py:5`) — unified customer/vendor/partner master.
  - `core.AuditLog` (`apps/core/models/AuditLog.py:5`) & `documents.DocumentAuditTrail` (`DAUD`) — audit logging.
  - `documents.Document` (`DOC`), `documents.DocumentVersion` (`DVER`), `documents.DocumentFolder` (`DFLD`), `documents.MetadataSchema` (`DSCH`), `documents.DocumentProcessDefinition` (`DBPM`), `documents.DocumentWebhookTrigger` (`DWHK`).
  - `apps.core.crypto` (`encrypt`, `decrypt`) — Fernet encryption for recoverable external connector credentials/tokens.

- **Prefix & class collision verification (grep across `apps/*/models/` and `.claude/tasks/contract-*.md`):**
  - `DCON` (`DocumentExternalConnector`) — 0 collisions.
  - `DERL` (`ExternalRecordLink`) — 0 collisions.
  - `DSYJ` (`DocumentSyncJob`) — 0 collisions.
  - `DAPP` (`DocumentApiApp`) — 0 collisions.

---

## Leaders surveyed (with source links)

1. **Box Platform / Content Cloud** — Enterprise content cloud offering Content REST APIs, V2 webhooks, Box UI Elements (embeddable JS/React Explorer/Picker/Uploader/Preview), Box for NetSuite/Salesforce/SAP connectors, and Box Sign/Doc Gen APIs.
   - *Source:* https://www.box.com/
2. **Microsoft Graph & SharePoint Syntex (Content AI)** — Unified `graph.microsoft.com` REST gateway across SharePoint files, Outlook mail/calendar, and Entra ID OAuth 2.0, paired with Syntex AI metadata extraction, Graph change-notification webhooks, and Dynamics 365/SAP ERP sync.
   - *Source:* https://learn.microsoft.com/en-us/graph/
3. **OpenText Extended ECM (Content Cloud)** — Enterprise-grade content services centered on **Business Workspaces** that auto-provision contextual document containers linked to SAP S/4HANA and Salesforce objects, with native Lightning/SAP UI embedding, REST/CMIS 1.1 APIs, and Thrust Studio developer tools.
   - *Source:* https://www.opentext.com/
4. **Laserfiche (Integrations & API Server)** — RESTful API Server, .NET/C# SDKs, screen-level/API Connector for ERP/CRM, Microsoft 365 Outlook add-in for direct email-to-repository filing with metadata templates, and cloud webhook triggers.
   - *Source:* https://www.laserfiche.com/
5. **DocuWare (Autoindex, Connect to Outlook & REST API)** — Pre-built ERP connectors (SAP, Dynamics) with *Autoindex* database field matching, *Connect to Outlook* add-in (auto-archive emails/attachments + deduplication), REST API, and Microsoft Power Automate connector.
   - *Source:* https://www.docuware.com/
6. **M-Files (Web Service REST API & External Repository Connectors)** — Metadata-driven ECM with Salesforce/Dynamics 365 native connectors that auto-tag documents from CRM entities, Outlook add-in with sender/subject property suggestions, and *Network Folders* / SharePoint / Google Drive / Dropbox external repository connectors.
   - *Source:* https://www.m-files.com/
7. **Alfresco / Hyland Content Services** — Open-standard ECM providing Content Services REST API, GraphQL query services, CMIS 1.1 interoperability, JS/TS/Java/Mobile SDKs, and a live interactive API Explorer (`api-explorer.alfresco.com`) + Docker sandbox.
   - *Source:* https://www.hyland.com/
8. **PandaDoc, Dropbox Sign & DocuSign APIs** — Developer-first document/e-sign ecosystems featuring free developer sandboxes (`demo.docusign.net`, Dropbox Sign `test_mode=true` with watermarked test docs), OAuth 2.0 & JWT server-to-server grants, embedded UI containers, multi-language OpenAPI SDKs, and Postman collections.
   - *Source:* https://developers.pandadoc.com/ · https://developers.hellosign.com/ · https://developers.docusign.com/
9. **Google Drive API & Google Workspace** — Shared Drives (`supportsAllDrives=true`), `.watch()` push notification channels with `pageToken` delta-sync cursors (`changes.list`), and Gmail Workspace Add-ons for one-click email/attachment archival into corporate drives.
   - *Source:* https://developers.google.com/drive/api

---

## Feature catalog (this sub-module only)

### ERP Integration
- **ERP Document Attachment & Object Linking (`ExternalRecordLink` - `DERL`)** — Links DMS `Document` / `DocumentVersion` records directly to ERP transactional objects (SAP Purchase Orders / Material Docs, Oracle NetSuite Invoices / Vendor Bills, Microsoft Dynamics Orders, or sibling NavERP `accounting`/`scm` records) by `(external_system, external_object_type, external_record_id)` with optional `core.Party` association. · seen in: OpenText Extended ECM, DocuWare, Box for NetSuite · priority: **table-stakes** · spine: `ExternalRecordLink` (`DERL`), FKs `Document`, `DocumentVersion`, `core.Party` · **buildable now**
- **Autoindex & Bidirectional ERP Metadata Sync** — Pulls/pushes structured header fields (vendor ID, PO number, invoice total, posting status) between ERP records and `DocumentMetadataValue` via `core.MappingTemplate` field maps, keeping document indexes synchronized with ERP state. · seen in: DocuWare Autoindex, OpenText Extended ECM, Microsoft Graph + Syntex · priority: **common** · spine: `DocumentExternalConnector.mapping_template` (FK `core.MappingTemplate`) + `ExternalRecordLink.metadata_snapshot_json` · **buildable now** (config & simulated sync); **integration/later** (live SAP/NetSuite HTTP adapter)
- **ERP Workflow Event Sync** — Triggers a `DocumentProcessDefinition` (`13.11`) when an ERP-linked document arrives or updates, and pushes approval/signature completion status back to the ERP record. · seen in: OpenText Extended ECM, SAP Integration Suite + Box, Laserfiche · priority: **common** · spine: `DocumentExternalConnector.on_ingest_process` (FK `DocumentProcessDefinition`) + `DocumentSyncJob` (`DSYJ`) · **buildable now** (orchestration state); **integration/later** (live ERP callback)

### CRM Connectivity
- **CRM Case, Account & Opportunity Workspace Linking** — Automatically associates DMS folders/documents with CRM entities (Salesforce Accounts/Opportunities/Cases, HubSpot Deals/Tickets, Dynamics 365 Accounts) using the OpenText *Business Workspace* / Box-for-Salesforce pattern so sales and service teams see a unified document dossier. · seen in: OpenText Business Workspaces, Box for Salesforce, M-Files CRM Connector · priority: **table-stakes** · spine: `ExternalRecordLink` (`DERL`) + `DocumentExternalConnector.default_folder` (`DFLD`) · **buildable now**
- **CRM Metadata Auto-Tagging & Provisioning Rules** — Applies `MetadataSchema` templates and `core.Party` links automatically when a CRM-linked document is ingested or linked, eliminating manual re-keying of customer/deal attributes. · seen in: M-Files, OpenText Extended ECM, Box · priority: **common** · spine: `DocumentExternalConnector.default_schema` (FK `MetadataSchema`) + `ExternalRecordLink.party` (FK `core.Party`) · **buildable now**

### Email & Calendar Systems
- **Email-to-Document Capture & Attachment Extraction** — Monitors/ingests inbound emails (Outlook 365 / Exchange, Gmail Workspace, or dedicated intake aliases like `invoices@dms.tenant`) to archive email bodies and extract attachments into target `DocumentFolder`s, with hash-based deduplication and optional auto-OCR (`13.5`). · seen in: DocuWare Connect to Outlook, Laserfiche Outlook Add-in, Google Workspace Gmail Add-on, Microsoft Graph Mail API · priority: **table-stakes** · spine: `DocumentExternalConnector` (`connector_family='email_calendar'`) + `DocumentSyncJob` (`job_type='email_ingest'`) + `ExternalRecordLink` (`external_object_type='email_thread'`) · **buildable now** (intake config, simulated EML/payload capture & job tracking); **integration/later** (live IMAP/Graph/Gmail polling)
- **Meeting & Calendar Attachment Archiving** — Archives calendar invite attachments, agendas, and meeting minutes linked to `calendar_event` IDs into governed DMS folders for compliance and project auditability. · seen in: Microsoft Graph Calendar API, Outlook/Gmail Add-ins · priority: **common** · spine: `ExternalRecordLink` (`external_object_type='calendar_event'`) + `DocumentSyncJob` (`job_type='calendar_archive'`) · **buildable now**

### Cloud Storage Connectors
- **Bidirectional Cloud Drive Sync & Migration (`DocumentExternalConnector` + `DocumentSyncJob`)** — Connects OneDrive/SharePoint, Google Drive (including Shared Drives), Dropbox, and Box repositories for initial migration or ongoing bidirectional delta sync using cursor tokens (`page_token` / delta links). · seen in: Google Drive API, M-Files External Repository Connectors, Box · priority: **table-stakes** · spine: `DocumentExternalConnector` (`DCON`) + `DocumentSyncJob` (`DSYJ`) + `core.SyncSchedule` (optional FK) · **buildable now** (connector config, cursor tracking, conflict policy, dry-run/simulated sync); **integration/later** (live OAuth cloud storage transport)
- **Conflict Resolution & Watch Channel Renewal Policies** — Configurable conflict strategies (`keep_newest`, `dms_wins`, `remote_wins`, `create_branch`) and push-channel expiration/cursor tracking (`sync_cursor_token`, `remote_etag`) so bidirectional syncs never silently overwrite revisions. · seen in: Google Drive `.watch()` + `pageToken`, M-Files, Dropbox · priority: **common** · spine: `DocumentExternalConnector.conflict_policy` + `DocumentSyncJob.conflicts_detected` / `summary_json` · **buildable now**

### Custom API & SDK
- **Developer App & Sandbox Registry (`DocumentApiApp` - `DAPP`)** — Registers DMS-specific API applications (`rest_client`, `graphql_client`, `embedded_ui_widget`, `sdk_integration`, `sandbox_app`) bound to `core.ApiCredential` (`0.13`) and `core.RateLimitPolicy` (`0.13`), with `environment` (`sandbox`/`staging`/`production`), `sandbox_test_mode`, and `sandbox_watermark_enabled` (Dropbox Sign `test_mode` pattern). · seen in: Dropbox Sign API, DocuSign Developer Sandbox, PandaDoc Developer Dashboard · priority: **table-stakes** · spine: `DocumentApiApp` (`DAPP`), FKs `core.ApiCredential`, `core.RateLimitPolicy`, optional `DocumentWebhookTrigger` (`DWHK`) · **buildable now**
- **DMS RESTful API Endpoints & GraphQL Query Playground** — Authenticated, tenant-scoped JSON REST endpoints for `documents` (list/detail/search/metadata) protected by `core`'s `@api_credential_required` (plus session-authenticated interactive API Explorer & GraphQL schema/query playground in the UI). · seen in: Alfresco API Explorer, Box Content API, Microsoft Graph Explorer, PandaDoc REST API · priority: **table-stakes** · spine: API views + interactive Explorer view on `DocumentApiApp` · **buildable now**
- **Embeddable UI Widget Origins & Multi-Language SDK Snippets** — Per-app CORS allowlist (`cors_origins_json`) for embedded document picker/viewer widgets (Box UI Elements / DocuSign Focused View pattern) and auto-generated SDK code snippets (`cURL`, `Python`, `TypeScript`, `C#`, `Java`, `PHP`) in the developer console. · seen in: Box UI Elements, DocuSign Focused View, PandaDoc/Dropbox Sign SDKs · priority: **differentiator** · spine: `DocumentApiApp.cors_origins_json`, `sdk_language` + template snippet generator · **buildable now**

### Beyond the bullets
- **Unified Integration Hub & Sync Health Board** — Single operational dashboard aggregating active `DocumentExternalConnector`s, `ExternalRecordLink` counts by system, recent `DocumentSyncJob` throughput/conflicts, `DocumentApiApp` sandbox/prod activity, and links to `13.11` `DocumentWebhookTrigger`s and `0.13` `core:integration_board`. · seen in: OpenText Admin Center, Box Admin Console, DocuWare Status · priority: **common** · spine: computed view `integration_hub` · **buildable now**

---

## Recommended build scope (this pass — 4 models)

All 4 models inherit `TenantNumbered` (`apps/documents/models/_base.py`) under `apps/documents/models/IntegrationEcosystem/` and never duplicate `core` 0.13 or `documents` 13.11 tables:

1. **`DocumentExternalConnector` [`NUMBER_PREFIX = "DCON"`]**
   - **File:** `apps/documents/models/IntegrationEcosystem/DocumentExternalConnectors.py`
   - **Bullets covered:** ERP Integration, CRM Connectivity, Email & Calendar Systems, Cloud Storage Connectors.
   - **Key fields/choices:** `name`, `connector_family` (`erp`, `crm`, `email_calendar`, `cloud_storage`, `esignature`, `custom`), `provider` (`sap`, `oracle_netsuite`, `ms_dynamics`, `salesforce`, `hubspot`, `outlook_365`, `gmail_workspace`, `onedrive_sharepoint`, `google_drive`, `dropbox`, `box`, `custom_rest`), `auth_mode` (`oauth2`, `api_key`, `jwt_bearer`, `service_account`, `basic_auth`, `webhook_only`), `sync_direction` (`inbound`, `outbound`, `bidirectional`), `status` (`draft`, `connected`, `paused`, `error`, `disconnected`), `base_url` (SSRF-validated), `auth_secret` / `auth_secret_prefix` (encrypted via `apps.core.crypto`, `editable=False`), `inbound_email_alias`, `remote_root_path`, `conflict_policy` (`keep_newest`, `dms_wins`, `remote_wins`, `create_branch`), `include_shared_drives`, `auto_ocr_on_capture`, `deduplicate_by_hash`, `sync_cursor_token`, `is_sandbox`, `config_json`, `last_sync_at`, `last_sync_status`.
   - **Verified FKs:** `core_connector` (`core.ConnectorDefinition`, nullable), `mapping_template` (`core.MappingTemplate`, nullable), `default_folder` (`documents.DocumentFolder`, nullable), `default_schema` (`documents.MetadataSchema`, nullable), `on_ingest_process` (`documents.DocumentProcessDefinition`, nullable), `owner` (`accounts.User`).

2. **`ExternalRecordLink` [`NUMBER_PREFIX = "DERL"`]**
   - **File:** `apps/documents/models/IntegrationEcosystem/ExternalRecordLinks.py`
   - **Bullets covered:** ERP Integration, CRM Connectivity, Email & Calendar Systems.
   - **Key fields/choices:** `external_system` (`sap`, `netsuite`, `dynamics`, `salesforce`, `hubspot`, `outlook`, `gmail`, `google_drive`, `onedrive`, `dropbox`, `box`, `naverp_crm`, `naverp_accounting`, `naverp_scm`, `custom`), `external_object_type` (`sales_order`, `purchase_order`, `invoice`, `vendor_bill`, `crm_account`, `crm_opportunity`, `crm_case`, `email_thread`, `calendar_event`, `cloud_file`, `workspace`, `other`), `external_record_id`, `external_record_label`, `external_url` (SSRF-validated), `sync_direction` (`inbound`, `outbound`, `bidirectional`), `sync_status` (`linked`, `pending_sync`, `synced`, `conflict`, `orphaned`, `error`), `remote_etag`, `remote_modified_at`, `last_synced_at`, `metadata_snapshot_json`.
   - **Verified FKs:** `connector` (`DocumentExternalConnector`, nullable), `document` (`documents.Document`), `document_version` (`documents.DocumentVersion`, nullable), `party` (`core.Party`, nullable), `linked_by` (`accounts.User`).

3. **`DocumentSyncJob` [`NUMBER_PREFIX = "DSYJ"`]**
   - **File:** `apps/documents/models/IntegrationEcosystem/DocumentSyncJobs.py`
   - **Bullets covered:** Cloud Storage Connectors, Email & Calendar Systems, ERP/CRM Sync Execution.
   - **Key fields/choices:** `job_type` (`full_migration`, `delta_sync`, `email_ingest`, `calendar_archive`, `erp_push`, `crm_workspace_sync`, `dry_run`), `direction` (`inbound`, `outbound`, `bidirectional`), `status` (`queued`, `running`, `completed`, `partial_success`, `failed`, `cancelled`), `started_at`, `completed_at`, `items_scanned`, `items_created`, `items_updated`, `items_skipped`, `conflicts_detected`, `errors_count`, `cursor_before`, `cursor_after`, `summary_json`.
   - **Verified FKs:** `connector` (`DocumentExternalConnector`), `core_schedule` (`core.SyncSchedule`, nullable), `target_folder` (`documents.DocumentFolder`, nullable), `triggered_by` (`accounts.User`, nullable).

4. **`DocumentApiApp` [`NUMBER_PREFIX = "DAPP"`]**
   - **File:** `apps/documents/models/IntegrationEcosystem/DocumentApiApps.py`
   - **Bullets covered:** Custom API & SDK (RESTful APIs, GraphQL endpoints, webhooks, developer sandbox environments).
   - **Key fields/choices:** `name`, `description`, `app_type` (`rest_client`, `graphql_client`, `embedded_ui_widget`, `sdk_integration`, `sandbox_app`), `environment` (`sandbox`, `staging`, `production`), `api_protocol` (`rest_v1`, `graphql`, `cmis_1_1`, `hybrid`), `allowed_scopes` (CharField, e.g. `documents.read documents.write search.query`), `cors_origins_json`, `graphql_introspection_enabled`, `sandbox_test_mode`, `sandbox_watermark_enabled`, `sdk_language` (`curl`, `python`, `typescript`, `csharp`, `java`, `php`, `ruby`), `status` (`draft`, `sandbox_active`, `review`, `live`, `suspended`), `last_request_at`, `request_count_30d`, `sample_payload_json`.
   - **Verified FKs:** `core_credential` (`core.ApiCredential`, nullable), `rate_limit_policy` (`core.RateLimitPolicy`, nullable), `webhook_trigger` (`documents.DocumentWebhookTrigger`, nullable), `owner` (`accounts.User`).

---

## Belongs to sibling sub-modules (parked, not scoped here)
- API key / OAuth client issuance & hashing, global rate-limit registry, platform connector catalog, platform mapping templates → `0.13` (`core.ApiCredential`, `core.RateLimitPolicy`, `core.ConnectorDefinition`, `core.MappingTemplate`, `core.SyncSchedule` — reused via FK).
- DMS outbound/inbound webhook subscriptions & HMAC delivery history → `13.11` (`documents.DocumentWebhookTrigger` — reused via FK).
- Bulk local file/ZIP upload & import → `13.4` (`documents.DocumentBatchImport`).
- Native mobile capture/push apps → `13.13` Mobile Document Access.
- Contract eSignature execution (DocuSign/Adobe Sign contract lifecycle) → `13.16` Contract Lifecycle Management (CLM).

## Deferred (later passes / integrations)
- **Live external OAuth2 token exchange & HTTP/IMAP/SFTP transport workers** — connector config, encrypted secrets, sync cursors, and dry-run/simulated sync jobs are built now; live outbound network calls to SAP/Salesforce/Graph/Google Drive require Celery workers and external tenant OAuth credentials.
- **Full GraphQL server library (`strawberry`/`graphene`)** — schema introspection preview and query playground UI + REST JSON endpoints ship now; a full GraphQL execution engine can be layered on later without schema changes.
- **Published PyPI/npm SDK packages** — multi-language SDK code snippet generation ships in the Developer Console; external package publishing is out of repo scope.
