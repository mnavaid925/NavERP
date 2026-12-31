# Gaps — documents 13.14 Document Archival & Long-Term Preservation

Deferred, out-of-scope, and cross-module follow-up items recorded during Phase 5 (`code-fixer`) review burn-down of `.claude/tasks/review-documents-13.14.md`.

---

## Deferred / Cross-Module Gaps

### GAP-documents-13.14-01 — Document-level ACL filtering in `archival_search` / `SearchHub`
- **Owner:** `apps/documents` (cross-module security pass)
- **Waiting For / Blocked On:** Unified document-level ACL queryset helper shared across `SearchHub` and `ArchivalCockpit.archival_search` (review finding `I16` / `M13` / `SEC-M7`).
- **Status:** - [ ]
- **Done When:** `archival_search` and `SearchHub` filter out `confidential`/`restricted` documents (and `extracted_text` hits) that the requesting user lacks ACL permission to view, verified by cross-user security tests.

### GAP-documents-13.14-02 — Separate staff flash `messages` from `base_auth.html`
- **Owner:** `templates/base_auth.html` (foundation template pass)
- **Waiting For / Blocked On:** Shared foundation template decision (review finding `M12` / `M13`); avoided modifying `base_auth.html` during 13.14 fixes to prevent unintended regressions across auth/public pages.
- **Status:** - [ ]
- **Done When:** Public token-gated views using `base_auth.html` do not render authenticated staff flash messages or inline `<style>` overrides.

### GAP-documents-13.14-03 — Server-side brute-force lockout in `ChainOfCustodyExports.py`
- **Owner:** `apps/documents` (`ChainOfCustodyExports` sub-module)
- **Waiting For / Blocked On:** Out-of-scope sibling file noted in `C6` / `M13` (`ChainOfCustodyExports.py` was left untouched during 13.14 Phase 5).
- **Status:** - [ ]
- **Done When:** Public export link endpoint enforces cache-backed 5-attempt / 15-minute lockout returning HTTP 429 and logs failed passcode attempts with `actor=None`.

### GAP-documents-13.14-04 — Proxy `X-Forwarded-For` handling and log redaction for grant tokens
- **Owner:** Platform / Security (`config/settings.py` & reverse proxy config)
- **Waiting For / Blocked On:** Deployment reverse-proxy trust configuration (number of trusted hops) and structured log-redaction filter for `/archival/retrievals/grant/<token>/` URLs (`M13`).
- **Status:** - [ ]
- **Done When:** Client IP resolution safely respects configured trusted proxies for rate-limiting, and access/application logs redact raw grant tokens.

### GAP-documents-13.14-05 — Child table for unbounded `premis_events_json`
- **Owner:** `apps/documents` (preservation schema evolution)
- **Waiting For / Blocked On:** Deferred schema refactor (`M13` / `PR-I10`) for high-volume packages accruing hundreds/thousands of fixity/PREMIS events.
- **Status:** - [ ]
- **Done When:** PREMIS preservation events are normalized into an append-only tenant-scoped child model (with migration + backfill) and `archival_package_detail` paginates them.

### GAP-documents-13.14-06 — Upstream `Document` / `RecordDeclaration` indexes and `FULLTEXT` search index
- **Owner:** `apps/documents` (upstream models & MariaDB search tuning)
- **Waiting For / Blocked On:** Out-of-scope upstream models (`I24` / `M13`) and MariaDB `FULLTEXT` index rollout on `DocumentVersion.extracted_text` (`PR-I4` / `M13`).
- **Status:** - [ ]
- **Done When:** Appropriate composite indexes exist on `Document` / `RecordDeclaration` and `DocumentVersion.extracted_text` uses a `FULLTEXT` index (or dedicated search backend) for sub-second archive text search at scale.

### GAP-documents-13.14-07 — `grant_view` binary download streaming when `allow_download=True`
- **Owner:** `apps/documents` (`ArchivalPreservation`)
- **Waiting For / Blocked On:** Client product decision & storage backend contract for serving archived binaries to external recipients (`I7` / `M13`). Currently disclosed clearly in UI as metadata-only.
- **Status:** - [ ]
- **Done When:** Either binary streaming is implemented behind strict grant validation (`allow_download=True`, `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, atomic counter, audit row) or formally confirmed out-of-scope.

### GAP-documents-13.14-08 — Minor template/seeder polish deferred from 13.14 review
- **Owner:** `apps/documents` (housekeeping / future pass)
- **Waiting For / Blocked On:** Non-blocking minor review items (`M11`: `seed_documents.py` pre-existing unordered `.first()` on lines 160-164 & 13.14 seeder micro-optimizations; `M12`: unfiltered `"View all"` cross-links, inline `<style>` in `grant_view.html` awaiting `base_auth.html` block, and top `.page-actions` house layout).
- **Status:** - [ ]
- **Done When:** Seeder cleanup and minor cross-link filter query params are applied in a dedicated housekeeping pass.

### GAP-documents-13.14-09 — Override `has_delete_permission` on `ArchivalPackageAdmin`
- **Owner:** `apps/documents` (`admin.py`)
- **Waiting For / Blocked On:** Minor defense-in-depth polish noted by Phase 6 security test-writer (`DEF-SEC-01`). Bulk `delete_selected` is already disabled and `ArchivalPackage.delete()` blocks deletion with `ValidationError`, preserving integrity, but single-object admin delete POST currently surfaces an uncaught `ValidationError` instead of a clean 403/message.
- **Status:** - [ ]
- **Done When:** `ArchivalPackageAdmin.has_delete_permission(request, obj=None)` returns `False` when `obj` is compliance-locked or under an active legal hold, verified by admin security tests.

### GAP-documents-13.14-10 — Owner/admin mutability check on `format_migration_job_complete` / `cancel`
- **Owner:** `apps/documents` (`ArchivalPreservation`)
- **Waiting For / Blocked On:** Minor RBAC consistency polish noted by Phase 6 security test-writer (`DEF-SEC-02`); `edit`/`delete` restrict to requester-or-admin, whereas `complete`/`cancel` currently allow any tenant member on `queued`/`running` jobs.
- **Status:** - [ ]
- **Done When:** Product decision confirms whether operators may complete/cancel peers' migration jobs or `_check_job_mutable` is extended to `complete`/`cancel` with matching tests.

### GAP-documents-13.14-11 — Reject `md5_legacy` when editing unlocked package to `compliance` mode
- **Owner:** `apps/documents` (`ArchivalPreservation`)
- **Waiting For / Blocked On:** Edge-case polish noted by Phase 6 form test-writer (`M6` gates the check on `not self.instance.pk`).
- **Status:** - [ ]
- **Done When:** Switching an unlocked `none`/`governance` package to `worm_mode="compliance"` with `checksum_algorithm="md5_legacy"` is rejected in both `ArchivalPackageForm.clean()` and `ArchivalPackage.clean()`.

### GAP-documents-13.14-12 — Pre-existing stale 13.9 fixtures in `apps/documents/tests/conftest.py`
- **Owner:** `apps/documents` (`RecordsManagement` test suite)
- **Waiting For / Blocked On:** Out-of-scope pre-existing fixture drift spotted by Phase 6 test-writers (`retention_schedule`, `record_declaration`, `document_legal_hold` pass superseded field names/choice values).
- **Status:** - [ ]
- **Done When:** Those three shared fixtures match the current `RetentionSchedule`, `RecordDeclaration`, and `DocumentLegalHold` schemas and the full `apps/documents/tests/` suite stays green.
