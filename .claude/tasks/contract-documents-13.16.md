# Pre-Build Contract — Sub-module 13.16: Contract Lifecycle Management (CLM)

> **Status:** Frozen specification (Phase 3, Step 1) — `apps/documents`
> **Source inputs:** `.claude/tasks/research-documents-13.16.md`, `.claude/tasks/todo.md` (13.16 block, lines 42214–42366), `NavERP.md` (lines 2112–2118)
> **App status:** Existing app (`apps/documents/`). Migrations currently committed through `0031_alter_electronicform_accent_color_and_more.py`. **Next migration: `0032_...`.**
> **Do NOT edit:** `config/settings.py`, `config/urls.py`, any commercial contract sibling (`crm`, `hrm`, `scm`, `procurement`, `sales`, `assets`, `projects`).

---

## 0. Verified Repo Facts, Ownership & Hard Gotchas

1. **Zero collisions verified (`apps/*/models/`):**
   - Class names: `ClmClause`, `ClmContract`, `ClmNegotiationRound`, `ClmObligation` — **0 matches**.
   - Number prefixes: `DCLS`, `DCLM`, `DRED`, `DOBL` — **0 matches**.
   - Reverse accessors (`related_name`s in §2): verified **0 conflicts** via Django `apps.get_model()._meta` against every target model.
   - URL prefixes (`clm/clauses/`, `clm/contracts/`, `clm/negotiations/`, `clm/obligations/`, `clm/execution/`, `clm/dashboard/`) & route names (`clm_*`): **0 matches** in `apps/documents/urls/`.
2. **Global (non-tenant) model gotcha — `accounting.Currency`:**
   - Verified fields on `accounting.Currency`: `id`, `code`, `name`, `symbol`, `is_active` (**NO `tenant` field**).
   - **Rule:** NEVER pass `"currency"` to `reject_foreign(...)` and NEVER check `currency.tenant_id != self.tenant_id` in `Model.clean()`. Filter dropdown queryset to `Currency.objects.filter(is_active=True).order_by("code")` (on edit forms, union with `Q(pk=self.instance.currency_id)` when set so existing selections are not silently dropped).
3. **`AuditLog.action` length gotcha:**
   - Verified `core.AuditLog._meta.get_field("action").max_length == 10`.
   - `write_audit_log(user, obj, action, changes=None, tenant=None)` — exact signature. Every `action` verb MUST be `<= 10` chars (pinned in §6).
4. **Reuse `apps/documents/services/audit.py::log_document_event`:**
   - Do **NOT** create a redundant `_clm_audit.py`.
   - Exact signature: `log_document_event(tenant, action_type, document=None, version=None, actor=None, request=None, details=None, is_success=True, failure_reason="")`.
5. **Commercial contract siblings remain authoritative (soft pointer only — zero hard cross-app FKs):**
   - `crm.ContractDocument` (`CTR`), `hrm.EmploymentContract` (`CTR`), `scm.SupplierContract` (`SC`), `procurement.ContractClause` / `ContractMilestone` (`CAM`/`CMI`), `sales.CustomerContract` (`CCT`) / `ContractObligation` (`OBL`), `assets.AssetLeaseContract` (`ALC`) / `AssetServiceContract` (`ASVC`), `projects.StatementOfWork` (`SOW`) / `SOWAmendment` (`SWA`).
6. **`DocumentSignature` caveat (honesty disclosure):**
   - Verified `documents.DocumentSignature.signer` is a **non-null FK to `AUTH_USER_MODEL`** (internal authenticated users only). Unauthenticated external counterparty signing is **not** stored there; external eSignature envelopes (`docusign`, `adobe_sign`) store metadata only (no live REST/webhook dispatch).
7. **`TenantModelForm` timing caveat (L49):**
   - `TenantModelForm` stores `self.tenant` and does NOT populate `self.instance.tenant_id` before `_post_clean()`. Enforce tenant scoping, uniqueness, `esign_connector.connector_family == "esignature"`, and cycle checks in **both** `Form.clean()` (`TenantUniqueMixin` + `reject_foreign`) and `Model.clean()`.
8. **Allowed `static/css/theme.css` classes (L33 — verified directly):**
   - Badges ONLY: `badge-green`, `badge-red`, `badge-amber`, `badge-info`, `badge-muted`, `badge-slate`. (Never `badge-blue`, `badge-purple`, `badge-orange`, `badge-emerald`, etc.)
   - Stat icons ONLY: `stat-icon green`, `stat-icon orange`, `stat-icon purple`, `stat-icon blue`, `stat-icon slate`, `stat-icon red`.
9. **Honesty rules & `NULL != 0`:**
   - No live LLM/AI drafting calls, no live DocuSign/Adobe Sign REST or webhook calls, no automated outbound email/cron renewal scheduler, no MS Word DOCX track-changes add-in, no public guest signer portal. Disclose metadata/local-only behavior in UI banners and `help_text`.
   - Nullable numeric/date metrics (`turnaround_hours`, `notice_deadline`, `alert_trigger_date`, `days_to_expiry`, `cycle_time_days`, `total_contract_value`, `annual_contract_value`, `financial_exposure`, `avg_turnaround_hours`, `avg_cycle_time_days`) MUST stay `None` when source inputs are absent and render as `—` (never coerced to `0`). `risk_score = 0` explicitly means zero active risk signals detected.
10. **Exact `NavERP.md` lines 2112–2118 bullets:**
    - `Contract Authoring & Assembly`
    - `Negotiation & Redlining`
    - `Contract Execution & eSignature`
    - `Contract Obligation & Compliance`
    - `Contract Repository & Analytics`

---

## 1. Additive Edits to Existing Shared Files (Migration `0032`)

Zero existing tests assert exact choice lengths on either model (`test_audit_reporting_forms.py:165` iterates dynamically over `ACTION_TYPE_CHOICES`; `test_integration_ecosystem_*` only checks `DCON-` prefix). No column widens.

### 1.1 `apps/documents/models/IntegrationEcosystem/DocumentExternalConnectors.py`
Append to `PROVIDER_CHOICES` (`max_length=40` already fits):
```python
        ("docusign", "DocuSign eSignature"),      # len 8
        ("adobe_sign", "Adobe Acrobat Sign"),     # len 10
```
*(No edit needed to `CONNECTOR_FAMILY_CHOICES` — `("esignature", "eSignature")` already exists. Existing `DCON` records count with `connector_family="esignature"` is 0.)*

### 1.2 `apps/documents/models/AuditReporting/DocumentAuditTrails.py`
Append to `ACTION_TYPE_CHOICES` (`max_length=40` already fits; longest value = 26 chars):
```python
        ("contract_created", "Contract Created"),                     # len 16
        ("contract_assembled", "Contract Assembled"),                 # len 18
        ("contract_stage_changed", "Contract Stage Changed"),         # len 22
        ("contract_redline_added", "Contract Redline Added"),         # len 22
        ("contract_sent_for_sign", "Contract Sent for Signature"),    # len 22
        ("contract_executed", "Contract Executed"),                   # len 17
        ("contract_obligation_done", "Contract Obligation Completed"),# len 24
        ("contract_obligation_breach", "Contract Obligation Breached"),# len 26
```
Append to `ACTION_TYPE_CSS` (strictly `theme.css` color-named classes):
```python
        "contract_created": "badge-info",
        "contract_assembled": "badge-green",
        "contract_stage_changed": "badge-info",
        "contract_redline_added": "badge-amber",
        "contract_sent_for_sign": "badge-amber",
        "contract_executed": "badge-green",
        "contract_obligation_done": "badge-green",
        "contract_obligation_breach": "badge-red",
```

---

## 2. Models (`apps/documents/models/ContractLifecycle/`)

All 4 models inherit from `apps.documents.models._base.TenantNumbered` (which provides `tenant` FK `core.Tenant`, `number` `CharField(32, editable=False)` with 5-attempt retry raising `IntegrityError`, `created_at`, `updated_at`). All constraint & index names are `<= 25` chars (`<= 30` limit per L65). All `CharField` choice `max_length` values comfortably exceed their longest choice string.

---

### 2.1 `ClmClause` — `apps/documents/models/ContractLifecycle/ClmClauses.py`
- **`NUMBER_PREFIX = "DCLS"`**
- **Verified FKs:**

| Field | Target | `on_delete` | `null` | `blank` | `related_name` |
|---|---|---|---|---|---|
| `parent_clause` | `"self"` | `SET_NULL` | True | True | `"localized_variants"` |
| `template_section` | `"documents.TemplateSection"` | `SET_NULL` | True | True | `"clm_clauses"` |
| `owner` | `settings.AUTH_USER_MODEL` | `PROTECT` | False | False | `"owned_clm_clauses"` |
| `approved_by` | `settings.AUTH_USER_MODEL` | `SET_NULL` | True | True | `"approved_clm_clauses"` |
| `escalation_role` | `"accounts.Role"` | `SET_NULL` | True | True | `"clm_escalation_clauses"` |

- **Fields:**

| Field | Type & Params | `null` | `blank` | `default` | Notes |
|---|---|---|---|---|---|
| `code` | `CharField(max_length=50)` | False | False | — | Normalized `.strip().upper()` in `save()`; regex `^[A-Z0-9][A-Z0-9_.-]{0,49}$` |
| `title` | `CharField(max_length=200)` | False | False | — | |
| `category` | `CharField(max_length=28, choices=CATEGORY_CHOICES, db_index=True)` | False | False | `"other"` | Longest `"limitation_of_liability"` = 23 |
| `jurisdiction` | `CharField(max_length=80)` | False | True | `""` | e.g., `US-DE`, `UK`, `EU-GDPR` |
| `governing_law` | `CharField(max_length=100)` | False | True | `""` | |
| `applicable_contract_types` | `JSONField` | False | True | `list` | List of valid `ClmContract.CONTRACT_TYPE_CHOICES` keys |
| `preferred_text` | `TextField` | False | False | — | Legal preferred position |
| `fallback_tier_1_text` | `TextField` | False | True | `""` | Pre-approved Tier 1 fallback |
| `fallback_tier_2_text` | `TextField` | False | True | `""` | Pre-approved Tier 2 fallback |
| `walk_away_position` | `TextField` | False | True | `""` | Red-line walk-away boundary |
| `guidance_notes` | `TextField` | False | True | `""` | Negotiator playbook notes |
| `risk_level` | `CharField(max_length=12, choices=RISK_LEVEL_CHOICES, db_index=True)` | False | False | `"low"` | Longest `"critical"` = 8 |
| `deviation_triggers` | `JSONField` | False | True | `dict` | Safe deterministic rule object (see §3.4) |
| `version` | `CharField(max_length=20)` | False | False | `"1.0"` | |
| `status` | `CharField(max_length=20, choices=STATUS_CHOICES, db_index=True)` | False | False | `"draft"` | Longest `"pending_approval"` = 16 |
| `is_pre_approved` | `BooleanField` | False | False | `False` | |
| `is_mandatory` | `BooleanField` | False | False | `False` | |
| `is_locked` | `BooleanField` | False | False | `False` | Blocks edits/delete when True |
| `effective_from` | `DateField` | True | True | `None` | |
| `superseded_at` | `DateTimeField(editable=False)` | True | True | `None` | Stamped when deprecated |
| `usage_count` | `PositiveIntegerField(editable=False)` | False | False | `0` | Incremented atomically via `F()` during assemble |

- **CHOICES:**
  - `CATEGORY_CHOICES`: `("indemnification", "Indemnification")`, `("limitation_of_liability", "Limitation of Liability")`, `("confidentiality", "Confidentiality")`, `("ip_ownership", "IP Ownership")`, `("payment_terms", "Payment Terms")`, `("termination", "Termination")`, `("renewal", "Renewal")`, `("governing_law", "Governing Law")`, `("data_privacy", "Data Privacy")`, `("sla_warranty", "SLA & Warranty")`, `("force_majeure", "Force Majeure")`, `("dispute_resolution", "Dispute Resolution")`, `("compliance_audit", "Compliance & Audit")`, `("insurance", "Insurance")`, `("assignment", "Assignment")`, `("other", "Other")`.
  - `RISK_LEVEL_CHOICES`: `("low", "Low")`, `("medium", "Medium")`, `("high", "High")`, `("critical", "Critical")`.
  - `STATUS_CHOICES`: `("draft", "Draft")`, `("pending_approval", "Pending Approval")`, `("approved", "Approved")`, `("deprecated", "Deprecated")`.
- **Color-named CSS dicts (L33):**
  - `STATUS_CSS = {"draft": "badge-slate", "pending_approval": "badge-amber", "approved": "badge-green", "deprecated": "badge-muted"}`
  - `RISK_CSS = {"low": "badge-green", "medium": "badge-amber", "high": "badge-red", "critical": "badge-red"}`
- **Meta:**
  - `ordering = ["category", "code", "-updated_at"]`
  - `verbose_name = "CLM Clause"`, `verbose_name_plural = "CLM Clauses"`
  - `constraints`:
    - `UniqueConstraint(fields=["tenant", "number"], name="doc_dcls_ten_num_uniq")` (21)
    - `UniqueConstraint(fields=["tenant", "code"], name="doc_dcls_ten_code_uniq")` (22)
  - `indexes`:
    - `Index(fields=["tenant", "status"], name="doc_dcls_tnt_sts_idx")` (20)
    - `Index(fields=["tenant", "category"], name="doc_dcls_tnt_cat_idx")` (20)
    - `Index(fields=["tenant", "risk_level"], name="doc_dcls_tnt_rsk_idx")` (20)
    - `Index(fields=["tenant", "jurisdiction"], name="doc_dcls_tnt_jur_idx")` (20)
    - `Index(fields=["tenant", "owner"], name="doc_dcls_tnt_own_idx")` (20)
- **`clean()`:**
  - Normalize `code = (self.code or "").strip().upper()`; validate matches `CLAUSE_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_.-]{0,49}\Z")`.
  - Validate `applicable_contract_types` is a `list` whose values are in valid contract types (`VALID_CONTRACT_TYPES`).
  - Validate `deviation_triggers` via `validate_deviation_triggers(self.deviation_triggers)`.
  - Tenant check on `parent_clause`, `template_section`, `owner`, `approved_by`, `escalation_role` (when `self.tenant_id` is set).
  - Cycle + self-parent + tenant check via `validate_no_cycle(self, "parent_clause", label="clause")`.
- **`save()`:**
  - Uppercase/strip `self.code` before calling `super().save(*args, **kwargs)`.
- **Properties / methods:**
  - `status_badge` → `STATUS_CSS.get(self.status, "badge-slate")`
  - `risk_badge` → `RISK_CSS.get(self.risk_level, "badge-slate")`
  - `has_fallbacks` → `bool(self.fallback_tier_1_text or self.fallback_tier_2_text)`
  - `get_position_text(tier)` → `"preferred"` returns `self.preferred_text`; `"fallback_tier_1"` / `"fallback_tier_2"` / `"walk_away"` return that field's exact text (or `""` if unconfigured — never fabricates wording).
  - `__str__()` → `f"{self.number} — {self.code} ({self.title})"`

---

### 2.2 `ClmContract` — `apps/documents/models/ContractLifecycle/ClmContracts.py`
- **`NUMBER_PREFIX = "DCLM"`**
- **Verified FKs:**

| Field | Target | `on_delete` | `null` | `blank` | `related_name` |
|---|---|---|---|---|---|
| `parent_contract` | `"self"` | `SET_NULL` | True | True | `"child_contracts"` |
| `document` | `"documents.Document"` | `SET_NULL` | True | True | `"clm_contracts"` |
| `active_version` | `"documents.DocumentVersion"` | `SET_NULL` | True | True | `"clm_active_contracts"` |
| `template` | `"documents.DocumentTemplate"` | `SET_NULL` | True | True | `"clm_contracts"` |
| `draft` | `"documents.DocumentDraft"` | `SET_NULL` | True | True | `"clm_contracts"` |
| `intake_submission` | `"documents.ElectronicFormSubmission"` | `SET_NULL` | True | True | `"clm_contracts"` |
| `approval_workflow` | `"documents.DocumentApprovalWorkflow"` | `SET_NULL` | True | True | `"clm_contracts"` |
| `esign_connector` | `"documents.DocumentExternalConnector"` | `SET_NULL` | True | True | `"clm_esign_contracts"` |
| `certificate_document` | `"documents.Document"` | `SET_NULL` | True | True | `"clm_certificate_contracts"` |
| `counterparty` | `"core.Party"` | `PROTECT` | False | False | `"clm_contracts"` |
| `org_unit` | `"core.OrgUnit"` | `SET_NULL` | True | True | `"clm_contracts"` |
| `owner` | `settings.AUTH_USER_MODEL` | `PROTECT` | False | False | `"owned_clm_contracts"` |
| `legal_counsel` | `settings.AUTH_USER_MODEL` | `SET_NULL` | True | True | `"legal_counsel_clm_contracts"` |
| `currency` | `"accounting.Currency"` *(GLOBAL — no `tenant`!)* | `SET_NULL` | True | True | `"clm_contracts"` |
| `payment_term` | `"accounting.PaymentTerm"` | `SET_NULL` | True | True | `"clm_contracts"` |

- **Fields:**

| Field | Type & Params | `null` | `blank` | `default` | Notes |
|---|---|---|---|---|---|
| `title` | `CharField(max_length=255)` | False | False | — | |
| `contract_type` | `CharField(max_length=24, choices=CONTRACT_TYPE_CHOICES, db_index=True)` | False | False | `"msa"` | Longest `"procurement_supply"` = 18 |
| `direction` | `CharField(max_length=16, choices=DIRECTION_CHOICES, db_index=True)` | False | False | `"buy_side"` | Longest `"sell_side"` = 9 |
| `lifecycle_stage` | `CharField(max_length=24, choices=LIFECYCLE_STAGE_CHOICES, db_index=True)` | False | False | `"draft"` | Longest `"pending_signature"` = 17 |
| `execution_method` | `CharField(max_length=16, choices=EXECUTION_METHOD_CHOICES, db_index=True)` | False | False | `"native_dms"` | Longest `"native_dms"`/`"adobe_sign"` = 10 |
| `external_envelope_id` | `CharField(max_length=128)` | False | True | `""` | Provider envelope ID (metadata only) |
| `external_envelope_status` | `CharField(max_length=16, choices=ENVELOPE_STATUS_CHOICES, db_index=True)` | False | False | `"not_sent"` | Longest `"delivered"`/`"completed"` = 9 |
| `external_signing_url` | `URLField(max_length=500)` | False | True | `""` | Validated `http`/`https` only |
| `governing_law` | `CharField(max_length=100)` | False | True | `""` | |
| `jurisdiction` | `CharField(max_length=80)` | False | True | `""` | |
| `total_contract_value` | `DecimalField(max_digits=18, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])` | True | True | `None` | `NULL != 0` |
| `annual_contract_value` | `DecimalField(max_digits=18, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])` | True | True | `None` | `NULL != 0` |
| `effective_date` | `DateField` | True | True | `None` | |
| `expiration_date` | `DateField` | True | True | `None` | Must be `>= effective_date` |
| `term_type` | `CharField(max_length=16, choices=TERM_TYPE_CHOICES)` | False | False | `"fixed"` | Longest `"auto_renewing"` = 13 |
| `auto_renew` | `BooleanField` | False | False | `False` | |
| `renewal_term_months` | `PositiveIntegerField` | True | True | `None` | |
| `renewal_notice_days` | `PositiveIntegerField` | False | False | `30` | |
| `notice_deadline` | `DateField(editable=False)` | True | True | `None` | Computed on `save()`; `None` if `expiration_date` is None or `term_type == "evergreen"` |
| `risk_score` | `PositiveSmallIntegerField(editable=False, validators=[MaxValueValidator(100)])` | False | False | `0` | Deterministically recomputed `0..100` |
| `risk_tier` | `CharField(max_length=12, choices=RISK_TIER_CHOICES, editable=False, db_index=True)` | False | False | `"low"` | Derived from `risk_score` |
| `selected_clauses_json` | `JSONField` | False | True | `list` | Snapshot list of `{clause_id, number, code, title, version, tier, text_excerpt}` |
| `assembly_notes` | `TextField` | False | True | `""` | Notes / assembly summary |
| `termination_reason` | `TextField` | False | True | `""` | Written via transition POST action |
| `source_module` | `CharField(max_length=16, choices=SOURCE_MODULE_CHOICES)` | False | False | `"none"` | Soft pointer only; longest `"procurement"` = 11 |
| `source_ref_number` | `CharField(max_length=64)` | False | True | `""` | e.g., `SC-00012` |
| `submitted_for_review_at` | `DateTimeField(editable=False)` | True | True | `None` | Cycle-time timestamp |
| `negotiation_started_at` | `DateTimeField(editable=False)` | True | True | `None` | Cycle-time timestamp |
| `approved_at` | `DateTimeField(editable=False)` | True | True | `None` | Cycle-time timestamp |
| `sent_for_signature_at` | `DateTimeField(editable=False)` | True | True | `None` | Cycle-time timestamp |
| `executed_at` | `DateTimeField(editable=False)` | True | True | `None` | Cycle-time timestamp |
| `terminated_at` | `DateTimeField(editable=False)` | True | True | `None` | Cycle-time timestamp |

- **CHOICES:**
  - `CONTRACT_TYPE_CHOICES`: `("msa", "Master Services Agreement")`, `("sow", "Statement of Work")`, `("nda", "Non-Disclosure Agreement")`, `("dpa", "Data Processing Agreement")`, `("sla", "Service Level Agreement")`, `("saas_subscription", "SaaS Subscription")`, `("procurement_supply", "Procurement & Supply")`, `("service_agreement", "Service Agreement")`, `("lease", "Lease Agreement")`, `("employment", "Employment Contract")`, `("partnership", "Partnership Agreement")`, `("amendment", "Amendment")`, `("renewal", "Renewal")`, `("other", "Other")`.
  - `DIRECTION_CHOICES`: `("buy_side", "Buy-Side")`, `("sell_side", "Sell-Side")`, `("mutual", "Mutual")`, `("internal", "Internal")`.
  - `LIFECYCLE_STAGE_CHOICES`: `("draft", "Draft")`, `("internal_review", "Internal Review")`, `("negotiation", "Negotiation")`, `("pending_approval", "Pending Approval")`, `("pending_signature", "Pending Signature")`, `("executed", "Executed")`, `("active", "Active")`, `("expiring_soon", "Expiring Soon")`, `("renewed", "Renewed")`, `("terminated", "Terminated")`, `("expired", "Expired")`, `("archived", "Archived")`.
  - `EXECUTION_METHOD_CHOICES`: `("native_dms", "Native DMS (Internal Signers Only)")`, `("docusign", "DocuSign eSignature (Metadata)")`, `("adobe_sign", "Adobe Acrobat Sign (Metadata)")`, `("wet_ink", "Wet Ink / Offline")`.
  - `ENVELOPE_STATUS_CHOICES`: `("not_sent", "Not Sent")`, `("draft", "Draft")`, `("sent", "Sent")`, `("delivered", "Delivered")`, `("signed", "Signed")`, `("completed", "Completed")`, `("declined", "Declined")`, `("voided", "Voided")`.
  - `TERM_TYPE_CHOICES`: `("fixed", "Fixed Term")`, `("evergreen", "Evergreen")`, `("auto_renewing", "Auto-Renewing")`.
  - `RISK_TIER_CHOICES`: `("low", "Low")`, `("medium", "Medium")`, `("high", "High")`, `("critical", "Critical")`.
  - `SOURCE_MODULE_CHOICES`: `("none", "None (DMS Native)")`, `("crm", "CRM")`, `("scm", "SCM")`, `("procurement", "Procurement")`, `("sales", "Sales")`, `("hrm", "HRM")`, `("assets", "Assets")`, `("projects", "Projects")`, `("external", "External Legacy")`.
- **Color-named CSS dicts (L33):**
  - `STAGE_CSS = {"draft": "badge-slate", "internal_review": "badge-info", "negotiation": "badge-amber", "pending_approval": "badge-amber", "pending_signature": "badge-amber", "executed": "badge-green", "active": "badge-green", "expiring_soon": "badge-amber", "renewed": "badge-green", "terminated": "badge-red", "expired": "badge-muted", "archived": "badge-muted"}`
  - `ENVELOPE_CSS = {"not_sent": "badge-muted", "draft": "badge-slate", "sent": "badge-info", "delivered": "badge-info", "signed": "badge-amber", "completed": "badge-green", "declined": "badge-red", "voided": "badge-muted"}`
  - `RISK_CSS = {"low": "badge-green", "medium": "badge-amber", "high": "badge-red", "critical": "badge-red"}`
  - `DIRECTION_CSS = {"buy_side": "badge-info", "sell_side": "badge-green", "mutual": "badge-slate", "internal": "badge-muted"}`
- **Meta:**
  - `ordering = ["-updated_at", "-id"]`
  - `verbose_name = "CLM Contract"`, `verbose_name_plural = "CLM Contracts"`
  - `constraints`:
    - `UniqueConstraint(fields=["tenant", "number"], name="doc_dclm_ten_num_uniq")` (21)
  - `indexes`:
    - `Index(fields=["tenant", "lifecycle_stage"], name="doc_dclm_tnt_stg_idx")` (20)
    - `Index(fields=["tenant", "contract_type"], name="doc_dclm_tnt_typ_idx")` (20)
    - `Index(fields=["tenant", "direction"], name="doc_dclm_tnt_dir_idx")` (20)
    - `Index(fields=["tenant", "expiration_date"], name="doc_dclm_tnt_exp_idx")` (20)
    - `Index(fields=["tenant", "notice_deadline"], name="doc_dclm_tnt_ntc_idx")` (20)
    - `Index(fields=["tenant", "counterparty"], name="doc_dclm_tnt_cpy_idx")` (20)
    - `Index(fields=["tenant", "external_envelope_status"], name="doc_dclm_tnt_env_idx")` (20)
    - `Index(fields=["tenant", "owner"], name="doc_dclm_tnt_own_idx")` (20)
    - `Index(fields=["tenant", "risk_tier"], name="doc_dclm_tnt_rsk_idx")` (20)
    - `Index(fields=["tenant", "-updated_at"], name="doc_dclm_tnt_upd_idx")` (20)
- **`clean()`:**
  - Date order: if `effective_date` and `expiration_date` and `expiration_date < effective_date` → error on `expiration_date`.
  - Safe URL: if `external_signing_url`, call `validate_safe_http_url(self.external_signing_url)` (raises `ValidationError` on non-`http`/`https`).
  - Version-Document consistency: if `active_version_id`: require `document_id` present AND `active_version.document_id == document_id`.
  - `esign_connector` family guard: if `esign_connector_id` and `esign_connector.connector_family != "esignature"` → error on `esign_connector`.
  - `source_module` guard: if `source_module == "none"` and `(source_ref_number or "").strip()` → error on `source_ref_number` (`"Select a source module before specifying a reference number."`).
  - `selected_clauses_json` must be a `list`.
  - Cycle + self-parent + tenant guard via `validate_no_cycle(self, "parent_contract", label="contract")`.
  - Tenant check on ALL tenant-owned FKs (`parent_contract`, `document`, `active_version`, `template`, `draft`, `intake_submission`, `approval_workflow`, `esign_connector`, `certificate_document`, `counterparty`, `org_unit`, `owner`, `legal_counsel`, `payment_term`). **Explicitly EXCLUDE global `currency`!**
- **`save()`:**
  - Compute `self.notice_deadline = compute_notice_deadline(self.expiration_date, self.renewal_notice_days, term_type=self.term_type)`.
  - Ensure `self.risk_tier = risk_tier_from_score(self.risk_score)`.
  - Do NOT query reverse relations inside `save()` (call `recompute_contract_risk(contract, save=True)` explicitly from views/services after child mutations).
- **Properties (`NULL != 0`):**
  - `stage_badge`, `envelope_badge`, `risk_badge`, `direction_badge`
  - `days_to_expiry` → `int | None` (`(expiration_date - timezone.localdate()).days` if `expiration_date` else `None`)
  - `is_expiring_soon` → `bool` (`True` if `expiration_date` and `0 <= days_to_expiry <= 60` and `lifecycle_stage` in `("executed", "active", "expiring_soon")`)
  - `in_notice_window` → `bool` (`True` if `notice_deadline` and `expiration_date` and `notice_deadline <= timezone.localdate() <= expiration_date` and `lifecycle_stage` in `("executed", "active", "expiring_soon")`)
  - `cycle_time_days` → `Decimal | None` (`round((executed_at - created_at).total_seconds() / 86400, 1)` when `executed_at` and `created_at` set, else `None` — never `0` when unexecuted!)
  - `__str__()` → `f"{self.number} — {self.title}"`

---

### 2.3 `ClmNegotiationRound` — `apps/documents/models/ContractLifecycle/ClmNegotiationRounds.py`
- **`NUMBER_PREFIX = "DRED"`**
- **Verified FKs:**

| Field | Target | `on_delete` | `null` | `blank` | `related_name` |
|---|---|---|---|---|---|
| `contract` | `"documents.ClmContract"` | `CASCADE` | False | False | `"negotiation_rounds"` |
| `clause` | `"documents.ClmClause"` | `SET_NULL` | True | True | `"negotiation_rounds"` |
| `counterparty_party` | `"core.Party"` | `SET_NULL` | True | True | `"clm_negotiation_rounds"` |
| `submitted_by` | `settings.AUTH_USER_MODEL` | `SET_NULL` | True | True | `"submitted_clm_rounds"` |
| `decided_by` | `settings.AUTH_USER_MODEL` | `SET_NULL` | True | True | `"decided_clm_rounds"` |
| `base_version` | `"documents.DocumentVersion"` | `SET_NULL` | True | True | `"clm_base_rounds"` |
| `revised_version` | `"documents.DocumentVersion"` | `SET_NULL` | True | True | `"clm_revised_rounds"` |
| `share` | `"documents.DocumentShare"` | `SET_NULL` | True | True | `"clm_negotiation_rounds"` |
| `approval_workflow` | `"documents.DocumentApprovalWorkflow"` | `SET_NULL` | True | True | `"clm_negotiation_rounds"` |
| `review_comment` | `"documents.DocumentReviewComment"` | `SET_NULL` | True | True | `"clm_negotiation_rounds"` |

- **Fields:**

| Field | Type & Params | `null` | `blank` | `default` | Notes |
|---|---|---|---|---|---|
| `round_number` | `PositiveIntegerField(editable=False)` | False | False | `0` | Auto-assigned `max+1` per `(tenant, contract)` under `select_for_update()` |
| `party_turn` | `CharField(max_length=16, choices=PARTY_TURN_CHOICES, db_index=True)` | False | False | `"internal"` | Longest `"counterparty"` = 12 |
| `title` | `CharField(max_length=200)` | False | False | — | |
| `counterparty_contact_name` | `CharField(max_length=150)` | False | True | `""` | |
| `counterparty_contact_email` | `EmailField(max_length=254)` | False | True | `""` | |
| `playbook_position_used` | `CharField(max_length=24, choices=PLAYBOOK_POSITION_CHOICES, db_index=True)` | False | False | `"standard"` | Longest `"custom_deviation"`/`"walk_away_breach"` = 16 |
| `deviation_risk` | `CharField(max_length=12, choices=RISK_LEVEL_CHOICES, db_index=True)` | False | False | `"low"` | Longest `"critical"` = 8 |
| `baseline_text` | `TextField` | False | True | `""` | Falls back to `base_version.extracted_text` for diff |
| `proposed_text` | `TextField` | False | True | `""` | Falls back to `revised_version.extracted_text` for diff |
| `diff_summary` | `TextField(editable=False)` | False | True | `""` | Bounded `difflib.unified_diff` output (auto-computed) |
| `change_rationale` | `TextField` | False | True | `""` | |
| `status` | `CharField(max_length=28, choices=STATUS_CHOICES, db_index=True)` | False | False | `"open"` | Longest `"counterparty_response"` = 21 |
| `opened_at` | `DateTimeField(default=timezone.now, editable=False)` | False | False | `timezone.now` | |
| `responded_at` | `DateTimeField(editable=False)` | True | True | `None` | |
| `turnaround_hours` | `DecimalField(max_digits=10, decimal_places=2, editable=False)` | True | True | `None` | `NULL != 0` when `responded_at` is None |
| `decision_notes` | `TextField` | False | True | `""` | Written via decision POST action |

- **CHOICES:**
  - `PARTY_TURN_CHOICES`: `("internal", "Internal Legal")`, `("counterparty", "Counterparty")`.
  - `PLAYBOOK_POSITION_CHOICES`: `("standard", "Standard / Preferred")`, `("fallback_tier_1", "Fallback Tier 1")`, `("fallback_tier_2", "Fallback Tier 2")`, `("custom_deviation", "Custom Deviation")`, `("walk_away_breach", "Walk-Away Breach")`.
  - `RISK_LEVEL_CHOICES`: `("low", "Low")`, `("medium", "Medium")`, `("high", "High")`, `("critical", "Critical")`.
  - `STATUS_CHOICES`: `("open", "Open")`, `("internal_review", "Internal Review")`, `("sent_to_counterparty", "Sent to Counterparty")`, `("counterparty_response", "Counterparty Response")`, `("accepted", "Accepted")`, `("rejected", "Rejected")`, `("superseded", "Superseded")`.
- **Color-named CSS dicts (L33):**
  - `STATUS_CSS = {"open": "badge-info", "internal_review": "badge-amber", "sent_to_counterparty": "badge-amber", "counterparty_response": "badge-info", "accepted": "badge-green", "rejected": "badge-red", "superseded": "badge-muted"}`
  - `POSITION_CSS = {"standard": "badge-green", "fallback_tier_1": "badge-info", "fallback_tier_2": "badge-amber", "custom_deviation": "badge-amber", "walk_away_breach": "badge-red"}`
  - `RISK_CSS = {"low": "badge-green", "medium": "badge-amber", "high": "badge-red", "critical": "badge-red"}`
- **Meta:**
  - `ordering = ["contract", "-round_number", "-id"]`
  - `verbose_name = "CLM Negotiation Round"`, `verbose_name_plural = "CLM Negotiation Rounds"`
  - `constraints`:
    - `UniqueConstraint(fields=["tenant", "number"], name="doc_dred_ten_num_uniq")` (21)
    - `UniqueConstraint(fields=["tenant", "contract", "round_number"], name="doc_dred_tnt_ctr_rnd_uniq")` (25)
  - `indexes`:
    - `Index(fields=["tenant", "contract"], name="doc_dred_tnt_ctr_idx")` (20)
    - `Index(fields=["tenant", "status"], name="doc_dred_tnt_sts_idx")` (20)
    - `Index(fields=["tenant", "party_turn"], name="doc_dred_tnt_trn_idx")` (20)
    - `Index(fields=["tenant", "deviation_risk"], name="doc_dred_tnt_rsk_idx")` (20)
    - `Index(fields=["tenant", "-opened_at"], name="doc_dred_tnt_opn_idx")` (20)
- **`clean()`:**
  - Tenant check on ALL FKs (`contract`, `clause`, `counterparty_party`, `submitted_by`, `decided_by`, `base_version`, `revised_version`, `share`, `approval_workflow`, `review_comment`).
  - Document consistency when `contract.document_id` is set: `base_version.document_id`, `revised_version.document_id`, `share.document_id` (if set), `approval_workflow.document_id` (if set), and `review_comment.document_id` (if set) MUST equal `contract.document_id`.
  - If `responded_at` and `opened_at` and `responded_at < opened_at` → error on `responded_at`.
- **`save()`:**
  - If `not self.round_number` and `self.tenant_id` and `self.contract_id`: inside `transaction.atomic()`, compute `(ClmNegotiationRound.objects.filter(tenant_id=self.tenant_id, contract_id=self.contract_id).aggregate(m=Max("round_number"))["m"] or 0) + 1`. (Views also lock the parent `ClmContract` with `select_for_update()` to eliminate races.)
  - Compute `self.diff_summary` via `compute_redline_diff(baseline_src, proposed_src)["diff_text"]` where `baseline_src = self.baseline_text or (self.base_version.extracted_text if self.base_version_id and self.base_version else "")` and `proposed_src = self.proposed_text or (self.revised_version.extracted_text if self.revised_version_id and self.revised_version else "")`.
  - Compute `self.turnaround_hours = compute_turnaround_hours(self.opened_at, self.responded_at)` (`None` if `responded_at` is None — `NULL != 0`!).
- **Properties:** `status_badge`, `position_badge`, `risk_badge`, `is_closed` (`status in ("accepted", "rejected", "superseded")`), `__str__()` → `f"{self.number} — Round {self.round_number}: {self.title}"`.

---

### 2.4 `ClmObligation` — `apps/documents/models/ContractLifecycle/ClmObligations.py`
- **`NUMBER_PREFIX = "DOBL"`**
- **Verified FKs:**

| Field | Target | `on_delete` | `null` | `blank` | `related_name` |
|---|---|---|---|---|---|
| `contract` | `"documents.ClmContract"` | `CASCADE` | False | False | `"obligations"` |
| `clause` | `"documents.ClmClause"` | `SET_NULL` | True | True | `"obligations"` |
| `owner` | `settings.AUTH_USER_MODEL` | `SET_NULL` | True | True | `"owned_clm_obligations"` |
| `owner_role` | `"accounts.Role"` | `SET_NULL` | True | True | `"clm_role_obligations"` |
| `org_unit` | `"core.OrgUnit"` | `SET_NULL` | True | True | `"clm_obligations"` |
| `currency` | `"accounting.Currency"` *(GLOBAL — no `tenant`!)* | `SET_NULL` | True | True | `"clm_obligations"` |
| `completed_by` | `settings.AUTH_USER_MODEL` | `SET_NULL` | True | True | `"completed_clm_obligations"` |
| `evidence_document` | `"documents.Document"` | `SET_NULL` | True | True | `"clm_evidence_obligations"` |
| `task` | `"documents.DocumentTask"` | `SET_NULL` | True | True | `"clm_obligations"` |

- **Fields:**

| Field | Type & Params | `null` | `blank` | `default` | Notes |
|---|---|---|---|---|---|
| `title` | `CharField(max_length=200)` | False | False | — | |
| `description` | `TextField` | False | True | `""` | |
| `obligation_type` | `CharField(max_length=32, choices=OBLIGATION_TYPE_CHOICES, db_index=True)` | False | False | `"deliverable"` | Longest `"penalty_liquidated_damages"` = 26 |
| `responsible_party` | `CharField(max_length=16, choices=RESPONSIBLE_PARTY_CHOICES, db_index=True)` | False | False | `"internal"` | Longest `"counterparty"` = 12 |
| `frequency` | `CharField(max_length=20, choices=FREQUENCY_CHOICES)` | False | False | `"one_time"` | Longest `"event_triggered"` = 15 |
| `due_date` | `DateField(db_index=True)` | True | True | `None` | |
| `next_review_date` | `DateField` | True | True | `None` | |
| `notice_lead_days` | `PositiveIntegerField` | False | False | `15` | |
| `alert_trigger_date` | `DateField(editable=False, db_index=True)` | True | True | `None` | Computed `due_date - notice_lead_days`; `None` if `due_date` is None |
| `sla_metric_target` | `CharField(max_length=120)` | False | True | `""` | |
| `sla_actual_value` | `CharField(max_length=120)` | False | True | `""` | |
| `financial_exposure` | `DecimalField(max_digits=18, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])` | True | True | `None` | `NULL != 0` |
| `risk_level` | `CharField(max_length=12, choices=RISK_LEVEL_CHOICES, db_index=True)` | False | False | `"low"` | |
| `status` | `CharField(max_length=16, choices=STATUS_CHOICES, db_index=True)` | False | False | `"pending"` | Longest `"in_progress"` = 11 |
| `completed_at` | `DateTimeField(editable=False)` | True | True | `None` | |
| `recurrence_count` | `PositiveIntegerField(editable=False)` | False | False | `0` | |
| `evidence_notes` | `TextField` | False | True | `""` | |
| `notes` | `TextField` | False | True | `""` | |

- **CHOICES:**
  - `OBLIGATION_TYPE_CHOICES`: `("deliverable", "Deliverable")`, `("payment_milestone", "Payment Milestone")`, `("renewal_notice", "Renewal Notice")`, `("auto_renewal_opt_out", "Auto-Renewal Opt-Out")`, `("sla_target", "SLA Target")`, `("regulatory_compliance", "Regulatory Compliance")`, `("insurance_cert", "Insurance Certificate")`, `("audit_report", "Audit Report")`, `("confidentiality_return", "Confidentiality / Data Return")`, `("price_uplift_cap", "Price Uplift Cap")`, `("penalty_liquidated_damages", "Penalty / Liquidated Damages")`, `("other", "Other")`.
  - `RESPONSIBLE_PARTY_CHOICES`: `("internal", "Internal")`, `("counterparty", "Counterparty")`, `("mutual", "Mutual")`.
  - `FREQUENCY_CHOICES`: `("one_time", "One-Time")`, `("monthly", "Monthly")`, `("quarterly", "Quarterly")`, `("semi_annual", "Semi-Annual")`, `("annual", "Annual")`, `("event_triggered", "Event-Triggered")`.
  - `RISK_LEVEL_CHOICES`: `("low", "Low")`, `("medium", "Medium")`, `("high", "High")`, `("critical", "Critical")`.
  - `STATUS_CHOICES`: `("pending", "Pending")`, `("in_progress", "In Progress")`, `("at_risk", "At Risk")`, `("completed", "Completed")`, `("breached", "Breached")`, `("waived", "Waived")`, `("superseded", "Superseded")`.
- **Color-named CSS dicts (L33):**
  - `STATUS_CSS = {"pending": "badge-slate", "in_progress": "badge-info", "at_risk": "badge-amber", "completed": "badge-green", "breached": "badge-red", "waived": "badge-muted", "superseded": "badge-muted"}`
  - `RISK_CSS = {"low": "badge-green", "medium": "badge-amber", "high": "badge-red", "critical": "badge-red"}`
  - `TYPE_CSS = {"deliverable": "badge-info", "payment_milestone": "badge-green", "renewal_notice": "badge-amber", "auto_renewal_opt_out": "badge-amber", "sla_target": "badge-info", "regulatory_compliance": "badge-amber", "insurance_cert": "badge-slate", "audit_report": "badge-slate", "confidentiality_return": "badge-amber", "price_uplift_cap": "badge-info", "penalty_liquidated_damages": "badge-red", "other": "badge-muted"}`
- **Meta:**
  - `ordering = ["due_date", "-risk_level", "-id"]`
  - `verbose_name = "CLM Obligation"`, `verbose_name_plural = "CLM Obligations"`
  - `constraints`:
    - `UniqueConstraint(fields=["tenant", "number"], name="doc_dobl_ten_num_uniq")` (21)
  - `indexes`:
    - `Index(fields=["tenant", "contract"], name="doc_dobl_tnt_ctr_idx")` (20)
    - `Index(fields=["tenant", "status"], name="doc_dobl_tnt_sts_idx")` (20)
    - `Index(fields=["tenant", "due_date"], name="doc_dobl_tnt_due_idx")` (20)
    - `Index(fields=["tenant", "alert_trigger_date"], name="doc_dobl_tnt_alt_idx")` (20)
    - `Index(fields=["tenant", "obligation_type"], name="doc_dobl_tnt_typ_idx")` (20)
    - `Index(fields=["tenant", "owner"], name="doc_dobl_tnt_own_idx")` (20)
    - `Index(fields=["tenant", "risk_level"], name="doc_dobl_tnt_rsk_idx")` (20)
- **`clean()`:**
  - Tenant check on ALL tenant-owned FKs (`contract`, `clause`, `owner`, `owner_role`, `org_unit`, `completed_by`, `evidence_document`, `task`). **Explicitly EXCLUDE global `currency`!**
- **`save()`:**
  - Compute `self.alert_trigger_date = compute_alert_trigger_date(self.due_date, self.notice_lead_days)` (`None` if `due_date` is None).
- **Properties (`OPEN_STATUSES = ("pending", "in_progress", "at_risk")`):**
  - `status_badge`, `risk_badge`, `type_badge`
  - `is_overdue` → `bool(self.due_date and self.status in OPEN_STATUSES and self.due_date < timezone.localdate())`
  - `is_due_soon` → `bool(self.due_date and self.status in OPEN_STATUSES and timezone.localdate() <= self.due_date <= timezone.localdate() + timedelta(days=30))`
  - `in_alert_window` → `bool(self.alert_trigger_date and self.due_date and self.status in OPEN_STATUSES and self.alert_trigger_date <= timezone.localdate() <= self.due_date)`
  - `__str__()` → `f"{self.number} — {self.title}"`

---

## 3. Pure-Logic Service Module (`apps/documents/services/contract_lifecycle.py`)

Zero Django `Template(...)`, zero `eval()`/`exec()`, zero catastrophic regex, strict DoS bounds. No imports from `apps.documents.views.*`.

### 3.1 Constants & Limits
```python
MAX_DIFF_CHARS = 50_000
MAX_DIFF_LINES = 2_000
MAX_ASSEMBLED_CHARS = 250_000
MAX_CYCLE_DEPTH = 50
MAX_TRIGGER_ITEMS = 50
MAX_TRIGGER_STRING_LEN = 200
MAX_CSV_ROWS = 10_000

CLAUSE_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_.-]{0,49}\Z")
TOKEN_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")
ALLOWED_HTTP_SCHEMES = frozenset({"http", "https"})
SUPPORTED_THRESHOLD_OPS = frozenset({"gt", "gte", "lt", "lte"})
```

### 3.2 State Machine Dictionaries
- **`ALLOWED_CLAUSE_TRANSITIONS`**:
  - `"draft"`: `("pending_approval", "approved", "deprecated")`
  - `"pending_approval"`: `("approved", "draft", "deprecated")`
  - `"approved"`: `("deprecated",)`
  - `"deprecated"`: `("draft",)`
- **`ALLOWED_STAGE_TRANSITIONS`**:
  - `"draft"`: `("internal_review", "negotiation", "terminated", "archived")`
  - `"internal_review"`: `("draft", "negotiation", "pending_approval", "terminated")`
  - `"negotiation"`: `("internal_review", "pending_approval", "terminated")`
  - `"pending_approval"`: `("negotiation", "pending_signature", "terminated")`
  - `"pending_signature"`: `("pending_approval", "executed", "terminated")`
  - `"executed"`: `("active", "terminated", "archived")`
  - `"active"`: `("expiring_soon", "renewed", "terminated", "expired", "archived")`
  - `"expiring_soon"`: `("active", "renewed", "terminated", "expired", "archived")`
  - `"renewed"`: `("active", "archived")`
  - `"terminated"`: `("archived",)`
  - `"expired"`: `("renewed", "archived")`
  - `"archived"`: `()` *(terminal)*
  - **Admin-only stages:** `"terminated"`, `"archived"` (require `tenant_admin_required` / admin check in view).
- **`ALLOWED_ENVELOPE_TRANSITIONS`**:
  - `"not_sent"`: `("draft", "sent", "voided")`
  - `"draft"`: `("sent", "voided")`
  - `"sent"`: `("delivered", "signed", "completed", "declined", "voided")`
  - `"delivered"`: `("signed", "completed", "declined", "voided")`
  - `"signed"`: `("completed", "declined", "voided")`
  - `"declined"`: `("draft", "sent", "voided")`
  - `"voided"`: `("draft",)`
  - `"completed"`: `()` *(terminal)*
- **`ALLOWED_ROUND_TRANSITIONS`**:
  - `"open"`: `("internal_review", "sent_to_counterparty", "accepted", "rejected", "superseded")`
  - `"internal_review"`: `("sent_to_counterparty", "accepted", "rejected", "superseded")`
  - `"sent_to_counterparty"`: `("counterparty_response", "accepted", "rejected", "superseded")`
  - `"counterparty_response"`: `("internal_review", "accepted", "rejected", "superseded")`
  - `"accepted"`: `()`, `"rejected"`: `()`, `"superseded"`: `()` *(terminal)*
- **`ALLOWED_OBLIGATION_TRANSITIONS`**:
  - `"pending"`: `("in_progress", "at_risk", "completed", "breached", "waived", "superseded")`
  - `"in_progress"`: `("at_risk", "completed", "breached", "waived", "superseded")`
  - `"at_risk"`: `("in_progress", "completed", "breached", "waived", "superseded")`
  - `"breached"`: `("in_progress", "completed", "waived", "superseded")`
  - `"completed"`: `()`, `"waived"`: `()`, `"superseded"`: `()` *(terminal)*

### 3.3 Exact Function Signatures & Contracts
1. **`validate_safe_http_url(url: str) -> str`**
   - Allows blank `""`. Rejects control chars (`ord(c) < 32` or `127`), protocol-relative `//`, backslashes, and any scheme not in `{"http", "https"}` or missing `netloc` (rejects `javascript:`, `vbscript:`, `data:`, `file:`, relative paths). Raises `django.core.exceptions.ValidationError`.
2. **`csv_safe(val) -> str`**
   - Returns `""` if `None`; prefixes leading `'` if string starts with `("\t", "\r", "\n")` or `.lstrip()` starts with `("=", "+", "-", "@")`.
3. **`validate_no_cycle(instance, parent_field: str, *, label: str = "record", max_depth: int = MAX_CYCLE_DEPTH) -> None`**
   - Walks ancestor FK `getattr(node, parent_field)` using `seen = {instance.pk}` (when `instance.pk` set) and `steps < max_depth`.
   - Raises `ValidationError({parent_field: ...})` on: (a) self-parent, (b) cross-tenant parent (`node.tenant_id != instance.tenant_id`), (c) cycle (`node.pk in seen`), or (d) depth `> max_depth`.
4. **`validate_deviation_triggers(triggers) -> tuple[bool, list[str]]`**
   - Allows `None`, `{}`, or `dict` with ONLY allowlisted keys:
     - `forbidden_terms`: list of non-empty strings (max `MAX_TRIGGER_ITEMS` items, each `<= MAX_TRIGGER_STRING_LEN` chars).
     - `required_jurisdictions`: list of non-empty strings (max `MAX_TRIGGER_ITEMS`).
     - `numeric_thresholds`: list of dicts `{metric, operator, value, label?}` where `operator` in `{"gt", "gte", "lt", "lte"}` and `value` parses cleanly as finite `Decimal`.
     - `requires_escalation_on_deviation`: bool.
   - Rejects unknown keys, regex patterns, non-dict payloads, invalid operators, or non-numeric threshold values.
5. **`evaluate_deviation_triggers(clause, text: str, context: dict | None = None) -> dict`**
   - Deterministic, **no `eval()` / `exec()` / regex**.
   - Checks: case-insensitive substring hits for `forbidden_terms` against `text`, jurisdiction mismatch if `required_jurisdictions` set and `context.get("jurisdiction")` not in list (upper/stripped), `numeric_thresholds` comparing `Decimal(str(context[metric]))` with `op`, and `clause.is_mandatory` presence hint if `context.get("clause_missing")` is True.
   - Returns `{"triggered": bool, "severity": "low"|"medium"|"high"|"critical", "flags": list[dict], "requires_escalation": bool}`.
6. **`compute_redline_diff(baseline_text: str, proposed_text: str) -> dict`**
   - Truncates each input to `MAX_DIFF_CHARS` chars (`truncated=True` if either exceeded).
   - Splits lines; uses `difflib.unified_diff(..., fromfile="baseline", tofile="proposed", lineterm="")`. Caps output at `MAX_DIFF_LINES` lines (`truncated=True` if capped).
   - Computes `added_lines`, `removed_lines` (excluding `+++`/`---` headers), and `similarity_pct` (`round(SequenceMatcher(...).ratio() * 100, 1)` on inputs `<= 20_000` chars; `None` if skipped for size safety).
   - Returns `{"diff_text": str, "added_lines": int, "removed_lines": int, "similarity_pct": float | None, "truncated": bool}`.
7. **`render_safe_tokens(template_text: str, tokens: dict | None = None, *, escape_html: bool = False) -> str`**
   - Pure `TOKEN_RE.sub(...)` lookup against plain dict (never `django.template.Template`). When `escape_html=True`, wraps substituted values with `django.utils.html.escape(str(val))`. Missing tokens render as `""` (never leaks internal token keys).
8. **`assemble_contract_text(template, clause_selections: list[dict], tokens: dict | None = None, *, escape_html: bool = False) -> dict`**
   - `clause_selections`: list of `{"clause": ClmClause, "tier": "preferred"|"fallback_tier_1"|"fallback_tier_2"|"walk_away"}`.
   - Builds header from `template.content` (if `template` supplied) rendered via `render_safe_tokens`, then appends numbered clause blocks using `clause.get_position_text(tier)` (records `clause.code` in `missing_clauses` if the requested tier text is blank; never silently substitutes another tier).
   - Truncates total assembled output at `MAX_ASSEMBLED_CHARS` chars (`truncated=True`).
   - Returns `{"assembled_text": str, "selected_clauses_json": list[dict], "missing_clauses": list[str], "truncated": bool}` where each snapshot item is `{"clause_id": c.pk, "number": c.number, "code": c.code, "title": c.title, "version": c.version, "tier": tier, "text_excerpt": text[:240]}`.
9. **`compute_notice_deadline(expiration_date, renewal_notice_days, *, term_type: str | None = None) -> date | None`**
   - Returns `None` if `expiration_date is None`, `renewal_notice_days is None`, or `term_type == "evergreen"`. Otherwise `expiration_date - timedelta(days=max(0, int(renewal_notice_days)))`.
10. **`compute_alert_trigger_date(due_date, notice_lead_days) -> date | None`**
    - Returns `None` if `due_date is None` or `notice_lead_days is None`. Otherwise `due_date - timedelta(days=max(0, int(notice_lead_days)))`.
11. **`compute_turnaround_hours(opened_at, responded_at) -> Decimal | None`**
    - Returns `None` if either timestamp is `None` or `responded_at < opened_at`. Otherwise `(Decimal(str((responded_at - opened_at).total_seconds())) / Decimal("3600")).quantize(Decimal("0.01"))`.
12. **`risk_tier_from_score(score: int) -> str`**
    - `0..24` → `"low"`, `25..49` → `"medium"`, `50..74` → `"high"`, `75..100` → `"critical"`.
13. **`recompute_contract_risk(contract, *, save: bool = True) -> tuple[int, str]`**
    - Deterministic scoring capped at `100` (only counting non-superseded rounds & non-waived/non-superseded/non-completed obligations):
      - Negotiation rounds (`exclude(status="superseded")`): `walk_away_breach` +35 each, `custom_deviation` +15 each, `fallback_tier_2` +8 each, `deviation_risk=="critical"` +20 each, `deviation_risk=="high"` +10 each.
      - Obligations (`status="breached"` +30 each, `status="at_risk"` +12 each, `status in ("pending","in_progress")` & `due_date < today` +10 each, open & `risk_level=="critical"` +15 each).
      - Cap at `min(100, total)`. Sets `contract.risk_score` and `contract.risk_tier = risk_tier_from_score(score)`. If `save=True` and `contract.pk`, saves `update_fields=["risk_score", "risk_tier", "updated_at"]`.
14. **`transition_contract_stage(contract, target_stage: str, *, actor=None, reason: str = "", save: bool = True) -> ClmContract`**
    - Validates `target_stage` in `ALLOWED_STAGE_TRANSITIONS.get(contract.lifecycle_stage, ())` (raises `ValidationError` if disallowed).
    - Stamps timestamp once (if `None`):
      - `"internal_review"` → `submitted_for_review_at`
      - `"negotiation"` → `negotiation_started_at`
      - `"pending_signature"` → `approved_at`
      - `"executed"` → `executed_at`
      - `"terminated"` → `terminated_at` (and sets `termination_reason = reason.strip()` when provided)
- Also note: `sent_for_signature_at` is stamped when `clm_contract_update_envelope` moves `external_envelope_status` to `"sent"` (not simultaneously with `approved_at`), keeping `avg_sign_to_execute_days` accurate. If `target_stage == "terminated"`, record `termination_reason` when supplied. Updates `lifecycle_stage` and saves `update_fields` when `save=True`.

---

## 4. Forms (`apps/documents/forms/ContractLifecycle/`)

All ModelForms inherit `(TenantUniqueMixin, TenantModelForm)` from `apps.documents.forms._common` and call `reject_foreign(self, cleaned, self.FK_FIELDS)` in `clean()` (**never** including global `"currency"`!). All FK querysets filter by `tenant=self.tenant` (except `accounting.Currency`, filtered by `is_active=True`, unioned with `self.instance.currency_id` on edit). Standard Tailwind classes: `form-input w-full`, `form-select w-full`, `form-textarea w-full`.

### 4.1 `ClmClauses.py` — `ClmClauseForm`
- **`Meta.fields` (20):** `code`, `title`, `category`, `jurisdiction`, `governing_law`, `applicable_contract_types`, `preferred_text`, `fallback_tier_1_text`, `fallback_tier_2_text`, `walk_away_position`, `guidance_notes`, `risk_level`, `deviation_triggers`, `version`, `is_pre_approved`, `is_mandatory`, `effective_from`, `parent_clause`, `template_section`, `escalation_role`.
- **Explicit exclusions (L20, L22, L25, L28):** `tenant`, `number`, `owner`, `approved_by`, `status`, `is_locked`, `superseded_at`, `usage_count`, `created_at`, `updated_at`.
- **`FK_FIELDS`:** `("parent_clause", "template_section", "escalation_role")`.
- **Querysets:** `parent_clause` excludes `self.instance.pk` on edit; `template_section` ordered by `title`; `escalation_role` ordered by `name`.
- **Cleaners:** `clean_code()` uppercases + validates `CLAUSE_CODE_RE` + tenant uniqueness check (excluding self); `clean_applicable_contract_types()` validates JSON list of valid contract types; `clean_deviation_triggers()` validates JSON dict via `validate_deviation_triggers()`; `clean()` calls `reject_foreign` and `validate_no_cycle` on `parent_clause`.

### 4.2 `ClmContracts.py`
1. **`ClmContractForm`**
   - **`Meta.fields` (33):** `title`, `contract_type`, `direction`, `execution_method`, `external_envelope_id`, `external_signing_url`, `governing_law`, `jurisdiction`, `total_contract_value`, `annual_contract_value`, `effective_date`, `expiration_date`, `term_type`, `auto_renew`, `renewal_term_months`, `renewal_notice_days`, `assembly_notes`, `source_module`, `source_ref_number`, `parent_contract`, `document`, `active_version`, `template`, `draft`, `intake_submission`, `approval_workflow`, `esign_connector`, `certificate_document`, `counterparty`, `org_unit`, `legal_counsel`, `currency`, `payment_term`.
   - **Explicit exclusions (L20, L22, L25, L28):** `tenant`, `number`, `owner`, `lifecycle_stage`, `external_envelope_status`, `notice_deadline`, `risk_score`, `risk_tier`, `selected_clauses_json`, `termination_reason`, `submitted_for_review_at`, `negotiation_started_at`, `approved_at`, `sent_for_signature_at`, `executed_at`, `terminated_at`, `created_at`, `updated_at`.
   - **`FK_FIELDS` (tenant-owned ONLY — NO `"currency"`!):** `("parent_contract", "document", "active_version", "template", "draft", "intake_submission", "approval_workflow", "esign_connector", "certificate_document", "counterparty", "org_unit", "legal_counsel", "payment_term")`.
   - **Special querysets:**
     - `esign_connector`: `DocumentExternalConnector.objects.filter(tenant=tenant, connector_family="esignature").order_by("name")`
     - `parent_contract`: excludes `self.instance.pk` on edit
     - `currency`: `Currency.objects.filter(is_active=True).order_by("code")` (or `Q(is_active=True) | Q(pk=self.instance.currency_id)` when editing)
   - **Cleaners:** `clean_external_signing_url()` calls `validate_safe_http_url`; `clean()` enforces `reject_foreign`, `expiration_date >= effective_date`, `active_version` ↔ `document`, `esign_connector.connector_family == "esignature"`, `source_module="none"` rejects non-blank `source_ref_number`, `validate_no_cycle` on `parent_contract`.
2. **`ClmContractAssembleForm(forms.Form)`**
   - Takes `tenant=None` kwarg.
   - Fields: `template` (ModelChoiceField, optional, `DocumentTemplate.objects.filter(tenant=tenant, is_active=True).order_by("name")`), `clauses` (ModelMultipleChoiceField, optional, `ClmClause.objects.filter(tenant=tenant, status="approved").order_by("category", "code")`), `clause_tier` (ChoiceField: `preferred`, `fallback_tier_1`, `fallback_tier_2`, default `preferred`), `tokens_json` (CharField Textarea, optional JSON object of `{{token}}` values), `output_target` (ChoiceField: `draft`, `version`, `snapshot_only`, default `draft`), `assembly_notes` (CharField Textarea, optional).
   - Validates `tokens_json` parses as a flat `dict` (rejects nested objects > depth 1 or non-dict), and verifies selected `template` and `clauses` belong to `self.tenant`.
3. **`ClmContractStageForm(forms.Form)`**
   - Fields: `target_stage` (ChoiceField using `ClmContract.LIFECYCLE_STAGE_CHOICES`), `termination_reason` (CharField Textarea, required=False, `max_length=2000`).
4. **`ClmContractEnvelopeForm(TenantUniqueMixin, TenantModelForm)`**
   - **`Meta.fields`:** `execution_method`, `esign_connector`, `external_envelope_id`, `external_envelope_status`, `external_signing_url`, `certificate_document`.
   - `FK_FIELDS = ("esign_connector", "certificate_document")`.
   - Filters `esign_connector` to `tenant=tenant, connector_family="esignature"`.
   - Validates `external_signing_url` via `validate_safe_http_url` and checks `external_envelope_status` against `ALLOWED_ENVELOPE_TRANSITIONS[self.instance.external_envelope_status]` (or same status for idempotent metadata update).

### 4.3 `ClmNegotiationRounds.py`
1. **`ClmNegotiationRoundForm`**
   - **`Meta.fields` (17):** `contract`, `clause`, `party_turn`, `title`, `counterparty_party`, `counterparty_contact_name`, `counterparty_contact_email`, `playbook_position_used`, `deviation_risk`, `baseline_text`, `proposed_text`, `change_rationale`, `base_version`, `revised_version`, `share`, `approval_workflow`, `review_comment`.
   - **Explicit exclusions:** `tenant`, `number`, `round_number`, `submitted_by`, `decided_by`, `status`, `diff_summary`, `opened_at`, `responded_at`, `turnaround_hours`, `decision_notes`, `created_at`, `updated_at`.
   - **`FK_FIELDS`:** `("contract", "clause", "counterparty_party", "base_version", "revised_version", "share", "approval_workflow", "review_comment")`.
   - **Cleaners:** `reject_foreign` + document consistency check when `contract.document_id` is set.
2. **`ClmNegotiationDecisionForm(forms.Form)`**
   - Fields: `target_status` (ChoiceField using `ClmNegotiationRound.STATUS_CHOICES`), `decision_notes` (CharField Textarea, required=False, `max_length=2000`).

### 4.4 `ClmObligations.py`
1. **`ClmObligationForm`**
   - **`Meta.fields` (22):** `contract`, `clause`, `title`, `description`, `obligation_type`, `responsible_party`, `frequency`, `due_date`, `next_review_date`, `notice_lead_days`, `sla_metric_target`, `sla_actual_value`, `financial_exposure`, `currency`, `risk_level`, `owner`, `owner_role`, `org_unit`, `evidence_document`, `evidence_notes`, `task`, `notes`.
   - **Explicit exclusions:** `tenant`, `number`, `status`, `alert_trigger_date`, `completed_at`, `completed_by`, `recurrence_count`, `created_at`, `updated_at`.
   - **`FK_FIELDS` (NO `"currency"`!):** `("contract", "clause", "owner", "owner_role", "org_unit", "evidence_document", "task")`.
   - **Cleaners:** `currency` queryset filtered `is_active=True` (union existing PK on edit); `reject_foreign` on tenant-owned FKs only.
2. **`ClmObligationTransitionForm(forms.Form)`**
   - Fields: `target_status` (ChoiceField using `ClmObligation.STATUS_CHOICES`), `evidence_notes` (CharField Textarea, required=False, `max_length=2000`).

---

## 5. URLs (`apps/documents/urls/ContractLifecycle/`)

All routes prefixed under `clm/`. Literal routes ALWAYS placed before `<int:pk>/`. **Total: 29 named routes.**

### 5.1 `ClmClauses.py` (6 routes)
| Path | View | URL Name | Methods |
|---|---|---|---|
| `clm/clauses/` | `clm_clause_list` | `clm_clause_list` | GET |
| `clm/clauses/create/` | `clm_clause_create` | `clm_clause_create` | GET/POST |
| `clm/clauses/<int:pk>/` | `clm_clause_detail` | `clm_clause_detail` | GET |
| `clm/clauses/<int:pk>/edit/` | `clm_clause_edit` | `clm_clause_edit` | GET/POST |
| `clm/clauses/<int:pk>/delete/` | `clm_clause_delete` | `clm_clause_delete` | POST |
| `clm/clauses/<int:pk>/transition/` | `clm_clause_transition` | `clm_clause_transition` | POST |

### 5.2 `ClmContracts.py` (11 routes)
| Path | View | URL Name | Methods |
|---|---|---|---|
| `clm/dashboard/` | `clm_dashboard` | `clm_dashboard` | GET |
| `clm/dashboard/export/` | `clm_dashboard_export` | `clm_dashboard_export` | GET |
| `clm/execution/` | `clm_execution_queue` | `clm_execution_queue` | GET |
| `clm/contracts/` | `clm_contract_list` | `clm_contract_list` | GET |
| `clm/contracts/create/` | `clm_contract_create` | `clm_contract_create` | GET/POST |
| `clm/contracts/<int:pk>/` | `clm_contract_detail` | `clm_contract_detail` | GET |
| `clm/contracts/<int:pk>/edit/` | `clm_contract_edit` | `clm_contract_edit` | GET/POST |
| `clm/contracts/<int:pk>/delete/` | `clm_contract_delete` | `clm_contract_delete` | POST |
| `clm/contracts/<int:pk>/assemble/` | `clm_contract_assemble` | `clm_contract_assemble` | GET/POST |
| `clm/contracts/<int:pk>/transition/` | `clm_contract_transition` | `clm_contract_transition` | POST |
| `clm/contracts/<int:pk>/envelope/` | `clm_contract_update_envelope` | `clm_contract_update_envelope` | POST |

### 5.3 `ClmNegotiationRounds.py` (6 routes)
| Path | View | URL Name | Methods |
|---|---|---|---|
| `clm/negotiations/` | `clm_negotiation_round_list` | `clm_negotiation_round_list` | GET |
| `clm/negotiations/create/` | `clm_negotiation_round_create` | `clm_negotiation_round_create` | GET/POST |
| `clm/negotiations/<int:pk>/` | `clm_negotiation_round_detail` | `clm_negotiation_round_detail` | GET |
| `clm/negotiations/<int:pk>/edit/` | `clm_negotiation_round_edit` | `clm_negotiation_round_edit` | GET/POST |
| `clm/negotiations/<int:pk>/delete/` | `clm_negotiation_round_delete` | `clm_negotiation_round_delete` | POST |
| `clm/negotiations/<int:pk>/decision/` | `clm_negotiation_round_decision` | `clm_negotiation_round_decision` | POST |

### 5.4 `ClmObligations.py` (6 routes)
| Path | View | URL Name | Methods |
|---|---|---|---|
| `clm/obligations/` | `clm_obligation_list` | `clm_obligation_list` | GET |
| `clm/obligations/create/` | `clm_obligation_create` | `clm_obligation_create` | GET/POST |
| `clm/obligations/<int:pk>/` | `clm_obligation_detail` | `clm_obligation_detail` | GET |
| `clm/obligations/<int:pk>/edit/` | `clm_obligation_edit` | `clm_obligation_edit` | GET/POST |
| `clm/obligations/<int:pk>/delete/` | `clm_obligation_delete` | `clm_obligation_delete` | POST |
| `clm/obligations/<int:pk>/transition/` | `clm_obligation_transition` | `clm_obligation_transition` | POST |

### 5.5 `__init__.py`
```python
from apps.documents.urls.ContractLifecycle.ClmClauses import urlpatterns as clm_clause_urls
from apps.documents.urls.ContractLifecycle.ClmContracts import urlpatterns as clm_contract_urls
from apps.documents.urls.ContractLifecycle.ClmNegotiationRounds import urlpatterns as clm_negotiation_round_urls
from apps.documents.urls.ContractLifecycle.ClmObligations import urlpatterns as clm_obligation_urls

urlpatterns = clm_clause_urls + clm_contract_urls + clm_negotiation_round_urls + clm_obligation_urls
```

---

## 6. Views & Pinned Context Contracts (`apps/documents/views/ContractLifecycle/`)

Every view is a **function-based view**. Every mutating view runs inside `transaction.atomic()`, calls `write_audit_log(request.user, obj, action, changes=..., tenant=request.tenant)` with short verb `<= 10` chars, and calls `log_document_event(...)` with a valid `DocumentAuditTrail.ACTION_TYPE_CHOICES` key (`contract_*`). Every list view parses GET params via `parse_int_param` / choice dict checks **before** pagination (`per_page=15` via `paginate_queryset`), uses `select_related`/`prefetch_related` matching template dereferences (L58), and never shadows `@property` names with `.annotate()` (L57).

Helper `_is_clm_admin(user) -> bool`: `bool(user and user.is_authenticated and (user.is_superuser or getattr(user, "is_tenant_admin", False)))`.

### 6.1 `ClmClauses.py`
1. **`clm_clause_list`** (`@login_required`, GET) — `select_related("parent_clause", "escalation_role", "owner")`, `.defer("preferred_text", "fallback_tier_1_text", "fallback_tier_2_text", "walk_away_position", "guidance_notes", "deviation_triggers")`.
   - Filters: `q` (`title`, `code`, `number`, `jurisdiction`), `category`, `status`, `risk_level`, `jurisdiction`, `is_pre_approved` (`"true"`/`"false"`), `is_mandatory` (`"true"`/`"false"`).
   - **Context keys:** `clauses`, `page_obj`, `total_count`, `category_choices`, `status_choices`, `risk_level_choices`, `jurisdictions` (distinct non-empty sorted list), `stats` (`{total, approved, with_fallbacks, mandatory, locked}`), `q`, `category`, `status`, `risk_level`, `jurisdiction`, `is_pre_approved`, `is_mandatory`, `is_clm_admin`.
2. **`clm_clause_create`** (`@login_required`, GET/POST) — sets `tenant=request.tenant`, `owner=request.user`; audit verb `"create"`, `log_document_event(..., "contract_created", details={"clause_number": obj.number})`.
   - **Context keys:** `form`, `obj` (`None`), `is_edit` (`False`), `title` (`"New CLM Clause"`), `cancel_url`.
3. **`clm_clause_detail`** (`@login_required`, GET) — `select_related("parent_clause", "template_section", "owner", "approved_by", "escalation_role")`. Also fetches `child_variants` (tenant-scoped, `limit 25`) and `recent_rounds` (tenant-scoped `ClmNegotiationRound.objects.select_related("contract")[:10]`), plus `deviation_preview` = `evaluate_deviation_triggers(obj, obj.preferred_text, {"jurisdiction": obj.jurisdiction})`.
   - **Context keys:** `obj`, `child_variants`, `recent_rounds`, `deviation_preview`, `allowed_transitions`, `can_edit` (`not obj.is_locked`), `can_delete` (`is_clm_admin and not obj.is_locked`), `is_clm_admin`.
4. **`clm_clause_edit`** (`@login_required`, GET/POST) — blocks if `obj.is_locked` (both on GET and inside `select_for_update()` on POST → error message + redirect to detail). Audit verb `"update"`.
   - **Context keys:** `form`, `obj`, `is_edit` (`True`), `title` (`f"Edit {obj.number}"`), `cancel_url`.
5. **`clm_clause_delete`** (`@tenant_admin_required`, `@require_POST`) — blocks if `obj.is_locked`; audit verb `"delete"`. Redirects to `documents:clm_clause_list`.
6. **`clm_clause_transition`** (`@tenant_admin_required`, `@require_POST`) — accepts `POST["action"]` in `("submit", "approve", "deprecate", "reopen", "lock", "unlock")`.
   - `"submit"` → `status="pending_approval"` (verb `"submit"`); `"approve"` → `status="approved"`, `approved_by=request.user` (verb `"approve"`); `"deprecate"` → `status="deprecated"`, `superseded_at=timezone.now()` (verb `"deprecate"`); `"reopen"` → `status="draft"` (verb `"update"`); `"lock"` → `is_locked=True` (verb `"lock"`); `"unlock"` → `is_locked=False` (verb `"unlock"`). Enforces `ALLOWED_CLAUSE_TRANSITIONS` for status actions under `select_for_update()`. Logs `log_document_event(..., "contract_stage_changed", ...)`. Redirects to `documents:clm_clause_detail`.

### 6.2 `ClmContracts.py`
1. **`clm_contract_list`** (`@login_required`, GET) — `select_related("counterparty", "org_unit", "owner", "currency", "parent_contract", "active_version")`, `.defer("selected_clauses_json", "assembly_notes", "termination_reason")`.
   - Filters: `q` (matches `title`, `number`, `counterparty__name`, `governing_law`, `jurisdiction`, `source_ref_number`, OR `Exists(DocumentVersion.objects.filter(tenant=request.tenant, document_id=OuterRef("document_id"), extracted_text__icontains=q))` — avoids duplicate rows!), `contract_type`, `direction`, `lifecycle_stage`, `execution_method`, `risk_tier`, `expiring_window` (`"30"`, `"60"`, `"90"`, `"notice"`), `source_module`.
   - **Context keys:** `contracts`, `page_obj`, `total_count`, `contract_type_choices`, `direction_choices`, `lifecycle_stage_choices`, `execution_method_choices`, `risk_tier_choices`, `source_module_choices`, `stats` (`{total, active, pending_signature, expiring_60, high_risk}`), `q`, `contract_type`, `direction`, `lifecycle_stage`, `execution_method`, `risk_tier`, `expiring_window`, `source_module`, `is_clm_admin`.
2. **`clm_contract_create`** (`@login_required`, GET/POST) — sets `tenant=request.tenant`, `owner=request.user`; audit verb `"create"`, `log_document_event(..., "contract_created", document=obj.document, ...)`.
   - **Context keys:** `form`, `obj` (`None`), `is_edit` (`False`), `title` (`"New CLM Contract"`), `cancel_url`.
3. **`clm_contract_detail`** (`@login_required`, GET) — `select_related("parent_contract", "document", "active_version", "template", "draft", "intake_submission", "approval_workflow", "esign_connector", "certificate_document", "counterparty", "org_unit", "owner", "legal_counsel", "currency", "payment_term")`.
   - Loads tenant-scoped: `child_contracts` (hierarchy), `negotiation_rounds` (`select_related("clause", "submitted_by", "share", "approval_workflow")`), `obligations` (`select_related("owner", "currency", "task", "evidence_document")`), `retention_records` (`RecordDeclaration` for `obj.document`), `active_holds` (`DocumentLegalHold` active for `obj.document`), `archive_policies` (`ArchivePolicy` active with `trigger_type="event_contract_closed"` for tenant, max 5), `internal_signatures` (`DocumentSignature` for `obj.document` — labeled internal users only), and `stage_form`, `envelope_form`.
   - **Context keys:** `obj`, `child_contracts`, `negotiation_rounds`, `obligations`, `retention_records`, `active_holds`, `archive_policies`, `internal_signatures`, `stage_form`, `envelope_form`, `allowed_stages`, `allowed_envelope_statuses`, `stage_choices`, `envelope_status_choices`, `can_delete` (`is_clm_admin`), `is_clm_admin`.
4. **`clm_contract_edit`** (`@login_required`, GET/POST) — audit verb `"update"`.
   - **Context keys:** `form`, `obj`, `is_edit` (`True`), `title` (`f"Edit {obj.number}"`), `cancel_url`.
5. **`clm_contract_delete`** (`@tenant_admin_required`, `@require_POST`) — audit verb `"delete"`. Redirects to `documents:clm_contract_list`.
6. **`clm_contract_assemble`** (`@login_required`, GET/POST) — runs `assemble_contract_text(...)`.
   - On POST valid: inside `transaction.atomic()` with `select_for_update()` on `obj`:
     - Updates `obj.selected_clauses_json` and `obj.assembly_notes`.
     - Increments `ClmClause.objects.filter(tenant=request.tenant, pk__in=clause_ids).update(usage_count=F("usage_count") + 1)`.
     - If `output_target == "draft"`: creates `DocumentDraft(tenant=..., title=f"{obj.number} — {obj.title} Draft", document_type="contract", template=template, content=result["assembled_text"], content_format="plain", author=request.user, department=obj.org_unit, related_party=obj.counterparty)` and assigns `obj.draft = draft`.
     - If `output_target == "version"`: creates `Document(tenant=..., title=obj.title, slug=slugify(obj.title)[:95] or obj.number.lower(), document_type="contract", status="draft", owner=request.user, department=obj.org_unit)` if `obj.document_id` is None; locks `Document`, computes next `minor_number`, creates `DocumentVersion` storing `ContentFile(assembled_bytes, name=f"{obj.number.lower()}-v1-{minor}.txt")`, `file_size`, SHA-256 `file_hash`, `mime_type="text/plain"`, `extracted_text=result["assembled_text"]`, `version_type="minor"`, `author=request.user`, assigns `obj.active_version = dv` and updates `document.current_version_label` / `current_version_no`.
     - Logs `write_audit_log(..., "assemble")` + `log_document_event(..., "contract_assembled", document=obj.document, version=obj.active_version)`.
   - **Context keys:** `obj`, `form`, `assembled_preview` (dict or `None`), `approved_clauses` (queryset ordered by `category`, `code`), `existing_selection`, `cancel_url`.
7. **`clm_contract_transition`** (`@login_required`, `@require_POST`) — validates `ClmContractStageForm`. If `target_stage in ("terminated", "archived")` and not `_is_clm_admin(request.user)` → returns **403** (`HttpResponseForbidden`). Calls `transition_contract_stage(...)` inside `transaction.atomic()` under `select_for_update()`. Audit verb `"stage"` (or `"execute"` when `target_stage == "executed"`). Logs `log_document_event(..., "contract_executed" if target_stage == "executed" else "contract_stage_changed", ...)`.
8. **`clm_contract_update_envelope`** (`@login_required`, `@require_POST`) — validates `ClmContractEnvelopeForm`. If changing `esign_connector` when not admin? Allow standard staff to update envelope metadata/status, OR require `@tenant_admin_required` only when overriding `esign_connector` to a different connector (per todo.md: *"envelope connector overrides"* → check `if form.cleaned_data.get("esign_connector") != original_connector and not _is_clm_admin(request.user): return HttpResponseForbidden(...)`). Stamps `sent_for_signature_at` first time status becomes `"sent"`, and `executed_at` when status becomes `"completed"`. Enforces `ALLOWED_ENVELOPE_TRANSITIONS`. Audit verb `"send_sign"` (if sent) else `"envelope"`. Logs `log_document_event(..., "contract_sent_for_sign" if sent else "contract_executed" if completed else "contract_stage_changed", ...)`.
9. **`clm_execution_queue`** (`@login_required`, GET) — `select_related("counterparty", "esign_connector", "owner", "certificate_document")`.
   - Filters: `q`, `execution_method`, `external_envelope_status`, `lifecycle_stage`. Default ordering: pending/in-flight first (`-sent_for_signature_at`, `-updated_at`).
   - **Context keys:** `contracts`, `page_obj`, `total_count`, `execution_method_choices`, `envelope_status_choices`, `lifecycle_stage_choices`, `stats` (`{total, pending_signature, sent_or_delivered, completed, declined_or_voided}`), `q`, `execution_method`, `external_envelope_status`, `lifecycle_stage`, `is_clm_admin`.
10. **`clm_dashboard`** (`@login_required`, GET) — Repository & Analytics dashboard (all aggregations tenant-scoped; zero N+1):
    - **Expiring TCV/ACV windows (30/60/90 days)** grouped by `currency__code` (or `"UNSPECIFIED"` when `currency` is NULL; `NULL` TCV/ACV never summed as fake zeros when no priced rows exist).
    - **Renewal notice-window contracts** (`notice_deadline <= today <= expiration_date`, active stages, limit 15).
    - **Obligation compliance summary** (`overdue`, `due_soon_30`, `in_alert_window`, `at_risk`, `breached`, `completed`).
    - **Financial exposure by currency** (`Sum("financial_exposure")` grouped by `currency__code` for open/breached obligations).
    - **Negotiation & deviation metrics:** `avg_rounds_per_contract` (`None` if 0 contracts), `deviation_rate_pct` (`None` if 0 rounds), `avg_turnaround_hours` (`Avg("turnaround_hours")` ignoring NULLs — `NULL != 0`!).
    - **Cycle-time averages (days, `NULL != 0`):** computed via SQL `Avg(ExpressionWrapper(F("executed_at") - F("created_at"), output_field=DurationField()))` → converted to float days (`None` if no executed contracts), plus `avg_review_to_approval_days` (`approved_at - submitted_for_review_at`) and `avg_sign_to_execute_days` (`executed_at - sent_for_signature_at`).
    - **Context keys:** `summary` (`{total_contracts, active_contracts, expiring_30_count, expiring_60_count, expiring_90_count, notice_window_count, high_risk_count}`), `expiring_windows` (list of `{label, count, by_currency}`), `notice_contracts`, `obligation_stats`, `urgent_obligations` (limit 15), `exposure_by_currency`, `negotiation_metrics` (`{total_rounds, avg_rounds_per_contract, deviation_count, deviation_rate_pct, avg_turnaround_hours}`), `cycle_metrics` (`{avg_total_cycle_days, avg_review_to_approval_days, avg_sign_to_execute_days}`), `stage_breakdown` (list of `{stage, label, count, badge}`), `today`.
11. **`clm_dashboard_export`** (`@login_required`, GET) — streams CSV (`text/csv`, `Content-Disposition: attachment; filename="clm-contracts-export.csv"`) capped at `MAX_CSV_ROWS = 10_000`, neutralizing EVERY cell via `_csv_safe(...)`, using `select_related("counterparty", "currency", "org_unit", "owner")` + `.iterator(chunk_size=500)`. Audit verb `"export"`.

### 6.3 `ClmNegotiationRounds.py`
1. **`clm_negotiation_round_list`** (`@login_required`, GET) — `select_related("contract", "clause", "counterparty_party", "submitted_by", "share")`, `.defer("baseline_text", "proposed_text", "diff_summary", "change_rationale", "decision_notes")`.
   - Filters: `q`, `contract` (int PK), `party_turn`, `playbook_position_used`, `deviation_risk`, `status`.
   - **Context keys:** `rounds`, `page_obj`, `total_count`, `contracts_qs` (`ClmContract.objects.filter(tenant=request.tenant).only("id", "number", "title").order_by("number")`), `party_turn_choices`, `playbook_position_choices`, `risk_level_choices`, `status_choices`, `stats` (`{total, open, waiting_counterparty, high_deviation, avg_turnaround_hours}`), `q`, `contract_param`, `party_turn`, `playbook_position_used`, `deviation_risk`, `status`, `is_clm_admin`.
2. **`clm_negotiation_round_create`** (`@login_required`, GET/POST) — accepts optional `?contract=<pk>` prefill. Inside `transaction.atomic()`, locks parent `ClmContract` via `select_for_update()`, auto-assigns `round_number = max + 1`, sets `submitted_by=request.user`, evaluates clause deviation if `clause` set (`evaluate_deviation_triggers`), saves, calls `recompute_contract_risk(obj.contract, save=True)`, audit verb `"redline"`, `log_document_event(..., "contract_redline_added", document=obj.contract.document)`.
   - **Context keys:** `form`, `obj` (`None`), `is_edit` (`False`), `title` (`"New Negotiation Round"`), `cancel_url`.
3. **`clm_negotiation_round_detail`** (`@login_required`, GET) — `select_related("contract", "clause", "counterparty_party", "submitted_by", "decided_by", "base_version", "revised_version", "share", "approval_workflow", "review_comment")`. Also computes `diff_meta = compute_redline_diff(...)` (for `added_lines`, `removed_lines`, `similarity_pct`, `truncated`) and `deviation_check` (if `obj.clause` linked).
   - **Context keys:** `obj`, `diff_meta`, `deviation_check`, `decision_form`, `allowed_statuses`, `status_choices`, `can_delete` (`is_clm_admin`), `is_clm_admin`.
4. **`clm_negotiation_round_edit`** (`@login_required`, GET/POST) — recomputes `diff_summary` and `contract.risk_score`. Audit verb `"update"`.
   - **Context keys:** `form`, `obj`, `is_edit` (`True`), `title` (`f"Edit {obj.number}"`), `cancel_url`.
5. **`clm_negotiation_round_delete`** (`@tenant_admin_required`, `@require_POST`) — deletes & calls `recompute_contract_risk(contract, save=True)`; audit verb `"delete"`. Redirects to `documents:clm_negotiation_round_list`.
6. **`clm_negotiation_round_decision`** (`@login_required`, `@require_POST`) — validates `ClmNegotiationDecisionForm` and `ALLOWED_ROUND_TRANSITIONS`. Sets `responded_at=timezone.now()` (if first transition into `counterparty_response`/`accepted`/`rejected`), sets `decided_by=request.user` on terminal decision, flips `party_turn` (`sent_to_counterparty` → `"counterparty"`, `counterparty_response`/`internal_review` → `"internal"`), saves (recomputing `turnaround_hours`), calls `recompute_contract_risk(obj.contract, save=True)`. Audit verb `"decide"`. Logs `log_document_event(..., "contract_stage_changed", ...)`.

### 6.4 `ClmObligations.py`
1. **`clm_obligation_list`** (`@login_required`, GET) — `select_related("contract", "clause", "owner", "owner_role", "org_unit", "currency")`, `.defer("description", "evidence_notes", "notes")`.
   - Filters: `q`, `contract` (int PK), `obligation_type`, `responsible_party`, `frequency`, `risk_level`, `status`, `due_window` (`"overdue"`, `"due_soon"`, `"alert_window"`).
   - **Context keys:** `obligations`, `page_obj`, `total_count`, `contracts_qs`, `obligation_type_choices`, `responsible_party_choices`, `frequency_choices`, `risk_level_choices`, `status_choices`, `stats` (`{total, overdue, due_soon, at_risk, breached, completed}`), `q`, `contract_param`, `obligation_type`, `responsible_party`, `frequency`, `risk_level`, `status`, `due_window`, `is_clm_admin`.
2. **`clm_obligation_create`** (`@login_required`, GET/POST) — accepts optional `?contract=<pk>` prefill. Saves & recomputes `obj.contract.risk_score`. Audit verb `"create"`.
   - **Context keys:** `form`, `obj` (`None`), `is_edit` (`False`), `title` (`"New CLM Obligation"`), `cancel_url`.
3. **`clm_obligation_detail`** (`@login_required`, GET) — `select_related("contract", "clause", "owner", "owner_role", "org_unit", "currency", "completed_by", "evidence_document", "task")`.
   - **Context keys:** `obj`, `transition_form`, `allowed_statuses`, `status_choices`, `can_delete` (`is_clm_admin`), `is_clm_admin`.
4. **`clm_obligation_edit`** (`@login_required`, GET/POST) — recomputes `obj.contract.risk_score`. Audit verb `"update"`.
   - **Context keys:** `form`, `obj`, `is_edit` (`True`), `title` (`f"Edit {obj.number}"`), `cancel_url`.
5. **`clm_obligation_delete`** (`@tenant_admin_required`, `@require_POST`) — deletes & calls `recompute_contract_risk(contract, save=True)`; audit verb `"delete"`. Redirects to `documents:clm_obligation_list`.
6. **`clm_obligation_transition`** (`@login_required`, `@require_POST`) — validates `ClmObligationTransitionForm` and `ALLOWED_OBLIGATION_TRANSITIONS`. Stamps `completed_at=timezone.now()`, `completed_by=request.user` on `"completed"`. Appends `evidence_notes` if supplied. Recomputes `contract.risk_score`. Audit verbs: `"start"` / `"at_risk"` / `"complete"` / `"breach"` / `"waive"` / `"transition"`. Logs `log_document_event` with `"contract_obligation_done"` (completed), `"contract_obligation_breach"` (breached), or `"contract_stage_changed"` (others).

---

## 7. Templates (`templates/documents/contract_lifecycle/`)

**Total: 15 HTML templates.** All extend `"base.html"`, use only color-named `badge-*` and allowed `stat-icon` classes, reflect `request.GET` with `|stringformat:"d"` for FK comparisons (never `|slugify`), guard `has_previous`/`has_next` pagination (L9), guard nullable FKs/dates/numbers (`—` for `NULL`, L10), pair `<label for="...">` with `id="..."`, and include CSRF + confirm on POST delete buttons.

1. `templates/documents/contract_lifecycle/clm_clause/list.html`
2. `templates/documents/contract_lifecycle/clm_clause/detail.html`
3. `templates/documents/contract_lifecycle/clm_clause/form.html`
4. `templates/documents/contract_lifecycle/clm_contract/list.html`
5. `templates/documents/contract_lifecycle/clm_contract/detail.html`
6. `templates/documents/contract_lifecycle/clm_contract/form.html`
7. `templates/documents/contract_lifecycle/clm_contract/assemble.html`
8. `templates/documents/contract_lifecycle/clm_negotiation_round/list.html`
9. `templates/documents/contract_lifecycle/clm_negotiation_round/detail.html`
10. `templates/documents/contract_lifecycle/clm_negotiation_round/form.html`
11. `templates/documents/contract_lifecycle/clm_obligation/list.html`
12. `templates/documents/contract_lifecycle/clm_obligation/detail.html`
13. `templates/documents/contract_lifecycle/clm_obligation/form.html`
14. `templates/documents/contract_lifecycle/execution_queue/list.html`
15. `templates/documents/contract_lifecycle/dashboard/index.html`

---

## 8. Exact `LIVE_LINKS["13.16"]` (`apps/core/navigation.py`)

Matches all 5 `NavERP.md` lines 2113–2117 bullet titles verbatim, mapping to 5 **distinct** staff-reachable 200 routes (zero `?filter=` aliases), plus 1 extra operational leaf:
```python
    # 13.16 Contract Lifecycle Management (CLM) — all links point to staff-reachable 200 views (L32).
    # Live DocuSign/Adobe Sign REST/webhooks, LLM drafting, outbound renewal email schedulers,
    # Word add-in sync, and unauthenticated public guest signing are NOT active (metadata/local only).
    "13.16": {
        "Contract Authoring & Assembly": "documents:clm_clause_list",
        "Negotiation & Redlining": "documents:clm_negotiation_round_list",
        "Contract Execution & eSignature": "documents:clm_execution_queue",
        "Contract Obligation & Compliance": "documents:clm_obligation_list",
        "Contract Repository & Analytics": "documents:clm_dashboard",
        # Extra live leaf:
        "Contract Repository": "documents:clm_contract_list",
    },
```

---

## 9. Migration (`0032`) & Idempotent Seeder Plan (`seed_documents.py`)

### 9.1 Migration `0032_...`
- Run `python manage.py check` **before** `makemigrations`.
- Run `python manage.py makemigrations documents --dry-run` and verify ONLY these operations appear:
  - CreateModel: `ClmClause`, `ClmContract`, `ClmNegotiationRound`, `ClmObligation`
  - AlterField: `DocumentExternalConnector.provider` (adds `docusign`, `adobe_sign`)
  - AlterField: `DocumentAuditTrail.action_type` (adds 8 `contract_*` choices)
  - Constraints & indexes on the 4 new models only.
- Apply via `python manage.py migrate`, verify via `python manage.py showmigrations documents`.

### 9.2 Idempotent `seed_documents.py` Plan
- Add flush block lines inside `if options.get("flush"):` in reverse FK order (`ClmObligation`, `ClmNegotiationRound`, `ClmContract`, `ClmClause`) BEFORE `DocumentExternalConnector.objects.all().delete()`.
- Inside the existing per-tenant loop (`acme`, `globex`, etc.), guard with `if not ClmClause.objects.filter(tenant=tenant).exists():` (Wait: better — use deterministic `get_or_create` keyed on stable natural keys like `(tenant, code)` for clauses, `(tenant, title)` for contracts, `(tenant, contract, round_number)` for rounds, `(tenant, contract, title)` for obligations, plus `connector` keyed on `(tenant, name)` — so re-running is 100% idempotent even on partially populated tenants!).
- Owner lookup: deterministic `User.objects.filter(tenant=tenant, is_active=True).order_by("pk").first()` (L61).
- Reuse existing tenant records: `Party`, `OrgUnit`, `Document`, `DocumentVersion`, `DocumentTemplate`, `TemplateSection`, `DocumentDraft`, `DocumentApprovalWorkflow`, `DocumentReviewComment`, `DocumentShare`, `DocumentTask`, `ElectronicFormSubmission`, `accounts.Role`, `accounting.Currency` (`USD`, `EUR` — global!), `accounting.PaymentTerm`.
- Seed 1 `DocumentExternalConnector`: `name="DocuSign eSignature (Sandbox)"`, `connector_family="esignature"`, `provider="docusign"`, `status="connected"`, `is_sandbox=True`.
- **`ClmClause` (9 rows per tenant):**
  - `IND-MASTER` (approved, locked, mandatory, fallback 1+2, `deviation_triggers` with forbidden term `"unlimited liability"` + `numeric_thresholds`), `IND-EU` (localized child of `IND-MASTER`, jurisdiction `EU`), `LOL-STD` (approved, pre-approved, fallback 1+2), `CONF-MUT` (approved), `PAY-NET30` (approved), `TERM-CONV` (pending_approval), `DATA-GDPR` (approved, high risk, mandatory), `SLA-UPTIME` (draft), `FM-LEGACY` (deprecated, `superseded_at` set).
- **`ClmContract` (16 rows per tenant — guarantees page 2 at 15/page!):**
  - Covers parent-child tree: `MSA — Enterprise Cloud Platform` → child `SOW-01 — Implementation Phase` → child `Amendment 01 — Liability Cap Update`.
  - Covers directions: `buy_side`, `sell_side`, `mutual`, `internal`.
  - Covers stages: `draft`, `internal_review`, `negotiation`, `pending_approval`, `pending_signature`, `executed`, `active`, `expiring_soon`, `renewed`, `terminated`, `expired`, `archived`.
  - Covers execution methods: `native_dms`, `docusign` (linked to seeded `esign_connector` + `external_envelope_id` + `https://demo.docusign.example/sign/...` URL), `adobe_sign`, `wet_ink`.
  - Covers honesty/edge cases: 1 `active` contract inside renewal notice window (`expiration_date = today + 15d`, `renewal_notice_days = 30`), 1 `evergreen` contract (`notice_deadline = None`), 1 linked to `ElectronicFormSubmission` (`intake_submission`), 1 with soft pointer `source_module="scm"`, `source_ref_number="SC-00010"`, 1 `draft` with `total_contract_value=None`, `annual_contract_value=None`, `effective_date=None`, `expiration_date=None` (`NULL != 0` verification).
  - Run `recompute_contract_risk(c, save=True)` at end of contract/round/obligation seeding.
- **`ClmNegotiationRound` (7 rows per tenant):**
  - Mix of `standard`, `fallback_tier_1`, `fallback_tier_2`, `custom_deviation`, `walk_away_breach`; turns `internal`/`counterparty`; statuses `open` (`responded_at=None`, `turnaround_hours=None` honesty case!), `internal_review`, `sent_to_counterparty`, `counterparty_response`, `accepted`, `rejected`, `superseded`; populated `diff_summary` from `baseline_text`/`proposed_text`; links to `DocumentShare`, `DocumentApprovalWorkflow`, `DocumentReviewComment` when present.
- **`ClmObligation` (9 rows per tenant):**
  - Mix of `deliverable`, `payment_milestone`, `renewal_notice`, `auto_renewal_opt_out`, `sla_target`, `regulatory_compliance`, `insurance_cert`, `penalty_liquidated_damages`, `confidentiality_return`.
  - Mix of statuses & windows: overdue (`due_date = today - 10d`, `in_progress`), due soon (`due_date = today + 10d`, `pending`), in alert window (`due_date = today + 12d`, `notice_lead_days = 20`), `at_risk`, `completed` (`completed_at` set), `breached` (with `financial_exposure=Decimal("25000.00")`), `waived`, plus 1 with `due_date=None`, `financial_exposure=None` (`NULL != 0`).
- **Verification:** run `python manage.py seed_documents` **twice**; confirm identical row counts on all 4 models and `DocumentExternalConnector`.

---

## 10. Strict Build File Checklist (Verify Every File Before Integrate)

Build strictly **service → entity 1 → entity 2 → entity 3 → entity 4 → integrate**:

1. **Service (1 file):**
   - `apps/documents/services/contract_lifecycle.py`
2. **Entity 1 — `ClmClause` (7 files):**
   - `apps/documents/models/ContractLifecycle/ClmClauses.py`
   - `apps/documents/forms/ContractLifecycle/ClmClauses.py`
   - `apps/documents/views/ContractLifecycle/ClmClauses.py`
   - `apps/documents/urls/ContractLifecycle/ClmClauses.py`
   - `templates/documents/contract_lifecycle/clm_clause/list.html`
   - `templates/documents/contract_lifecycle/clm_clause/detail.html`
   - `templates/documents/contract_lifecycle/clm_clause/form.html`
3. **Entity 2 — `ClmContract` (10 files):**
   - `apps/documents/models/ContractLifecycle/ClmContracts.py`
   - `apps/documents/forms/ContractLifecycle/ClmContracts.py`
   - `apps/documents/views/ContractLifecycle/ClmContracts.py`
   - `apps/documents/urls/ContractLifecycle/ClmContracts.py`
   - `templates/documents/contract_lifecycle/clm_contract/list.html`
   - `templates/documents/contract_lifecycle/clm_contract/detail.html`
   - `templates/documents/contract_lifecycle/clm_contract/form.html`
   - `templates/documents/contract_lifecycle/clm_contract/assemble.html`
   - `templates/documents/contract_lifecycle/execution_queue/list.html`
   - `templates/documents/contract_lifecycle/dashboard/index.html`
4. **Entity 3 — `ClmNegotiationRound` (7 files):**
   - `apps/documents/models/ContractLifecycle/ClmNegotiationRounds.py`
   - `apps/documents/forms/ContractLifecycle/ClmNegotiationRounds.py`
   - `apps/documents/views/ContractLifecycle/ClmNegotiationRounds.py`
   - `apps/documents/urls/ContractLifecycle/ClmNegotiationRounds.py`
   - `templates/documents/contract_lifecycle/clm_negotiation_round/list.html`
   - `templates/documents/contract_lifecycle/clm_negotiation_round/detail.html`
   - `templates/documents/contract_lifecycle/clm_negotiation_round/form.html`
5. **Entity 4 — `ClmObligation` (7 files):**
   - `apps/documents/models/ContractLifecycle/ClmObligations.py`
   - `apps/documents/forms/ContractLifecycle/ClmObligations.py`
   - `apps/documents/views/ContractLifecycle/ClmObligations.py`
   - `apps/documents/urls/ContractLifecycle/ClmObligations.py`
   - `templates/documents/contract_lifecycle/clm_obligation/list.html`
   - `templates/documents/contract_lifecycle/clm_obligation/detail.html`
   - `templates/documents/contract_lifecycle/clm_obligation/form.html`
6. **Integrate — new package `__init__.py` (4 files):**
   - `apps/documents/models/ContractLifecycle/__init__.py`
   - `apps/documents/forms/ContractLifecycle/__init__.py`
   - `apps/documents/views/ContractLifecycle/__init__.py`
   - `apps/documents/urls/ContractLifecycle/__init__.py`
7. **Integrate — surgical edits to existing files (9 files + 1 migration):**
   - `apps/documents/models/IntegrationEcosystem/DocumentExternalConnectors.py`
   - `apps/documents/models/AuditReporting/DocumentAuditTrails.py`
   - `apps/documents/models/__init__.py`
   - `apps/documents/forms/__init__.py`
   - `apps/documents/views/__init__.py`
   - `apps/documents/urls/__init__.py` (BOTH import AND `+ contract_lifecycle_urls` concatenation!)
   - `apps/documents/admin.py` (register all 4 models with computed/timestamp fields read-only)
   - `apps/documents/management/commands/seed_documents.py`
   - `apps/core/navigation.py` (`LIVE_LINKS["13.16"]`)
   - `apps/documents/migrations/0032_*.py` (generated by `makemigrations`)

**Total new files before migration:** 36 files (1 service + 16 backend + 15 templates + 4 package `__init__.py`).
