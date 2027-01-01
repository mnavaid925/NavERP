# Build Contract — Sub-module 13.15: Electronic Forms & Data Capture (`apps/documents`)

> **Frozen before code (Phase 3.1 — L7).** Every model field, choice value, `max_length`, index/constraint
> name (`<= 30` chars, L65), form `Meta.fields` + exclusion list (L20/L22/L25/L49), URL pattern/name/order
> (literal before `<int:pk>` and `<str:token>`), decorator, and **every view context key** is pinned below.
> Any change to this contract requires updating this file first.

## 0. Conventions, Scope & Guardrails

- **App:** `apps/documents` (existing — do **NOT** touch `config/settings.py` or `config/urls.py`).
- **Package folder:** `ElectronicForms` in each of `models/`, `forms/`, `views/`, `urls/`.
- **Template root:** `templates/documents/electronic_forms/<entity>/<page>.html`.
- **Base class:** `TenantNumbered` (`apps/documents/models/_base.py`, 5-attempt retry raising `IntegrityError` per L62).
- **Form base:** `TenantUniqueMixin, TenantModelForm` (`apps/documents/forms/_common.py`, L49) + `reject_foreign()`.
- **Audit helper:**
  - `write_audit_log(request.user, obj, action, changes=..., tenant=request.tenant)` — exact signature (L66), short `action` verb `<= 10` chars (`"create"`, `"update"`, `"delete"`, `"publish"`, `"pause"`, `"archive"`, `"submit"`, `"approve"`, `"reject"`, `"generate"`, `"rotate"`, `"passcode"`, `"reorder"`).
  - Private `apps/documents/views/ElectronicForms/_audit.py`: `record_form_audit(request, *, tenant, document=None, version=None, action_type, details=None, is_success=True, failure_reason="", actor_override=_USE_REQUEST_USER, fallback_email="")` writing `DocumentAuditTrail`.
- **Additive `DocumentAuditTrail.ACTION_TYPE_CHOICES` & `ACTION_TYPE_CSS`** (`max_length=40`):
  - `("form_published", "Electronic Form Published")` -> `"badge-green"`
  - `("form_submitted", "Electronic Form Submitted")` -> `"badge-info"`
  - `("form_doc_generated", "Form Document Generated")` -> `"badge-green"`
  - `("form_step_approved", "Form Step Approved")` -> `"badge-green"`
  - `("form_step_rejected", "Form Step Rejected")` -> `"badge-red"`
- **Theme classes verified in `static/css/theme.css`:**
  - Badges: `badge-amber`, `badge-green`, `badge-info`, `badge-muted`, `badge-red`, `badge-slate` (L33).
  - Stat icons: `blue`, `green`, `orange`, `purple`, `red`, `slate`.
  - Text helpers: `text-brand`, `text-danger`, `text-muted`, `text-ok`, `text-red`, `text-right`, `text-warn`.
- **Honesty guardrails (0.8 / 0.12 / 0.16):**
  - `NULL != 0` for `completion_seconds` and `field_completion_pct` (render `—` when `None`).
  - No outbound email/SMS/push worker, no binary PDF/DOCX renderer, no Service Worker/IndexedDB background sync engine, no scheduled SLA escalation daemon, no external CAPTCHA/WAF.
- **Safety guardrails:**
  - No `django.template.Template(user_content)` (NO SSTI) — explicit `{{token}}` regex replacement with `django.utils.html.escape` for HTML output.
  - No `eval()` / `exec()` — safe condition evaluator reusing `DocumentRoutingRule.SUPPORTED_OPERATORS` (with regex length cap `<= 200` and bounded execution check via safe string/list handling) + safe AST arithmetic evaluator for `calculated` fields (`+`, `-`, `*`, `/`, unary `+/-`, numeric literals, field refs, `round`/`min`/`max`/`sum`).
  - `_csv_safe` applied to every cell in CSV exports.
  - `validate_safe_doc_upload` applied to `uploaded_attachment`.
  - Pop-once session reveal keys (L25, never `messages`):
    - `_ef_token_reveal`: `{"pk": form.pk, "token": raw_public_token}` (shown once on `electronic_form_detail` after `rotate_token`).
    - `_ef_resume_reveal`: `{"pk": submission.pk, "token": raw_resume_token}` (shown once on draft-save / public confirmation).
- **MariaDB 10.4 compatibility:** NO partial `UniqueConstraint(condition=...)` on `offline_client_id`; idempotency is enforced inside `transaction.atomic()` with `select_for_update()` on `ElectronicForm`.
- **Commit rule:** one file per commit, explicit `-- 'path'` pathspec (L53), PowerShell-safe, no `git push`.

---

## 1. Service Module — `apps/documents/services/electronic_forms.py`

Public functions (pure/testable, no HTTP objects required except optional `actor`/`request`):
- `HEX_COLOR_RE = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")`
- `SUPPORTED_FIELD_TYPES`: tuple of 20 field types matching `ElectronicForm` schema spec.
- `SAFE_TRANSFORMS`: `("none", "uppercase", "lowercase", "title", "date_iso", "currency_2dp", "default_fallback")`
- `validate_schema_json(schema)` -> `(is_valid: bool, errors: list[str], normalized_fields: list[dict])`
- `validate_logic_rules_json(rules, field_keys: set[str])` -> `(is_valid: bool, errors: list[str])`
- `validate_redirect_url(url)` -> `bool` (allows `""`, single-slash relative `/...` not starting with `//`, or `http://`/`https://` with netloc; rejects `javascript:`, `data:`, `//evil.com`).
- `safe_eval_arithmetic(expression: str, context: dict)` -> `float | int | None` (AST-only, rejects calls outside `round/min/max/sum`, rejects power/shifts/attribute access/subscripts, rejects division by zero -> `None`).
- `evaluate_condition(condition: dict, data: dict)` -> `bool` (supports `DocumentRoutingRule.SUPPORTED_OPERATORS`; rejects regex > 200 chars or nested-quantifier risk safely; handles invalid regex as `False`).
- `evaluate_conditions(rule_or_list, data: dict, default_logic="all_and")` -> `bool`
- `evaluate_form_logic(form_schema: list, logic_rules: list, response_data: dict)` -> `dict` (`visible_fields`, `hidden_fields`, `required_fields`, `skipped_fields`, `computed_values`, `skip_to_page`).
- `validate_submission_payload(schema_json, logic_rules_json, response_data, *, uploaded_file=None)` -> `dict` (`validation_status`: `"valid"|"invalid"|"warning"`, `errors`: list[dict], `computed_values`: dict, `total_visible_fields`: int, `answered_fields_count`: int, `field_completion_pct`: `Decimal | None`, `skipped_fields`: list[str], `visible_fields`: list[str]).
- `canonical_submission_hash(response_data: dict)` -> `str` (64-char SHA-256 hex over sorted compact JSON).
- `apply_transform(value, transform: str, default_value="")` -> `str`
- `render_template_tokens(template_text: str, values: dict, *, output_format: str = "html", default_fallback: str = "")` -> `str` (regex `\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}`; escapes values with `django.utils.html.escape` when `output_format == "html"`, does NOT escape raw markdown/plain text, NEVER invokes `Template(...)`).
- `build_merge_values(rule: FormDocumentRule, submission: ElectronicFormSubmission)` -> `dict` (merges `response_data_json` + `computed_values_json` + built-in safe metadata tokens `form_number`, `form_title`, `submission_number`, `submitted_at`, `submitter_name`, `submitter_email`, applying `field_mapping_json` transforms).
- `assemble_document_content(rule: FormDocumentRule, submission: ElectronicFormSubmission)` -> `dict` (`title`, `content`, `output_format`, `included_sections`, `skipped_sections`, `merge_values`).
- `run_document_rule(rule: FormDocumentRule, submission: ElectronicFormSubmission, *, actor=None, request=None)` -> `dict` (`ok`, `skipped`, `reason`, `draft`, `document`, `version`, `metadata_created`, `record_declaration`, `approval_workflow`, `process_instance`).
- `run_matching_document_rules(submission: ElectronicFormSubmission, trigger_event: str, *, actor=None, request=None)` -> `list[dict]`.
- `is_safe_public_redirect(url)` alias of `validate_redirect_url`.
- `compute_form_analytics(tenant, *, form=None, date_from=None, date_to=None)` -> `dict` (volume, status/channel breakdowns, avg/median/min/max `completion_seconds` with `None` when empty, per-field completion % honoring `skipped_fields`, drop-off by `last_field_interacted`, funnel counts, daily trend series).
- `is_submission_step_overdue(submission, step, now=None)` -> `bool` (read-time check only, honest — no background daemon).

---

## 2. Models (`apps/documents/models/ElectronicForms/`)

### 2.1 `ElectronicForm` (`NUMBER_PREFIX = "DFRM"`, file `ElectronicForms.py`)

**CHOICES & CSS dicts:**
- `CATEGORY_CHOICES` (`max_length=24`): `intake`, `onboarding`, `compliance`, `request`, `survey`, `inspection`, `incident`, `vendor`, `hr`, `other`.
- `STATUS_CHOICES` (`max_length=16`): `draft`, `published`, `paused`, `archived`.
- `LAYOUT_MODE_CHOICES` (helper constant for theme JSON): `single_page`, `multi_step_wizard`, `conversational_one_by_one`.
- `STATUS_CSS`: `draft`=`badge-slate`, `published`=`badge-green`, `paused`=`badge-amber`, `archived`=`badge-muted`.
- `CATEGORY_CSS`: `intake`=`badge-info`, `onboarding`=`badge-green`, `compliance`=`badge-amber`, `request`=`badge-info`, `survey`=`badge-slate`, `inspection`=`badge-amber`, `incident`=`badge-red`, `vendor`=`badge-slate`, `hr`=`badge-info`, `other`=`badge-muted`.
- `DEFAULT_DOCUMENT_TYPE_CHOICES` = `Document.DOCUMENT_TYPE_CHOICES` (`max_length=40`).
- `DEFAULT_CLASSIFICATION_CHOICES` = `Document.CLASSIFICATION_CHOICES` (`max_length=20`).

**Fields:**
- `title` CharField(200)
- `slug` SlugField(100)
- `description` TextField(blank=True)
- `category` CharField(24, choices=CATEGORY_CHOICES, default="intake", db_index=True)
- `status` CharField(16, choices=STATUS_CHOICES, default="draft", db_index=True)
- `version_number` PositiveIntegerField(default=1)
- `published_at` DateTimeField(null=True, blank=True)
- `schema_json` JSONField(default=list, blank=True) — list of field dicts (or dict with `pages`/`fields`, normalized by service helper; canonical shape: list of field dicts `{"key", "label", "type", "page", "order", "required", "placeholder", "help_text", "options", "validation", "formula", "subfields"}` or `{"pages": [...], "fields": [...]}` — service accepts both!)
- `logic_rules_json` JSONField(default=list, blank=True) — list of rule dicts `{"id", "logic", "conditions": [{"field", "operator", "value"}], "action": "show"|"hide"|"require"|"skip_to_page"|"calculate", "target_field", "target_page", "formula"}`
- `theme_config_json` JSONField(default=dict, blank=True) — `layout_mode`, `show_progress_bar`, `submit_button_label`, `confirmation_title`, `confirmation_message`, `redirect_url`
- `accent_color` CharField(7, default="#2563EB", validators=[HEX_COLOR_VALIDATOR]) — dedicated validated field (L26!)
- `allow_web_intake` BooleanField(default=True)
- `allow_mobile_intake` BooleanField(default=True)
- `allow_kiosk_mode` BooleanField(default=False)
- `allow_anonymous_public` BooleanField(default=False, db_index=True)
- `public_token` CharField(64, unique=True, editable=False)
- `require_passcode` BooleanField(default=False)
- `passcode_hash` CharField(128, blank=True, editable=False)
- `kiosk_auto_reset_seconds` PositiveIntegerField(default=15, validators=[MinValueValidator(1)])
- `kiosk_idle_timeout_seconds` PositiveIntegerField(default=120, validators=[MinValueValidator(1)])
- `allow_save_and_resume` BooleanField(default=False)
- `allow_offline_cache` BooleanField(default=False)
- `consent_required` BooleanField(default=False)
- `rate_limit_per_hour` PositiveIntegerField(default=60, validators=[MinValueValidator(1)])
- `max_submissions` PositiveIntegerField(null=True, blank=True)
- `opens_at` DateTimeField(null=True, blank=True)
- `closes_at` DateTimeField(null=True, blank=True)
- `default_folder` FK(`documents.DocumentFolder`, SET_NULL, null=True, blank=True, related_name="electronic_forms")
- `metadata_schema` FK(`documents.MetadataSchema`, SET_NULL, null=True, blank=True, related_name="electronic_forms")
- `retention_schedule` FK(`documents.RetentionSchedule`, SET_NULL, null=True, blank=True, related_name="electronic_forms")
- `process_definition` FK(`documents.DocumentProcessDefinition`, SET_NULL, null=True, blank=True, related_name="electronic_forms")
- `default_kiosk_device` FK(`documents.MobileDevice`, SET_NULL, null=True, blank=True, related_name="kiosk_electronic_forms")
- `consent_purpose` FK(`core.ConsentPurpose`, SET_NULL, null=True, blank=True, related_name="electronic_forms")
- `notification_rule` FK(`core.NotificationRule`, SET_NULL, null=True, blank=True, related_name="electronic_forms")
- `department` FK(`core.OrgUnit`, SET_NULL, null=True, blank=True, related_name="electronic_forms")
- `owner` FK(`settings.AUTH_USER_MODEL`, SET_NULL, null=True, blank=True, related_name="owned_electronic_forms")
- `default_document_type` CharField(40, choices=Document.DOCUMENT_TYPE_CHOICES, default="general")
- `default_classification` CharField(20, choices=Document.CLASSIFICATION_CHOICES, default="internal")
- `view_count` PositiveIntegerField(default=0)
- `start_count` PositiveIntegerField(default=0)
- `submission_count` PositiveIntegerField(default=0)

**Constraints & Indexes (`<= 30` chars):**
- `UniqueConstraint(["tenant", "number"], name="doc_dfrm_ten_num_uniq")`
- `UniqueConstraint(["tenant", "slug"], name="doc_dfrm_ten_slug_uniq")`
- `Index(["tenant", "status"], name="doc_dfrm_tnt_sts_idx")`
- `Index(["tenant", "category"], name="doc_dfrm_tnt_cat_idx")`
- `Index(["tenant", "allow_anonymous_public"], name="doc_dfrm_tnt_pub_idx")`
- `Index(["tenant", "owner"], name="doc_dfrm_tnt_own_idx")`

**Methods / Properties:**
- `save()`: auto-generates unique `public_token` via `secrets.token_urlsafe(32)` with 5-attempt collision retry raising `IntegrityError` on exhaustion (L62); auto-populates `slug` if blank.
- `rotate_public_token(save=True)` -> returns new raw `public_token` (with 5-attempt uniqueness retry raising `IntegrityError`).
- `set_passcode(raw_passcode)` -> sets `passcode_hash = make_password(raw_passcode)` and `require_passcode = True`.
- `clear_passcode()` -> clears `passcode_hash = ""` and `require_passcode = False`.
- `check_passcode(raw_passcode)` -> constant-time `check_password`; returns `False` if `not raw_passcode or not self.passcode_hash`.
- `has_passcode` property -> `bool(self.passcode_hash)`.
- `is_within_window(now=None)` property/method -> checks `opens_at`/`closes_at`.
- `status_badge`, `category_badge`, `layout_mode`, `field_list` properties.
- `clean()`: `closes_at >= opens_at`, `kiosk_auto_reset_seconds >= 1`, `rate_limit_per_hour >= 1`, `accent_color` hex check, `theme_config_json.redirect_url` safe check, same-tenant FK validation (guarded on `self.tenant_id`).

---

### 2.2 `ElectronicFormSubmission` (`NUMBER_PREFIX = "DFSB"`, file `ElectronicFormSubmissions.py`)

**CHOICES & CSS dicts:**
- `CHANNEL_CHOICES` (`max_length=20`): `web`, `mobile`, `kiosk`, `internal_staff`, `api_import`, `offline_synced`.
- `STATUS_CHOICES` (`max_length=24`): `draft`, `submitted`, `validating`, `pending_approval`, `changes_requested`, `approved`, `rejected`, `completed`, `spam`, `withdrawn`.
- `VALIDATION_STATUS_CHOICES` (`max_length=16`): `valid`, `invalid`, `warning`.
- `STATUS_CSS`: `draft`=`badge-slate`, `submitted`=`badge-info`, `validating`=`badge-info`, `pending_approval`=`badge-amber`, `changes_requested`=`badge-amber`, `approved`=`badge-green`, `rejected`=`badge-red`, `completed`=`badge-green`, `spam`=`badge-red`, `withdrawn`=`badge-muted`.
- `CHANNEL_CSS`: `web`=`badge-info`, `mobile`=`badge-info`, `kiosk`=`badge-amber`, `internal_staff`=`badge-slate`, `api_import`=`badge-slate`, `offline_synced`=`badge-muted`.
- `VALIDATION_STATUS_CSS`: `valid`=`badge-green`, `invalid`=`badge-red`, `warning`=`badge-amber`.

**Fields:**
- `form` FK(`documents.ElectronicForm`, CASCADE, related_name="submissions")
- `submission_channel` CharField(20, choices=CHANNEL_CHOICES, default="web", db_index=True)
- `form_version_snapshot` PositiveIntegerField(default=1)
- `schema_snapshot_json` JSONField(default=list, blank=True)
- `status` CharField(24, choices=STATUS_CHOICES, default="draft", db_index=True)
- `response_data_json` JSONField(default=dict, blank=True)
- `computed_values_json` JSONField(default=dict, blank=True)
- `validation_status` CharField(16, choices=VALIDATION_STATUS_CHOICES, default="valid", db_index=True)
- `validation_errors_json` JSONField(default=list, blank=True)
- `step_history_json` JSONField(default=list, blank=True)
- `current_step_order` PositiveIntegerField(default=0)
- `started_at` DateTimeField(null=True, blank=True)
- `submitted_at` DateTimeField(null=True, blank=True)
- `completed_at` DateTimeField(null=True, blank=True)
- `completion_seconds` PositiveIntegerField(null=True, blank=True)
- `total_visible_fields` PositiveIntegerField(default=0)
- `answered_fields_count` PositiveIntegerField(default=0)
- `field_completion_pct` DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
- `last_field_interacted` CharField(80, blank=True)
- `offline_client_id` CharField(64, blank=True, db_index=True)
- `resume_token_hash` CharField(64, null=True, blank=True, unique=True, editable=False)
- `submitter_user` FK(`settings.AUTH_USER_MODEL`, SET_NULL, null=True, blank=True, related_name="electronic_form_submissions")
- `submitter_party` FK(`core.Party`, SET_NULL, null=True, blank=True, related_name="electronic_form_submissions")
- `submitter_name` CharField(150, blank=True)
- `submitter_email` EmailField(blank=True)
- `ip_address` GenericIPAddressField(null=True, blank=True)
- `user_agent` CharField(255, blank=True)
- `consent_captured` BooleanField(default=False)
- `consent_timestamp` DateTimeField(null=True, blank=True)
- `consent_record` FK(`core.ConsentRecord`, SET_NULL, null=True, blank=True, related_name="electronic_form_submissions")
- `signature_data_ref` CharField(128, blank=True)
- `submission_hash` CharField(64, blank=True, editable=False)
- `uploaded_attachment` FileField(upload_to="documents/electronic_forms/%Y/%m/", null=True, blank=True)
- `kiosk_device` FK(`documents.MobileDevice`, SET_NULL, null=True, blank=True, related_name="electronic_form_submissions")
- `generated_draft` FK(`documents.DocumentDraft`, SET_NULL, null=True, blank=True, related_name="source_form_submissions")
- `generated_document` FK(`documents.Document`, SET_NULL, null=True, blank=True, related_name="source_form_submissions")
- `generated_version` FK(`documents.DocumentVersion`, SET_NULL, null=True, blank=True, related_name="source_form_submissions")
- `approval_workflow` FK(`documents.DocumentApprovalWorkflow`, SET_NULL, null=True, blank=True, related_name="source_form_submissions")
- `process_instance` FK(`documents.DocumentProcessInstance`, SET_NULL, null=True, blank=True, related_name="source_form_submissions")
- `record_declaration` FK(`documents.RecordDeclaration`, SET_NULL, null=True, blank=True, related_name="source_form_submissions")
- `notes` TextField(blank=True)

**Constraints & Indexes (`<= 30` chars):**
- `UniqueConstraint(["tenant", "number"], name="doc_dfsb_ten_num_uniq")`
- `Index(["tenant", "form"], name="doc_dfsb_tnt_frm_idx")`
- `Index(["tenant", "status"], name="doc_dfsb_tnt_sts_idx")`
- `Index(["tenant", "submission_channel"], name="doc_dfsb_tnt_chn_idx")`
- `Index(["tenant", "submitted_at"], name="doc_dfsb_tnt_sub_idx")`
- `Index(["tenant", "offline_client_id"], name="doc_dfsb_tnt_off_idx")`
- `Index(["tenant", "validation_status"], name="doc_dfsb_tnt_val_idx")`

**Methods / Properties:**
- `issue_resume_token()` -> generates `secrets.token_urlsafe(32)`, stores SHA-256 hex in `resume_token_hash`, returns raw token (5-attempt uniqueness retry raising `IntegrityError`).
- `clear_resume_token()` -> sets `resume_token_hash = None`.
- `hash_resume_token(raw_token)` classmethod -> SHA-256 hex string.
- `compute_submission_hash()` -> canonical SHA-256 hex of `response_data_json`.
- `verify_integrity()` -> constant-time `hmac.compare_digest` comparing stored `submission_hash` vs recomputed hash (`None` if blank hash).
- `compute_completion_seconds()` -> integer seconds when both `started_at` and `submitted_at` exist and `submitted_at >= started_at`, else `None`.
- `status_badge`, `channel_badge`, `validation_status_badge`, `submitter_display` properties.

---

### 2.3 `FormDocumentRule` (`NUMBER_PREFIX = "DFGN"`, file `FormDocumentRules.py`)

**CHOICES & CSS dicts:**
- `TRIGGER_EVENT_CHOICES` (`max_length=28`): `on_submit`, `on_validation_pass`, `on_approval_complete`, `on_step_approved`, `manual`.
- `OUTPUT_MODE_CHOICES` (`max_length=28`): `create_draft`, `create_document`, `create_version`, `populate_metadata_only`.
- `OUTPUT_FORMAT_CHOICES` (`max_length=20`): `html`, `markdown`, `plain_text`, `json_snapshot`.
- `TRIGGER_EVENT_CSS`: `on_submit`=`badge-info`, `on_validation_pass`=`badge-green`, `on_approval_complete`=`badge-green`, `on_step_approved`=`badge-amber`, `manual`=`badge-slate`.
- `OUTPUT_MODE_CSS`: `create_draft`=`badge-slate`, `create_document`=`badge-green`, `create_version`=`badge-info`, `populate_metadata_only`=`badge-amber`.
- `OUTPUT_FORMAT_CSS`: `html`=`badge-info`, `markdown`=`badge-slate`, `plain_text`=`badge-muted`, `json_snapshot`=`badge-amber`.

**Fields:**
- `form` FK(`documents.ElectronicForm`, CASCADE, related_name="document_rules")
- `name` CharField(150)
- `is_active` BooleanField(default=True, db_index=True)
- `priority` PositiveIntegerField(default=100)
- `trigger_event` CharField(28, choices=TRIGGER_EVENT_CHOICES, default="on_submit", db_index=True)
- `output_mode` CharField(28, choices=OUTPUT_MODE_CHOICES, default="create_draft")
- `output_format` CharField(20, choices=OUTPUT_FORMAT_CHOICES, default="html")
- `template` FK(`documents.DocumentTemplate`, SET_NULL, null=True, blank=True, related_name="form_document_rules")
- `target_folder` FK(`documents.DocumentFolder`, SET_NULL, null=True, blank=True, related_name="form_document_rules")
- `target_document` FK(`documents.Document`, SET_NULL, null=True, blank=True, related_name="form_document_rules")
- `metadata_schema` FK(`documents.MetadataSchema`, SET_NULL, null=True, blank=True, related_name="form_document_rules")
- `title_pattern` CharField(255, default="{{form_title}} - {{submission_number}}")
- `condition_json` JSONField(default=dict, blank=True)
- `field_mapping_json` JSONField(default=dict, blank=True)
- `conditional_sections_json` JSONField(default=list, blank=True)
- `metadata_mapping_json` JSONField(default=dict, blank=True)
- `naming_tags_pattern` CharField(255, blank=True)
- `target_document_type` CharField(40, choices=Document.DOCUMENT_TYPE_CHOICES, default="general")
- `target_classification` CharField(20, choices=Document.CLASSIFICATION_CHOICES, default="internal")
- `auto_declare_record` BooleanField(default=False)
- `retention_schedule` FK(`documents.RetentionSchedule`, SET_NULL, null=True, blank=True, related_name="form_document_rules")
- `auto_start_approval` BooleanField(default=False)
- `auto_start_process` BooleanField(default=False)
- `process_definition` FK(`documents.DocumentProcessDefinition`, SET_NULL, null=True, blank=True, related_name="form_document_rules")
- `webhook_trigger` FK(`documents.DocumentWebhookTrigger`, SET_NULL, null=True, blank=True, related_name="form_document_rules")
- `notes` TextField(blank=True)

**Constraints & Indexes (`<= 30` chars):**
- `UniqueConstraint(["tenant", "number"], name="doc_dfgn_ten_num_uniq")`
- `Index(["tenant", "form"], name="doc_dfgn_tnt_frm_idx")`
- `Index(["tenant", "trigger_event"], name="doc_dfgn_tnt_trg_idx")`
- `Index(["tenant", "is_active"], name="doc_dfgn_tnt_act_idx")`

**Clean rules:** `auto_declare_record` requires `retention_schedule`; `auto_start_process` requires `process_definition`; `output_mode == "create_draft"` / `"create_document"` recommend `template` (not mandatory — falls back to formatted submission summary).

---

### 2.4 `FormWorkflowStep` (`NUMBER_PREFIX = "DFWF"`, file `FormWorkflowSteps.py`)

**CHOICES & CSS dicts:**
- `STEP_TYPE_CHOICES` (`max_length=24`): `review`, `approval`, `parallel_all`, `parallel_first`, `edit_enrich`, `generate_document`, `notify_only`, `route_to_bpm`, `signature_gate`.
- `ASSIGNMENT_MODE_CHOICES` (`max_length=28`): `specific_user`, `role_pool`, `org_unit`, `form_submitter_manager`, `field_email_value`.
- `ON_APPROVE_ACTION_CHOICES` (`max_length=24`): `next_step`, `jump_to_step`, `complete`, `generate_document`, `launch_process`.
- `ON_REJECT_ACTION_CHOICES` (`max_length=24`): `reject_final`, `return_to_submitter`, `return_to_step`, `escalate`.
- `STEP_TYPE_CSS`: `review`=`badge-info`, `approval`=`badge-amber`, `parallel_all`=`badge-amber`, `parallel_first`=`badge-amber`, `edit_enrich`=`badge-info`, `generate_document`=`badge-green`, `notify_only`=`badge-slate`, `route_to_bpm`=`badge-info`, `signature_gate`=`badge-red`.
- `ASSIGNMENT_MODE_CSS`: `specific_user`=`badge-info`, `role_pool`=`badge-slate`, `org_unit`=`badge-info`, `form_submitter_manager`=`badge-amber`, `field_email_value`=`badge-muted`.

**Fields:**
- `form` FK(`documents.ElectronicForm`, CASCADE, related_name="workflow_steps")
- `step_order` PositiveIntegerField(default=10)
- `name` CharField(150)
- `description` TextField(blank=True)
- `step_type` CharField(24, choices=STEP_TYPE_CHOICES, default="approval", db_index=True)
- `assignment_mode` CharField(28, choices=ASSIGNMENT_MODE_CHOICES, default="specific_user", db_index=True)
- `assignee_user` FK(`settings.AUTH_USER_MODEL`, SET_NULL, null=True, blank=True, related_name="assigned_form_workflow_steps")
- `assignee_role` FK(`accounts.Role`, SET_NULL, null=True, blank=True, related_name="assigned_form_workflow_steps")
- `assignee_org_unit` FK(`core.OrgUnit`, SET_NULL, null=True, blank=True, related_name="assigned_form_workflow_steps")
- `assignee_field_key` CharField(80, blank=True)
- `condition_json` JSONField(default=dict, blank=True)
- `on_approve_action` CharField(24, choices=ON_APPROVE_ACTION_CHOICES, default="next_step")
- `on_approve_target_step` PositiveIntegerField(null=True, blank=True)
- `on_reject_action` CharField(24, choices=ON_REJECT_ACTION_CHOICES, default="reject_final")
- `on_reject_target_step` PositiveIntegerField(null=True, blank=True)
- `sla_hours` PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
- `escalation_user` FK(`settings.AUTH_USER_MODEL`, SET_NULL, null=True, blank=True, related_name="escalated_form_workflow_steps")
- `escalation_role` FK(`accounts.Role`, SET_NULL, null=True, blank=True, related_name="escalated_form_workflow_steps")
- `notification_template` FK(`core.NotificationTemplate`, SET_NULL, null=True, blank=True, related_name="form_workflow_steps")
- `notification_rule` FK(`core.NotificationRule`, SET_NULL, null=True, blank=True, related_name="form_workflow_steps")
- `notify_submitter_on_enter` BooleanField(default=False)
- `notify_submitter_on_complete` BooleanField(default=False)
- `is_required` BooleanField(default=True)
- `is_active` BooleanField(default=True, db_index=True)

**Constraints & Indexes (`<= 30` chars):**
- `UniqueConstraint(["tenant", "number"], name="doc_dfwf_ten_num_uniq")`
- `Index(["tenant", "form", "step_order"], name="doc_dfwf_tnt_frm_ord_idx")`
- `Index(["tenant", "is_active"], name="doc_dfwf_tnt_act_idx")`
- `Index(["tenant", "step_type"], name="doc_dfwf_tnt_typ_idx")`
- `Index(["tenant", "assignment_mode"], name="doc_dfwf_tnt_asg_idx")`

**Clean rules:**
- `assignment_mode == "specific_user"` -> `assignee_user` required
- `assignment_mode == "role_pool"` -> `assignee_role` required
- `assignment_mode == "org_unit"` -> `assignee_org_unit` required
- `assignment_mode == "field_email_value"` -> `assignee_field_key` required
- `on_approve_action == "jump_to_step"` -> `on_approve_target_step` required
- `on_reject_action == "return_to_step"` -> `on_reject_target_step` required

---

## 3. Forms (`apps/documents/forms/ElectronicForms/`)

All forms inherit `(TenantUniqueMixin, TenantModelForm)` (except standalone non-model forms) and call `reject_foreign(...)` on every FK field.

- **`ElectronicFormForm`**:
  - `Meta.fields`: `["title", "slug", "description", "category", "schema_json", "logic_rules_json", "theme_config_json", "accent_color", "allow_web_intake", "allow_mobile_intake", "allow_kiosk_mode", "allow_anonymous_public", "require_passcode", "kiosk_auto_reset_seconds", "kiosk_idle_timeout_seconds", "allow_save_and_resume", "allow_offline_cache", "consent_required", "rate_limit_per_hour", "max_submissions", "opens_at", "closes_at", "default_folder", "metadata_schema", "retention_schedule", "process_definition", "default_kiosk_device", "consent_purpose", "notification_rule", "department", "default_document_type", "default_classification"]`
  - **Excluded:** `tenant`, `number`, `owner`, `status`, `version_number`, `published_at`, `public_token`, `passcode_hash`, `view_count`, `start_count`, `submission_count`, `created_at`, `updated_at`.
  - Validates JSON fields (`schema_json`, `logic_rules_json`, `theme_config_json`), `redirect_url`, `accent_color`, `closes_at >= opens_at`, tenant FK scoping.
- **`ElectronicFormPasscodeForm`** (plain `forms.Form`, write-only):
  - Fields: `passcode` (CharField, min_length=4, max_length=64, `PasswordInput(render_value=False)`), `confirm_passcode` (same), `clear_passcode` (BooleanField, required=False).
- **`ElectronicFormSubmissionForm`**:
  - `Meta.fields`: `["form", "submission_channel", "response_data_json", "offline_client_id", "submitter_party", "submitter_name", "submitter_email", "consent_captured", "signature_data_ref", "uploaded_attachment", "kiosk_device", "notes"]`
  - **Excluded:** `tenant`, `number`, `form_version_snapshot`, `schema_snapshot_json`, `status`, `computed_values_json`, `validation_status`, `validation_errors_json`, `step_history_json`, `current_step_order`, `started_at`, `submitted_at`, `completed_at`, `completion_seconds`, `total_visible_fields`, `answered_fields_count`, `field_completion_pct`, `last_field_interacted`, `resume_token_hash`, `ip_address`, `user_agent`, `consent_timestamp`, `submission_hash`, `submitter_user`, `consent_record`, `generated_draft`, `generated_document`, `generated_version`, `approval_workflow`, `process_instance`, `record_declaration`, `created_at`, `updated_at`.
  - Validates `uploaded_attachment` via `validate_safe_doc_upload`, `response_data_json` is a dict, tenant FK scoping.
- **`FormDocumentRuleForm`**:
  - `Meta.fields`: `["form", "name", "is_active", "priority", "trigger_event", "output_mode", "output_format", "template", "target_folder", "target_document", "metadata_schema", "title_pattern", "condition_json", "field_mapping_json", "conditional_sections_json", "metadata_mapping_json", "naming_tags_pattern", "target_document_type", "target_classification", "auto_declare_record", "retention_schedule", "auto_start_approval", "auto_start_process", "process_definition", "webhook_trigger", "notes"]`
  - **Excluded:** `tenant`, `number`, `created_at`, `updated_at`.
  - Enforces `auto_declare_record` -> `retention_schedule`, `auto_start_process` -> `process_definition`, tenant FK scoping.
- **`FormWorkflowStepForm`**:
  - `Meta.fields`: `["form", "step_order", "name", "description", "step_type", "assignment_mode", "assignee_user", "assignee_role", "assignee_org_unit", "assignee_field_key", "condition_json", "on_approve_action", "on_approve_target_step", "on_reject_action", "on_reject_target_step", "sla_hours", "escalation_user", "escalation_role", "notification_template", "notification_rule", "notify_submitter_on_enter", "notify_submitter_on_complete", "is_required", "is_active"]`
  - **Excluded:** `tenant`, `number`, `created_at`, `updated_at`.
  - Enforces assignment-mode & jump/return target requirements and tenant FK scoping.

---

## 4. URLs & Route Order (`apps/documents/urls/ElectronicForms/`)

All mounted under `/documents/` with `app_name = "documents"`. Literal segments appear **before** `<int:pk>/` and `<str:token>/`.

| Path | View | URL Name | Gate |
|------|------|----------|------|
| `forms/` | `electronic_form_list` | `electronic_form_list` | `@login_required` |
| `forms/create/` | `electronic_form_create` | `electronic_form_create` | `@login_required` |
| `forms/public/<str:token>/` | `electronic_form_public_intake` | `electronic_form_public_intake` | token + published + `allow_anonymous_public` |
| `forms/kiosk/<str:token>/` | `electronic_form_kiosk_intake` | `electronic_form_kiosk_intake` | token + published + `allow_kiosk_mode` + (`allow_anonymous_public` or authenticated matching tenant) |
| `forms/<int:pk>/` | `electronic_form_detail` | `electronic_form_detail` | `@login_required` |
| `forms/<int:pk>/edit/` | `electronic_form_edit` | `electronic_form_edit` | `@login_required` |
| `forms/<int:pk>/delete/` | `electronic_form_delete` | `electronic_form_delete` | `@tenant_admin_required` + POST |
| `forms/<int:pk>/builder/` | `electronic_form_builder` | `electronic_form_builder` | `@login_required` |
| `forms/<int:pk>/builder/save/` | `electronic_form_builder_save` | `electronic_form_builder_save` | `@login_required` + POST |
| `forms/<int:pk>/preview/` | `electronic_form_preview` | `electronic_form_preview` | `@login_required` |
| `forms/<int:pk>/publish/` | `electronic_form_publish` | `electronic_form_publish` | `@tenant_admin_required` + POST |
| `forms/<int:pk>/pause/` | `electronic_form_pause` | `electronic_form_pause` | `@tenant_admin_required` + POST |
| `forms/<int:pk>/archive/` | `electronic_form_archive` | `electronic_form_archive` | `@tenant_admin_required` + POST |
| `forms/<int:pk>/passcode/` | `electronic_form_set_passcode` | `electronic_form_set_passcode` | `@tenant_admin_required` + POST |
| `forms/<int:pk>/rotate-token/` | `electronic_form_rotate_token` | `electronic_form_rotate_token` | `@tenant_admin_required` + POST |
| `forms/submissions/` | `electronic_form_submission_list` | `electronic_form_submission_list` | `@login_required` |
| `forms/submissions/create/` | `electronic_form_submission_create` | `electronic_form_submission_create` | `@login_required` |
| `forms/submissions/inbox/` | `form_approval_inbox` | `form_approval_inbox` | `@login_required` |
| `forms/submissions/analytics/` | `electronic_form_analytics` | `electronic_form_analytics` | `@login_required` |
| `forms/submissions/export/` | `electronic_form_submission_export` | `electronic_form_submission_export` | `@login_required` |
| `forms/submissions/resume/<str:token>/` | `electronic_form_submission_resume` | `electronic_form_submission_resume` | hashed token + `draft` + `allow_save_and_resume` |
| `forms/submissions/<int:pk>/` | `electronic_form_submission_detail` | `electronic_form_submission_detail` | `@login_required` |
| `forms/submissions/<int:pk>/edit/` | `electronic_form_submission_edit` | `electronic_form_submission_edit` | `@login_required` |
| `forms/submissions/<int:pk>/delete/` | `electronic_form_submission_delete` | `electronic_form_submission_delete` | `@tenant_admin_required` + POST |
| `forms/submissions/<int:pk>/step-action/` | `electronic_form_submission_step_action` | `electronic_form_submission_step_action` | `@login_required` + POST |
| `forms/submissions/<int:pk>/generate-doc/` | `electronic_form_submission_generate_doc` | `electronic_form_submission_generate_doc` | `@login_required` + POST |
| `forms/doc-rules/` | `form_document_rule_list` | `form_document_rule_list` | `@login_required` |
| `forms/doc-rules/create/` | `form_document_rule_create` | `form_document_rule_create` | `@tenant_admin_required` |
| `forms/doc-rules/<int:pk>/` | `form_document_rule_detail` | `form_document_rule_detail` | `@login_required` |
| `forms/doc-rules/<int:pk>/edit/` | `form_document_rule_edit` | `form_document_rule_edit` | `@tenant_admin_required` |
| `forms/doc-rules/<int:pk>/delete/` | `form_document_rule_delete` | `form_document_rule_delete` | `@tenant_admin_required` + POST |
| `forms/doc-rules/<int:pk>/test-merge/` | `form_document_rule_test_merge` | `form_document_rule_test_merge` | `@login_required` + POST |
| `forms/workflow-steps/` | `form_workflow_step_list` | `form_workflow_step_list` | `@login_required` |
| `forms/workflow-steps/create/` | `form_workflow_step_create` | `form_workflow_step_create` | `@tenant_admin_required` |
| `forms/workflow-steps/reorder/` | `form_workflow_step_reorder` | `form_workflow_step_reorder` | `@tenant_admin_required` + POST |
| `forms/workflow-steps/<int:pk>/` | `form_workflow_step_detail` | `form_workflow_step_detail` | `@login_required` |
| `forms/workflow-steps/<int:pk>/edit/` | `form_workflow_step_edit` | `form_workflow_step_edit` | `@tenant_admin_required` |
| `forms/workflow-steps/<int:pk>/delete/` | `form_workflow_step_delete` | `form_workflow_step_delete` | `@tenant_admin_required` + POST |

*(Note: literal `forms/submissions/`, `forms/doc-rules/`, `forms/workflow-steps/` are all placed BEFORE `forms/<int:pk>/` in `urls/ElectronicForms/__init__.py` — Django never confuses them with `<int:pk>` anyway, and putting `submissions/`, `doc-rules/`, `workflow-steps/` before `electronic_forms` keeps routing crisp!)*

---

## 5. Exact View Context Keys (L7 — every template consumes ONLY these keys)

### 5.1 ElectronicForm views
- **`electronic_form_list`** (`templates/documents/electronic_forms/electronic_form/list.html`):
  `forms_list` (page object / rows), `page_obj`, `total_count`, `status_choices`, `category_choices`, `departments`, `stats` (`total`, `published`, `draft`, `kiosk_enabled`, `total_submissions`), filter-echo keys `q`, `status`, `category`, `department`.
- **`electronic_form_create` / `electronic_form_edit`** (`templates/documents/electronic_forms/electronic_form/form.html`):
  `form`, `obj` (None on create, instance on edit), `is_edit`, `title`, `cancel_url`.
- **`electronic_form_detail`** (`templates/documents/electronic_forms/electronic_form/detail.html`):
  `obj`, `token_once` (pop-once from session `_ef_token_reveal` when `pk == obj.pk`), `passcode_form`, `doc_rules`, `workflow_steps`, `recent_submissions`, `field_count`, `rule_count`, `step_count`, `submission_stats` (`total`, `submitted`, `pending_approval`, `completed`), `public_intake_url` (admin-only), `kiosk_intake_url` (admin-only), `public_token_prefix`, `is_form_admin`.
- **`electronic_form_builder`** (`templates/documents/electronic_forms/electronic_form/builder.html`):
  `obj`, `schema_json_str`, `logic_rules_json_str`, `theme_config_json_str`, `field_types`, `supported_operators`, `layout_modes`.
- **`electronic_form_preview`** (`templates/documents/electronic_forms/electronic_form/preview.html`):
  `obj`, `fields`, `logic_rules`, `theme_config`, `preview_result` (dict or None on GET), `submitted_values` (dict).
- **`electronic_form_public_intake`** (`templates/documents/electronic_forms/electronic_form/public_intake.html`):
  `obj`, `fields`, `logic_rules`, `theme_config`, `passcode_required`, `passcode_error`, `window_closed`, `cap_reached`, `rate_limited`, `submitted_ok`, `submission_ref`, `collision_generic`, `resume_token_once`, `validation_errors`, `submitted_values`, `submitter_name`, `submitter_email`, `consent_captured`, `is_kiosk` (False), `started_at_iso` (signed token).
- **`electronic_form_kiosk_intake`** (`templates/documents/electronic_forms/electronic_form/kiosk_intake.html`):
  Same keys as `electronic_form_public_intake` with `is_kiosk` (True), `auto_reset_seconds`, `idle_timeout_seconds`, `kiosk_device_name`.

### 5.2 ElectronicFormSubmission views
- **`electronic_form_submission_list`** (`templates/documents/electronic_forms/electronic_form_submission/list.html`):
  `submissions`, `page_obj`, `total_count`, `forms_qs`, `status_choices`, `channel_choices`, `validation_status_choices`, `stats` (`total`, `submitted`, `pending_approval`, `approved`, `rejected`, `completed`, `invalid`), `is_form_admin`, filter-echo keys `q`, `form_param`, `submission_channel`, `status`, `validation_status`, `date_from`, `date_to`.
- **`electronic_form_submission_create` / `electronic_form_submission_edit`** (`templates/documents/electronic_forms/electronic_form_submission/form.html`):
  `form`, `obj`, `is_edit`, `title`, `cancel_url`.
- **`electronic_form_submission_detail`** (`templates/documents/electronic_forms/electronic_form_submission/detail.html`):
  `obj`, `schema_fields`, `response_items` (list of `{key, label, value, skipped}`), `computed_items`, `validation_errors`, `step_history`, `active_step`, `is_step_overdue`, `integrity_valid` (`True`/`False`/`None`), `resume_token_once`, `matching_rules`, `doc_rules`, `step_actions` (list of allowed transitions filtered by status, self-approval block, and assignee authorization), `can_edit_submission`, `can_generate_doc`, `is_form_admin`.
- **`electronic_form_submission_resume`** (`templates/documents/electronic_forms/electronic_form_submission/resume.html`):
  `obj`, `form_obj`, `fields`, `logic_rules`, `theme_config`, `submitted_values`, `consent_captured`, `validation_errors`, `passcode_required`, `passcode_error`, `window_closed`, `cap_reached`, `rate_limited`, `resumed_ok`, `submitted_ok`, `submission_ref`.
- **`form_approval_inbox`** (`templates/documents/electronic_forms/approval_inbox/list.html`):
  `queue`, `page_obj`, `total_count`, `forms_qs`, `status_choices`, `overdue_count`, `pending_count`, `changes_requested_count`, filter-echo keys `q`, `form_param`, `status`.
- **`electronic_form_analytics`** (`templates/documents/electronic_forms/analytics/index.html`):
  `analytics` (dict from `compute_form_analytics`, incl. `conversion_suppressed_by_date`), `forms_qs`, `selected_form`, `date_from`, `date_to`, `channel_rows`, `status_rows`, `field_completion_rows`, `dropoff_rows`, `trend_rows`, `form_param`, `is_form_admin`.

### 5.3 FormDocumentRule views
- **`form_document_rule_list`** (`templates/documents/electronic_forms/form_document_rule/list.html`):
  `rules`, `page_obj`, `total_count`, `forms_qs`, `trigger_choices`, `output_mode_choices`, `output_format_choices`, `stats` (`total`, `active`, `auto_record`, `auto_process`), filter-echo keys `q`, `form_param`, `trigger_event`, `output_mode`, `output_format`, `is_active`.
- **`form_document_rule_create` / `form_document_rule_edit`** (`templates/documents/electronic_forms/form_document_rule/form.html`):
  `form`, `obj`, `is_edit`, `title`, `cancel_url`.
- **`form_document_rule_detail`** (`templates/documents/electronic_forms/form_document_rule/detail.html`):
  `obj`, `sample_submissions`, `merge_preview` (dict or None), `safe_transforms`.

### 5.4 FormWorkflowStep views
- **`form_workflow_step_list`** (`templates/documents/electronic_forms/form_workflow_step/list.html`):
  `steps`, `page_obj`, `total_count`, `forms_qs`, `step_type_choices`, `assignment_mode_choices`, `stats` (`total`, `active`, `required`, `with_sla`), filter-echo keys `q`, `form_param`, `step_type`, `assignment_mode`, `is_active`.
- **`form_workflow_step_create` / `form_workflow_step_edit`** (`templates/documents/electronic_forms/form_workflow_step/form.html`):
  `form`, `obj`, `is_edit`, `title`, `cancel_url`.
- **`form_workflow_step_detail`** (`templates/documents/electronic_forms/form_workflow_step/detail.html`):
  `obj`, `sibling_steps`.

---

## 6. Sidebar `LIVE_LINKS["13.15"]` (`apps/core/navigation.py`)

```python
    "13.15": {
        "Form Builder & Designer": "documents:electronic_form_list",
        "Electronic Form Submission": "documents:electronic_form_submission_list",
        "Form-Driven Document Generation": "documents:form_document_rule_list",
        "Form Workflow & Approval": "documents:form_approval_inbox",
        "Form Analytics & Reporting": "documents:electronic_form_analytics",
        "Workflow Step Blueprints": "documents:form_workflow_step_list",
    },
```
All 6 links resolve to staff-reachable HTTP 200 views (L32). Zero token-gated public/kiosk links in the sidebar.
