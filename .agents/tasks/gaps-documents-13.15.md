# Gap Register — Sub-module 13.15: Electronic Forms & Data Capture (`apps/documents`)

> Follows the mandatory gap-entry anatomy (`ID`, `Owner`, `Waiting For / Blocked On`, status checkbox, `Done When`). Immutable history: close entries by checking `[x]` with the resolving commit SHA or passing test; never delete an entry.

---

### `GAP-documents-13.15-01` — App-wide authenticated `/media/` download proxy & HTML sanitizer
- **Status:** `[ ]` open
- **Owner:** `apps/documents` cross-cutting security hardening pass (13.2 `version_control` & shared upload helpers)
- **Waiting For / Blocked On:** Scoped outside 13.15 Phase 5 (`C7` already applied UUID-prefixed filenames and stdlib active-tag/event-attr/URI stripping in `apps/documents/services/electronic_forms.py`, commit `e0fc6750`, without altering sibling 13.2 `version_control` views/templates). Waiting for dedicated DMS hardening pass + dependency approval if installing `nh3` or `bleach`.
- **Scope:**
  - `DocumentVersion.file` and `ElectronicFormSubmission.uploaded_attachment` are linked directly under `MEDIA_URL` in sibling templates rather than served via an authenticated Django download proxy.
  - Needs `Content-Disposition: attachment` (`as_attachment=True`), `X-Content-Type-Options: nosniff`, tenant-scoped permission checks, server-side magic-byte MIME validation, and a full allowlist HTML sanitizer (`nh3`/`bleach`) for rich HTML document/template bodies.
- **Done When:**
  - Authenticated proxy views serve `DocumentVersion.file` and `ElectronicFormSubmission.uploaded_attachment` with `tenant=request.tenant`, `as_attachment=True`, and `X-Content-Type-Options: nosniff`.
  - Direct anonymous `/media/documents/...` access is blocked in deployment config (nginx/Apache) and verified by security tests.
  - Uploaded files pass magic-byte signature verification matching allowed extensions, and HTML template bodies are sanitized with an allowlist sanitizer (`nh3`/`bleach`).

### `GAP-documents-13.15-02` — MariaDB 10.4 lack of partial `UniqueConstraint(condition=...)` for `offline_client_id`
- **Status:** `[~]` deferred — DB engine constraint (MariaDB 10.4); mitigated in application code via `select_for_update()`
- **Owner:** Infrastructure / DB upgrade track (`apps/documents`)
- **Waiting For / Blocked On:** MariaDB 10.4 does not enforce partial unique indexes (`UniqueConstraint(..., condition=Q(offline_client_id__gt=""))`, Django warning `models.W036`). Currently mitigated inside `transaction.atomic()` with `ElectronicForm.objects.select_for_update()` + `.order_by("pk").first()` (`apps/documents/views/ElectronicForms/ElectronicForms.py`, commit `1d350f56`).
- **Done When:**
  - Database backend supports partial unique constraints (e.g. PostgreSQL or MariaDB version with equivalent support), the constraint `UniqueConstraint(fields=["tenant", "form", "offline_client_id"], condition=~Q(offline_client_id=""), name=...)` is migrated, and concurrent duplicate-POST tests verify DB-level uniqueness.

### `GAP-documents-13.15-03` — Pre-existing duplicate `signature_verify` URL pattern
- **Status:** `[ ]` open
- **Owner:** `apps/documents` routing maintenance (sub-module 13.x e-signatures, outside 13.15)
- **Waiting For / Blocked On:** Pre-existing duplicate `signature_verify` entry observed in `apps/documents/urls/__init__.py` during Phase 4 Pass 2 review; left untouched to stay inside 13.15 scope.
- **Done When:**
  - Duplicate `signature_verify` entry is removed from `apps/documents/urls/__init__.py`, `reverse("documents:signature_verify")` resolves deterministically to the intended view, and existing e-signature tests pass green.

### `GAP-documents-13.15-04` — Binary PDF / DOCX document renderer
- **Status:** `[~]` deferred — out of scope for 13.15 MVP (honestly disclosed in UI)
- **Owner:** Platform document rendering service / future sub-module pass
- **Waiting For / Blocked On:** No PDF/DOCX binary renderer (e.g. WeasyPrint / python-docx) is installed in the NavERP runtime. `FormDocumentRule.output_format` intentionally limits generation to `html`, `markdown`, `plain_text`, and `json_snapshot`.
- **Done When:**
  - Approved renderer library is installed and hardened against SSRF/local-file inclusion, `pdf` / `docx` choices are added to `FormDocumentRule.OUTPUT_FORMAT_CHOICES`, and generated binaries pass integrity/hash verification tests.

### `GAP-documents-13.15-05` — Native Service Worker / IndexedDB offline sync
- **Status:** `[~]` deferred — metadata flag only (`allow_offline_cache`)
- **Owner:** Frontend / Mobile PWA track
- **Waiting For / Blocked On:** Requires Service Worker registration, IndexedDB queue storage, conflict-resolution UI, and HTTPS origin requirements not installed in this server-rendered build. Kiosk UI displays an explicit notice that offline background sync is not active.
- **Done When:**
  - Service Worker caches published kiosk form schemas, queues offline submissions with unique `offline_client_id`, syncs cleanly upon reconnect with server idempotency, and is verified in browser automation tests.

### `GAP-documents-13.15-06` — Live outbound email/SMS dispatch (Core 0.12)
- **Status:** `[~]` deferred — configuration metadata only (`notification_template`, `notification_rule`)
- **Owner:** Module 0.12 Notification Delivery / SMTP & SMS provider integration
- **Waiting For / Blocked On:** NavERP core 0.12 stores notification templates/rules without active outbound SMTP/SMS transport workers. `FormWorkflowStep` and `ElectronicForm` link FKs for configuration only (explicitly disclosed in UI).
- **Done When:**
  - Module 0.12 activates outbound email/SMS dispatch workers and `FormWorkflowStep` triggers real `notify_submitter_on_enter` / `notify_submitter_on_complete` and approver alerts with delivery audit logs.

### `GAP-documents-13.15-07` — Scheduled SLA escalation daemon
- **Status:** `[~]` deferred — read-time overdue badges only
- **Owner:** Background task runner / Celery or cron scheduler infrastructure
- **Waiting For / Blocked On:** No background job scheduler/daemon is active in this repo; `is_submission_step_overdue()` evaluates `sla_hours` strictly on page load.
- **Done When:**
  - A scheduled worker periodically inspects active `pending_approval`/`changes_requested` submissions past `sla_hours`, escalates to `escalation_user`/`escalation_role`, logs `DocumentAuditTrail` entries, and is idempotent across retries.

### `GAP-documents-13.15-08` — AI PDF-to-form extraction
- **Status:** `[~]` deferred — future AI enhancement (outside 13.15 research MVP scope)
- **Owner:** Future AI/OCR integration track
- **Waiting For / Blocked On:** Requires OCR/LLM provider integration, tenant quota governance, and human-in-the-loop schema review workflow.
- **Done When:**
  - Users can upload a PDF/image form, review extracted draft `schema_json` fields inside the Designer, and publish only after explicit admin confirmation.

### `GAP-documents-13.15-09` — External eSignature & payment gateways
- **Status:** `[~]` deferred — typed signature reference only (`signature_pad`)
- **Owner:** External integrations track (DocuSign / Adobe Sign / Stripe / PSP)
- **Waiting For / Blocked On:** Requires external vendor credentials, webhook verification, and compliance sign-off. Currently `signature_pad` records typed legal name strings and `signature_data_ref` metadata only.
- **Done When:**
  - Signed webhook-verified eSignature envelopes and/or tokenized payment intents link to `ElectronicFormSubmission` without storing raw sensitive payment data.

### `GAP-documents-13.15-10` — External CAPTCHA / WAF bot protection
- **Status:** `[~]` deferred — mitigated via token gate, passcode lockout, and per-hour rate limiting
- **Owner:** Infrastructure / Edge security track
- **Waiting For / Blocked On:** Anonymous forms currently enforce unguessable `public_token`, `allow_anonymous_public=False` default, 5-failure / 15-min passcode lockout (`C10`), and per-hour submission rate limits (`C2`). External CAPTCHA/WAF requires client vendor choice and site keys.
- **Done When:**
  - Client selects a CAPTCHA/WAF provider, keys are configured per tenant/environment via secret settings, and anonymous public form POSTs validate challenge tokens before submission creation.

### `GAP-documents-13.15-11` — BI data warehouse streaming
- **Status:** `[~]` deferred — SQL analytics + filtered CSV/JSON export active
- **Owner:** Data platform / BI integration track
- **Waiting For / Blocked On:** In-app analytics uses live SQL aggregations and filtered admin-only CSV/JSON exports (`<= 2000` rows per request). External BI/warehouse streaming requires CDC/ETL pipeline infrastructure.
- **Done When:**
  - Incremental tenant-scoped submission snapshots stream to the target BI warehouse with PII masking rules and verified reconciliation against `compute_form_analytics`.

### `GAP-documents-13.15-12` — Non-admin `org_unit` workflow step assignment fails closed (`accounts.User` lacks `org_unit` FK)
- **Status:** `[ ]` open
- **Owner:** `apps/accounts` / `apps/documents` (`13.15` workflow step authorization)
- **Waiting For / Blocked On:** `accounts.User` (`apps/accounts/models.py`) has no `org_unit` attribute; `_user_can_act_on_step` in `apps/documents/views/ElectronicForms/ElectronicFormSubmissions.py` checks `getattr(user, "org_unit_id", None)`, so `assignment_mode="org_unit"` safely fails closed for non-admin users (tenant admins retain override access). Observed during Phase 6 Step 6.2d security testing (`test_electronic_forms_security.py`).
- **Done When:**
  - User-to-`core.OrgUnit` membership is resolved via `core.Employment` (or a canonical `OrgUnit` link), `_user_can_act_on_step` authorizes matching active department members on `assignment_mode="org_unit"`, and `test_electronic_forms_security.py` asserts both matching member allow and non-member deny.
