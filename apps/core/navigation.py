"""NavERP sidebar navigation — driven directly by NavERP.md.

The sidebar mirrors the catalog's three levels: **Module → Sub-module → Feature**.
Rather than duplicate that tree here, we **parse `NavERP.md`** (the single source of
truth) into modules → sub-modules → features, then overlay ``LIVE_LINKS`` to turn the
features that are actually built into clickable routes. Everything else renders as an
"On the roadmap" placeholder.

When a new module ships, add a ``"N.M"`` entry to ``LIVE_LINKS`` mapping its NavERP.md
feature names to ``namespace:name`` routes (and/or extra built pages) — no template or
parser changes needed.

``resolve_nav(request)`` produces render-ready data (hrefs safely reversed, active item
flagged, parent module/sub-module marked open). Exposed to every template via
``apps.core.context_processors.navigation``.
"""
import os
import re
from functools import lru_cache
from urllib.parse import parse_qsl

from django.conf import settings
from django.urls import NoReverseMatch, reverse

# Lucide icon per module number.
MODULE_ICONS = {
    0: "shield-check", 1: "contact", 2: "landmark", 3: "users-round", 4: "truck",
    5: "package", 6: "shopping-cart", 7: "folder-kanban", 8: "trending-up", 9: "store",
    10: "bar-chart-3", 11: "boxes", 12: "badge-check", 13: "files",
    14: "factory", 15: "pencil-ruler", 16: "wrench", 17: "route", 18: "server-cog",
    19: "shopping-basket", 20: "building-2", 21: "banknote", 22: "leaf", 23: "brain-circuit",
}

# Built pages, keyed by sub-module number ("N.M") → {feature label: route name}.
# A label that matches a NavERP.md feature lights that bullet up; a label that doesn't
# is appended to the sub-module as an extra live leaf (used for core master-data pages
# that aren't called out as Module-0 bullets).
LIVE_LINKS = {
    # 0.1 Tenant & Subscription Management
    "0.1": {
        "Tenant Onboarding": "tenants:onboarding",          # bullet
        "Subscription & Billing": "tenants:subscription_list",   # bullet
        "Subscription Invoices": "tenants:subscriptioninvoice_list",  # extra (part of billing)
        # Extra live leaf: the metered half of bullet 2. The subscription is a flat plan + seat
        # count and cannot express metered consumption, so usage metering is its own register.
        "Usage Metering": "tenants:usagerecord_list",       # extra (part of billing)
        "Custom Branding": "tenants:brandingsetting_list",  # bullet
        "Tenant Health Monitoring": "tenants:healthmetric_list",  # bullet
        # Bullet 3. The isolation model is architectural and the encryption-key register is 0.7's,
        # so this points at a COMPUTED overview that reports the actual posture (isolation strategy,
        # key status, which tables carry a tenant FK) instead of aliasing a sibling's leaf.
        "Tenant Isolation & Security": "tenants:isolation_overview",  # bullet
    },
    # 0.2 Identity & Access Management (IAM)
    "0.2": {
        "Centralized User Directory": "accounts:user_list",       # bullet
        "Provisioning & De-Provisioning": "accounts:invite_list",  # bullet (user provisioning)
        # Extra live leaf: the bulk half of bullet 2 — import/export of the directory.
        "Bulk Import & Export": "accounts:user_import_list",   # extra (part of provisioning)
        "Access Request & Approval": "accounts:access_request_list",  # bullet
        # Extra live leaf: the self-service half of bullet 3, scoped to the signed-in member.
        "My Access Requests": "accounts:access_request_mine",  # extra (self-service)
        "Access Certification & Reviews": "accounts:access_review_list",  # bullet
        # Extra live leaf: bullet 4's third capability, a COMPUTED board (no table).
        "Orphan Account Detection": "accounts:orphan_accounts",  # extra (part of certification)
        "Privileged Access Management (PAM)": "accounts:elevation_list",  # bullet
    },
    # 0.3 RBAC & Permissions
    "0.3": {
        "Roles & Role Hierarchies": "accounts:role_list",   # bullet
    },
    # 0.13 Integration & API Management. Per-module integration machinery already exists across five
    # apps (scm's IntegrationApiGateway, crm/projects webhooks, accounting.IntegrationConfig,
    # inventory.IntegrationChannel), so 0.13 owns what NONE of them had: API-credential issuance and
    # rate-limit policy, the connector catalogue, the platform mapping/sync registry, and the health
    # board. NOTE bullet 2: the webhook SUBSCRIPTIONS live in scm/crm/projects, so its leaf points at
    # the platform schedule registry (which records webhook-transport syncs) rather than aliasing
    # bullet 5's board.
    "0.13": {
        "API Gateway & Keys": "core:credential_list",               # bullet
        "Webhooks & Event Bus": "core:sync_list",                   # bullet
        "Connector Marketplace": "core:connector_list",             # bullet
        "Inbound/Outbound Data Exchange": "core:mapping_list",      # bullet
        "Integration Monitoring": "core:integration_board",         # bullet
        # Extra live leaves: the hub, the rate-limit register, and the connector health board.
        "Integration Overview": "core:integration_overview",        # extra
        "Rate Limit Policies": "core:rate_limit_list",              # extra
    },
    # 0.12 Notification & Communication Management. Every module has already partly built this
    # (crm.EmailTemplate, hrm.OfferLetterTemplate, crm/scm/projects webhook deliveries,
    # inventory.NotificationDelivery), so 0.12 owns the PLATFORM layer nobody owns: the channel
    # registry, the shared localisable templates, the routing rules and member preferences, the
    # provider config, and the delivery monitoring. `My Preferences` is deliberately NOT admin-gated
    # -- a preference a member cannot set is an admin setting with a different label.
    "0.12": {
        "Multi-Channel Delivery": "core:channel_list",              # bullet
        "Template & Branding Management": "core:template_list",     # bullet
        "Notification Rules & Subscriptions": "core:rule_list",     # bullet
        "Provider & Gateway Configuration": "core:provider_list",   # bullet
        "Delivery Tracking & Logs": "core:delivery_board",          # bullet
        # Extra live leaves: the hub, the member's own preferences, and the admin preference register.
        "Notification Overview": "core:notification_overview",      # extra
        "My Notification Preferences": "core:my_preferences",       # extra (self-service)
        "Notification Preferences": "core:preference_list",         # extra
    },
    # 0.11 Workflow & Approval Administration. The repo already contains ~71 approval/workflow/
    # escalation models across six apps, so 0.11 owns the REGISTRY and the MONITORING, not an engine.
    # `Process Monitoring` is the bullet that is genuinely new: it reads the real approval tables of
    # other apps (see apps/core/workflow.py) rather than a platform table of its own.
    "0.11": {
        "Visual Workflow Designer": "core:workflow_definition_list",  # bullet
        "Approval Hierarchies & Limits": "core:approval_limit_list",  # bullet
        "Escalation & SLA Rules": "core:sla_rule_list",               # bullet
        "Business Rules Engine": "core:business_rule_list",           # bullet
        "Process Monitoring": "core:process_monitor",                 # bullet
        # Extra live leaves: the hub and the evaluation log.
        "Workflow Overview": "core:workflow_overview",                # extra
        "Rule Evaluation Log": "core:rule_log_list",                  # extra
    },
    # 0.10 System Configuration & Settings. Five bullets, all five mapped. Two of them point at a
    # COMPUTED board rather than a register on purpose: the numbering board reconciles configured
    # prefixes against the ones models actually mint, and the calendar board owns the WORKING week
    # while pointing at accounting.FiscalPeriod for periods (L36 — periods are not re-declared here).
    "0.10": {
        "Global & Tenant Settings": "core:settings_overview",      # bullet
        "Feature Flags & Toggles": "core:feature_flag_list",       # bullet
        "Numbering & Sequence Management": "core:numbering_board",  # bullet
        "Business Calendar & Fiscal Periods": "core:calendar_board",  # bullet
        "Custom Fields & Form Builder": "core:custom_field_list",  # bullet
        # Extra live leaves: the config hub and the registers behind the boards.
        "Configuration Overview": "core:config_overview",          # extra
        "Setting Definitions": "core:setting_definition_list",     # extra
        "Numbering Schemes": "core:numbering_scheme_list",         # extra
        "Holidays": "core:holiday_list",                           # extra
    },
    # 0.8 Privacy & Data Protection. Five bullets, all five mapped. NOTE what each leaf points at:
    # the DSAR and consent registers are the workflow, the retention board is COMPUTED and destroys
    # nothing, and the PII map is a data map a human confirms rather than a scanner's findings.
    "0.8": {
        "Consent & Preference Management": "core:consent_matrix",   # bullet
        "Data Subject Rights (DSAR)": "core:dsar_list",             # bullet
        "Retention & Disposal Policies": "core:retention_board",    # bullet
        "PII Discovery & Classification": "core:pii_map",           # bullet
        "Regulatory Coverage": "core:regulatory_list",              # bullet
        # Extra live leaves: the config and evidence registers behind the boards above.
        "Privacy Overview": "core:privacy_overview",                # extra
        "Consent Purposes": "core:consent_purpose_list",            # extra
        "Consent Events": "core:consent_record_list",               # extra
        "Retention Policies": "core:retention_policy_list",         # extra
        "Disposal Records": "core:disposal_list",                   # extra
    },
    # 0.6 Application Module Administration & Access Scope. The thirteen bullets are thirteen
    # per-module access scopes, so each deep-links to the registry filtered to THAT module
    # (`?module=<slug>`) rather than all thirteen pointing at one unfiltered page. `data_scope="all"`
    # is the default and narrows nothing, so a row here records a decision; the matrix is what says
    # whether it ENFORCES.
    "0.6": {
        "Customer Relationship Management (CRM)": "core:module_scope_list?module=customerrelationshipmanagementcrm",
        "Accounting & Finance": "core:module_scope_list?module=accountingfinance",
        "Human Resource Management (HRM)": "core:module_scope_list?module=humanresourcemanagementhrm",
        "Supply Chain Management (SCM)": "core:module_scope_list?module=supplychainmanagementscm",
        "Inventory Management System (IMS)": "core:module_scope_list?module=inventorymanagementsystemims",
        "Production Management System": "core:module_scope_list?module=productionmanagementsystem",
        "Project Management System": "core:module_scope_list?module=projectmanagementsystem",
        "Sales Management System": "core:module_scope_list?module=salesmanagementsystem",
        "eCommerce Management System": "core:module_scope_list?module=ecommercemanagementsystem",
        "Business Intelligence (BI)": "core:module_scope_list?module=businessintelligencebi",
        "Asset Management System": "core:module_scope_list?module=assetmanagementsystem",
        "Quality Management System (QMS)": "core:module_scope_list?module=qualitymanagementsystemqms",
        "Document Management System (DMS)": "core:module_scope_list?module=documentmanagementsystemdms",
        # Extra live leaves: the computed matrix and the field-mask register.
        "Access Matrix": "core:access_matrix",
        "Sensitive Field Masks": "core:field_mask_list",
    },
    # 0.4 Authentication & Single Sign-On (SSO). NOTE: "SSO & Federation" is deliberately NOT mapped.
    # SAML 2.0 / OAuth-OIDC need an IdP library and a configured identity provider; nothing is built
    # for it, so the bullet renders as the roadmap pill it actually is. Mapping it to the MFA page
    # would have marked a federation capability "live" by pointing at an unrelated feature.
    "0.4": {
        "Multi-Factor Authentication (MFA)": "accounts:mfa_manage",       # bullet (TOTP only)
        "Password & Credential Policies": "accounts:password_policy_edit",  # bullet
        "Session Management": "accounts:session_list",                    # bullet
        "Adaptive & Risk-Based Auth": "accounts:login_attempt_list",      # bullet
        # Extra live leaf: the computed hub that reports the whole posture and what is NOT built.
        "Security Overview": "accounts:security_overview",                # extra
    },
    # 0.5 User & Organization Management
    "0.5": {
        "Organization & Hierarchy Modeling": "core:orgunit_list",  # bullet
        "User Profiles & Preferences": "accounts:profile",  # bullet
        "Employments": "core:employment_list",  # extra (no exact bullet; HRM owns lifecycle)
    },
    # 0.7 Data Security & Encryption  (encryption keys live here, not under 0.1)
    "0.7": {
        "Key & Secret Management": "tenants:encryptionkey_list",   # bullet (key create/rotate/revoke)
    },
    # 0.9 Audit Trail & Activity Logging
    "0.9": {
        "Immutable Audit Logs": "core:auditlog_list",   # bullet
        "Activities": "core:activity_list",  # extra (task/call/note log; sub-module = Activity Logging)
    },
    # 0.14 Master Data & Reference Configuration  (the shared Party master + records)
    "0.14": {
        "Master Data Governance": "core:party_list",    # bullet (customer/vendor masters = Party)
        "Party Roles": "core:partyrole_list",           # extra
        "Addresses": "core:address_list",               # extra
        "Contact Methods": "core:contactmethod_list",   # extra
        "Party Relationships": "core:partyrelationship_list",  # extra
        "Documents": "core:document_list",              # extra
    },
    # 0.15 Localization & Regional Settings. Bullets 2 and 4 point at the pages that already answer
    # them: the currency master and the dated rate register live in `accounting` (2.2), and the tax
    # master in `accounting` (2.11). 0.15 adds the registries, the profile and the statutory layer.
    "0.15": {
        "Multi-Language & Translation": "core:language_list",           # bullet 1
        "Multi-Currency & Exchange Rates": "core:localization_board",   # bullet 2 (reads accounting)
        "Regional Formats": "core:locale_profile_edit",                 # bullet 3
        "Tax & Statutory Configuration": "core:statutory_rule_list",    # bullet 4 (points at accounting)
        "Time Zone Management": "core:timezone_list",                   # bullet 5
        "Localization Overview": "core:localization_overview",          # extra
        "My Regional Settings": "core:user_locale_edit",                # extra
    },
    # 0.16 Backup, Recovery & Data Lifecycle. Bullet 4 (Data Archival & Purging) is largely 0.8's —
    # `LIVE_LINKS["0.8"]` already claims it with `retention_board` plus the policy and disposal registers.
    # 0.16 supplies only the two things a retention *schedule* structurally cannot express: legal holds
    # (an event whose release SUSPENDS the schedule) and the archive catalogue that records WHERE archived
    # data went. Pointing "Data Archival" at the archive list rather than at 0.8's board is deliberate:
    # the board answers "what should be archived", this answers "where is it", which is what makes a
    # restore possible at all.
    "0.16": {
        "Automated Backups": "core:backup_job_list",                  # bullet 1 (a register of evidence)
        "Point-in-Time Recovery": "core:restore_record_list",         # bullet 2
        "Disaster Recovery & Failover": "core:recovery_drill_list",   # bullet 3
        "Data Archival & Purging": "core:data_archive_list",          # bullet 4 (0.8 owns the schedule)
        "Sandbox & Environment Management": "core:environment_instance_list",  # bullet 5
        "Legal Holds": "core:legal_hold_list",                        # extra (suspends the 0.8 schedule)
        "Recovery Posture": "core:recovery_posture_edit",             # extra (RPO/RTO targets, singleton)
        "Backup & Recovery Overview": "core:backup_overview",         # extra
        "Recovery Board": "core:backup_board",                        # extra (the zero rule)
    },
    # 0.17 Monitoring, Logging & Observability. The five bullet keys below are copied
    # BYTE-IDENTICALLY from `NavERP.md`; `parse_catalog()` matches them by exact string, so a
    # one-character drift renders a fully built page as a "soon" roadmap pill with no error anywhere.
    # Bullets 2, 3 and 4 are PARTIAL or shared with another sub-module, and the comments say which:
    #   b2 "centralized logs" is DEFERRED (no log pipeline exists anywhere in this repo) - what is
    #      built is the alert threshold vocabulary and the register of hand-reported firings;
    #   b3 distributed tracing is DEFERRED (no tracing SDK, no OTel) - latency/throughput/slow-query
    #      exist as THRESHOLD VOCABULARY on AlertRule plus a computed board, not as an APM product;
    #   b4 quota management is the billing sub-module's; 0.17 keeps only the scaling trigger.
    "0.17": {
        "System Health Dashboards": "core:health_board",                 # bullet 1 (the roll-up board)
        "Application & Error Logging": "core:alert_event_list",           # bullet 2 (recorded firings)
        "Performance Metrics & APM": "core:alert_rule_list",              # bullet 3 (latency/throughput rules)
        "Capacity & Resource Planning": "core:capacity_board",             # bullet 4 (billing owns the quota)
        "Status Page & Incident Comms": "core:incident_list",              # bullet 5
        # Extra built pages that are NOT NavERP.md bullets. `resolve_nav` appends these AFTER the
        # bullets, so they read as operational leaves rather than as more promised features.
        #
        # Every label must resolve to a DISTINCT page, or the sidebar shows several labels over one
        # page and the active-link highlight lights all of them at once. The original extras
        # "Alert Thresholds" and "Alert Events" were pure duplicates of bullets 2 and 3, so they are
        # gone rather than repointed — a bullet already advertises the page it links to.
        "Service Components": "core:service_component_list",               # extra (the entity half)
        "Firing Board": "core:firing_board",                               # extra (the zero rule)
        "Monitoring Overview": "core:monitoring_overview",                 # extra (landing page)
    },
    # 0.18 Threat Protection & Security Operations. The five bullet keys below are copied
    # BYTE-IDENTICALLY from `NavERP.md`; `parse_catalog()` matches them by exact string, so a
    # one-character drift renders a fully built page as a "soon" roadmap pill with no error anywhere.
    #
    # Every label points at a DISTINCT page. Two labels over one page make the sidebar highlight
    # both at once and make "which page is this?" unanswerable, so the split below is 9 labels
    # over 9 targets — asserted programmatically before this block is considered wired.
    #
    # **Bullet 5 is served by 0.17's tables, not a second engine.** `AlertRule.CATEGORY_CHOICES`
    # already carries ("security", "Security") and a committed test names that value the 0.18 seam,
    # so a security alert is an `AlertRule`/`AlertEvent` pair: this sub-module adds no alert table.
    "0.18": {
        # Bullet 1 names anomaly detection AND brute-force protection AND the IP lists. The board
        # that answers it is the brute-force one; the IP allow/deny half is bullet 4's page, which
        # is where the rules themselves live. Pointing bullet 1 at the threat board instead would
        # have made two labels share one target — the defect the comment above warns about.
        "Intrusion Detection & Prevention": "core:brute_force_board",         # bullet 1 (anomaly + brute force)
        "Vulnerability & Patch Management": "core:vulnerabilityfinding_list",  # bullet 2 (the register)
        "Security Incident Response": "core:securityincident_list",           # bullet 3 (the register)
        "Bot & Abuse Protection": "core:ipaccessrule_list",                   # bullet 4 (CAPTCHA/rate/WAF posture + the rules)
        "Security Alerting & SIEM": "core:securitythreat_list",                # bullet 5 (the register)
        # Extra built pages that are NOT NavERP.md bullets. `resolve_nav` appends these AFTER the
        # bullets, so they read as operational leaves rather than as more promised features.
        "Security Overview": "core:security_overview",                         # extra (landing page)
        "Threat Board": "core:threat_board",                                  # extra (state/severity/type roll-up)
        "Vulnerability Board": "core:vulnerability_board",                    # extra (CVSS-band + SLA roll-up)
        "Breach Clock (72h)": "core:breach_clock_board",                      # extra (Art. 33 clock)
    },
    # 0.19 License & Subscription Administration. The five bullet keys below are copied
    # BYTE-IDENTICALLY from `NavERP.md`; `parse_catalog()` matches them by exact string, so a
    # one-character drift renders a fully built page as a "soon" roadmap pill with no error anywhere.
    # 5 bullets over 5 DISTINCT targets — asserted programmatically before this block is considered
    # wired, because two labels over one page highlight it twice and make "which page is this?"
    # unanswerable.
    #
    # **Bullet 4 is served by 0.1's tables, not by a second billing engine.** `SubscriptionInvoice`
    # plus the signature-verified `stripe_webhook` ARE the subscription-billing and
    # payment-gateway sync, and 0.19 adds no invoice table and no money arithmetic. Bullet 3 is the
    # mirror image in the other direction: 0.19 owns the commercial CEILING, so it points at the
    # quota board 0.19 built rather than at 0.1's consumption rows. This is the L36 reconciliation:
    # 0.1's row stays true, 0.19's row says what it extends and what it points at.
    #
    # **TEN declines, not nine** (the number was a miscount that had already propagated). None of
    # these is enforced, sent, scheduled or integrated by anything in this repo:
    #   1. entitlement ENFORCEMENT - nothing consults PlanEntitlement at request time
    #   2. quota enforcement/throttling - `action_on_breach` is a recorded policy with no interceptor
    #   3. seat auto-deprovisioning - reclaiming a seat disables nobody's login (no identity sync)
    #   4. metered event ingestion - no event pipeline writes UsageRecord
    #   5. proration - no money arithmetic (L29)
    #   6. prepaid credit grants - would be a second money store (L29)
    #   7. rate cards / tiered / multi-currency pricing - a monetization engine, out of scope
    #   8. plan versioning & grandfathering
    #   9. automatic renewal EXECUTION - `auto_renew` records an intent; there is no scheduler (0.20)
    #  10. expiry email DELIVERY - there is no mail dispatcher in `tenants` (0.20/0.21)
    #
    # 7 labels over 7 DISTINCT targets.
    "0.19": {
        "License Allocation & Seats": "tenants:licenseassignment_list",        # bullet 1 (the seat register)
        "Plan & Entitlement Management": "tenants:entitlementfeature_list",     # bullet 2 (the feature catalog)
        "Usage Metering & Quotas": "tenants:quota_board",                      # bullet 3 (0.19's CEILING board; the consumption rows are 0.1's)
        "Billing & Invoicing Integration": "tenants:subscriptioninvoice_list", # bullet 4 (0.1's invoice register + webhook — 0.19 adds no billing engine)
        "Renewal & Expiry Management": "tenants:renewal_board",                 # bullet 5 (the renewal/grace board 0.19 built)
        # Extra built pages that are NOT NavERP.md bullets, so they read as operational leaves
        # rather than as more promised features.
        "Quota Register": "tenants:usagequota_list",                           # extra (the ceilings themselves)
        "Plan Grants & Overrides": "tenants:planentitlement_list",             # extra (plan vs subscription precedence)
    },
    # 0.20 Admin Console & System Operations. The five bullet keys below are copied
    # BYTE-IDENTICALLY from `NavERP.md` lines 267-271; `parse_catalog()` matches them by exact string, so
    # a one-character drift renders a fully built page as a "soon" roadmap pill with no error anywhere.
    # 9 labels over 9 DISTINCT targets — asserted before this block is considered wired, because two
    # labels over one page highlight it twice and make "which page is this?" unanswerable.
    #
    # **Bullet 1 REPLACES NOTHING.** `admin_board` counts tables 0.16/0.17/0.18 already own and LINKS to
    # their boards; it re-derives no health, security, backup or config logic, so it cannot drift from the
    # pages that own those answers. This is the L36 shape 0.19 used, pointed the other way: 0.20 extends
    # and aggregates rather than declaring a parallel health or security store.
    #
    # **Bullet 5 DECLARES NO TICKET TABLE AND NO KNOWLEDGE BASE.** `crm.Case` + `crm.KnowledgeArticle`
    # (+ `crm.KbCategory`) and `hrm.HelpdeskTicket` + `hrm.KnowledgeArticle` (+ `hrm.HelpdeskCategory`)
    # ALL already exist. `support_board` reads both queues and both knowledge bases and links to their
    # own pages; a third ticket table or a third knowledge base would be the duplicate-schema bug L29
    # forbids. (Note for the next pass: there is no `KnowledgeBase` CLASS anywhere — the crm file of that
    # name defines `KnowledgeArticle`.)
    #
    # **Bullet 4 BUILDS NO EXECUTOR.** `bulk_board` counts what a tool would touch and writes nothing.
    #
    # **Bullet 3's target is the WINDOW register, not the change register** — the change register is an
    # *extra* leaf, not the reverse. A PagerDuty window and a Freshservice change are different artefacts
    # and both need a home; the window is the one the NavERP.md bullet names first.
    #
    # **NINE declines, none of them enforced, sent, scheduled, executed or integrated by anything here:**
    #   1. scheduler EXECUTION - a JobDefinition is a declaration; `handler_path` is never imported
    #   2. queue and worker pool - `pool_name`/`pool_slots` are recorded; no pool reserves a slot
    #   3. run/queue monitoring - `JobRun` is a register of what was asked for, not worker telemetry
    #   4. maintenance-window ENFORCEMENT - nothing reads a window's suppressed rules or write-lock flag
    #   5. change deployment - approving a change records a decision; there is no build pipeline
    #   6. phase rollout APPLICATION - a FeatureRollout declares a reach; no cohort is ever selected
    #   7. rollback EXECUTION - a recorded rollback reverts no system
    #   8. bulk execution - `bulk_preview` counts rows and changes nothing
    #   9. in-app help delivery - no chat widget, no search-as-you-type, no ticket intake of our own
    "0.20": {
        "Unified Admin Dashboard": "core:admin_board",                # bullet 1 (the roll-up command centre)
        "Job Scheduler & Background Tasks": "core:jobdefinition_list",  # bullet 2 (the job register)
        "Maintenance & Release Management": "core:maintenancewindow_list",  # bullet 3 (the window register)
        "Bulk Operations & Data Tools": "core:bulk_board",             # bullet 4 (preview only; no executor)
        "Self-Service Support & Help Center": "core:support_board",    # bullet 5 (links CRM 1.4 + HRM 3.x)
        # Extra built pages that are NOT NavERP.md bullets, so they read as operational leaves rather than
        # as more promised features.
        "Job Run History": "core:jobrun_list",                         # extra (the run register)
        "Change Register": "core:changerequest_list",                  # extra (0.17's change record)
        "Feature Rollouts": "core:featurerollout_list",                # extra (phased rollout stages)
        "Operations Audit Trail": "core:ops_audit_trail",              # extra (read-only over 0.9 AuditLog)
    },
    # 0.21 Compliance, Governance & Risk. The five bullet keys are copied BYTE-IDENTICALLY from
    # `NavERP.md`; `parse_catalog()` matches by exact string, so a one-character drift renders a
    # fully built page as a "soon" roadmap pill with no error anywhere.
    # **Bullets 4 and 5 are NOT linked here, and that is deliberate rather than an omission.**
    # "Audit & Certification Support" and "Data Residency & Sovereignty" are deferred to a second
    # 0.21 pass (research-core-0.21.md section 5.2), so they are left absent from LIVE_LINKS and
    # keep rendering as roadmap pills — which is the honest state. Pointing them at the 0.8 privacy
    # registers instead would be exactly the false claim this sub-module refuses: 0.8 owns the
    # GDPR *obligations*, not evidence collection or auditor access.
    "0.21": {
        "Compliance Frameworks": "core:controlframework_list",   # bullet 1 (SOC 2 / ISO 27001 / PCI-DSS)
        "Policy Management": "core:corporatepolicy_list",       # bullet 2 (authoring + acknowledgements)
        "Risk Register & Assessment": "core:riskregister_list",  # bullet 3 (scored, with a treatment)
        # Extra built pages that are NOT NavERP.md bullets, so they read as operational leaves rather
        # than as more promised features.
        "Compliance Posture": "core:grc_overview",                        # extra (the computed board)
        "Controls": "core:compliancecontrol_list",                       # extra (the control catalogue)
        "Control-to-Framework Mapping": "core:controlframeworkmapping_list",  # extra (the many-to-many)
        "Policy Acknowledgements": "core:policyacknowledgement_list",     # extra (the attestation log)
    },
    # ========================= Module 1 — Customer Relationship Management (CRM)
    # 1.1 Core Data Management — Accounts/Contacts are core.Party lenses; Leads are CRM-owned.
    "1.1": {
        "Contacts": "crm:contact_list",                 # bullet (person Party lens)
        "Accounts (Companies)": "crm:account_list",     # bullet (organization Party lens)
        "Leads (Potential Customers)": "crm:lead_list", # bullet
    },
    # 1.2 Sales Force Automation (SFA) — all three bullets now live (recreated in detail).
    "1.2": {
        "Opportunity Management (Deals)": "crm:opportunity_list",  # bullet
        "Pipeline Board": "crm:opportunity_board",                 # extra (Kanban)
        "Product Catalog (Quoting)": "crm:product_list",           # bullet
        "Quotes": "crm:quote_list",                                # extra (quote builder)
        "Price Books": "crm:pricebook_list",                       # extra
        "Forecasting": "crm:forecast",                             # bullet (real forecast dashboard)
        "Sales Quotas": "crm:salesquota_list",                     # extra
        "Territories": "crm:territory_list",                       # extra
    },
    # 1.3 Marketing Automation — all three bullets now live (recreated in detail).
    "1.3": {
        "Campaign Management": "crm:campaign_list",          # bullet
        "Campaign Members": "crm:campaignmember_list",       # extra (target-list segmentation)
        "Email Marketing": "crm:emailcampaign_list",         # bullet
        "Email Templates": "crm:emailtemplate_list",         # extra (HTML template builder)
        "Landing Pages & Forms": "crm:landingpage_list",     # bullet
        "Form Submissions": "crm:formsubmission_list",       # extra (web-to-lead captures)
    },
    # 1.4 Customer Service & Support (Help Desk) — all three bullets now live (recreated in detail).
    "1.4": {
        "Case / Ticket Management": "crm:case_list",              # bullet
        "SLA Policies": "crm:slapolicy_list",                     # extra (SLA targets/breach)
        "Solutions & Knowledge Base": "crm:knowledgearticle_list",  # bullet
        "KB Categories": "crm:kbcategory_list",                   # extra (KB hierarchy)
        # Bullet → the STAFF-facing access-management page (any staff user can open it). The
        # customer-facing portal_case_list is login-gated to portal users and would bounce staff
        # to the dashboard, so it's the secondary link — mirrors the 1.12 Vendor/Partner Portal wiring.
        "Customer Self-Service Portal": "crm:customerportalaccess_list",  # bullet (portal access mgmt)
        "Customer Portal": "crm:portal_case_list",                # extra (customer-facing entry, gated)
    },
    # 1.5 Activity & Communication Management — all three bullets now live (recreated in detail).
    "1.5": {
        "Task Management": "crm:task_list",                       # bullet (to-dos + recurring tasks)
        "Calendar Integration": "crm:calendarevent_list",        # bullet (meetings + invite link + ICS)
        "Email & Call Integration": "crm:communicationlog_list", # bullet (call logging + email/BCC sync)
    },
    # 1.6 Analytics & Reporting — both bullets now live (recreated in detail):
    # saved per-user dashboards (live-computed widgets) + saved standard reports (+ snapshots).
    "1.6": {
        "Dashboards": "crm:dashboard_list",              # bullet (saved dashboards + live widgets)
        "Standard Reports": "crm:report_list",           # bullet (4 canned reports + snapshots)
        "Analytics Overview": "crm:overview",            # extra (module KPI landing page)
    },
    # 1.7 Finance & Billing Management — recreated in detail; all three bullets now live. The
    # real Invoice/Payment/RecurringInvoice ledger is OWNED by Accounting (Module 2, L29) — CRM
    # adds the deal-facing wrappers (DealInvoice/PaymentReceipt) over it (draft hand-off).
    "1.7": {
        "Invoicing": "crm:dealinvoice_list",                       # bullet (quote→invoice conversion)
        "Payment Tracking": "crm:paymentreceipt_list",            # bullet (receipts + ledger allocations)
        "Expense Tracking": "crm:expense_list",                   # bullet (deal cost → true margin)
        "Recurring Invoices": "accounting:recurringinvoice_list", # extra — subscription schedules live in the ledger
    },
    # 1.8 Project & Delivery Management (Post-Sale)
    # 1.8 recreated in detail — Resource Allocation now points at a REAL workload/capacity board
    # (was a stub → timesheet_list); a Kanban Project Board fulfils the "Gantt/Kanban views" bullet.
    "1.8": {
        "Projects": "crm:crmproject_list",                  # bullet
        "Time Tracking": "crm:timesheet_list",              # bullet
        "Resource Allocation": "crm:resource_workload",     # bullet — workload/capacity board (overbooked vs free)
        "Project Board": "crm:crmproject_board",            # extra (Kanban board)
        "Milestones": "crm:crmmilestone_list",              # extra
        "Allocations": "crm:resourceallocation_list",       # extra (capacity bookings)
    },
    # 1.9 Document & Contract Management
    # 1.9 recreated in detail — File Repository now points at a REAL versioned repository organized by
    # account/deal (was a stub → contractdocument_list); Document Generation renders template merge-vars.
    "1.9": {
        "E-Signatures": "crm:contractdocument_list",     # bullet (contract + signer tracking + sign flow)
        "Document Generation": "crm:doctemplate_list",   # bullet (merge-var templates → generate on the contract)
        "File Repository": "crm:document_repository",     # bullet (versioned contract repo by account)
    },
    # 1.10 Automation & Workflow Engine
    # 1.10 recreated in detail — Webhooks now a REAL endpoint registry + signed delivery log (was a
    # stub → workflowrule_list); rules now actually execute via a manual Run engine.
    "1.10": {
        "Trigger-Based Actions (If This, Then That)": "crm:workflowrule_list",  # bullet (now with a Run engine)
        "Approval Processes": "crm:approvalrequest_list",  # bullet
        "Webhooks": "crm:webhook_list",                  # bullet (endpoint registry + signed deliveries)
        "Workflow Logs": "crm:workflowlog_list",         # extra (rule-execution audit)
        "Webhook Deliveries": "crm:webhookdelivery_list",  # extra (delivery audit)
    },
    # 1.11 Customer Success & Retention
    "1.11": {
        "Onboarding Pipelines": "crm:onboardingplan_list",      # bullet
        "Onboarding Templates": "crm:onboardingtemplate_list",  # extra (reusable blueprints)
        "Health Scoring": "crm:healthscore_list",               # bullet
        "Surveys & Feedback (NPS)": "crm:survey_list",          # bullet
        "Survey Analytics": "crm:survey_results",               # extra (NPS aggregate)
    },
    # 1.12 Inventory & Vendor Management
    "1.12": {
        "Purchase Orders (POs)": "crm:crm_po_list",         # bullet
        "Stock Tracking": "crm:productstock_list",          # bullet (on-hand + low-stock alerts)
        "Vendor/Partner Portal": "crm:partnerportalaccess_list",  # bullet (portal access mgmt)
        "Partner Portal": "crm:portal_dashboard",           # extra (partner-facing entry)
    },
    # ========================= Module 2 — Accounting & Finance
    # 2.1 Dashboard & Analytics — the KPI/alert/quick-action overview + report links. The four
    # dashboard widgets are sections of one page, so each deep-links to its anchor (#fragment)
    # instead of all pointing at the same bare URL.
    "2.1": {
        "Executive Summary": "accounting:accounting_dashboard#executive-summary",  # bullet (KPI cards)
        "Cash Flow Widget": "accounting:accounting_dashboard#cash-flow",  # bullet (net-cash chart)
        "Alert Center": "accounting:accounting_dashboard#alert-center",   # bullet (overdue invoices/bills)
        "Quick Actions": "accounting:accounting_dashboard#quick-actions",  # bullet (header actions)
        "Custom Reports": "accounting:trial_balance",            # bullet (trial balance report)
        "Forecasting": "accounting:cash_forecast",               # bullet (cash-flow projection)
    },
    # 2.2 General Ledger (GL)
    "2.2": {
        "Chart of Accounts": "accounting:glaccount_list",        # bullet
        "Journal Entries": "accounting:journal_entry_list",      # bullet
        "Journal Approval": "accounting:journal_entry_list",     # bullet (post action = approval)
        "Period Close": "accounting:fiscal_period_list",         # bullet
        "Account Reconciliation": "accounting:trial_balance",    # bullet (balance verification)
        "Allocation Rules": "accounting:cost_allocation_list",   # bullet (automatic cost distribution)
        "Audit Trail": "core:auditlog_list",                     # bullet (immutable log)
        "Multi-currency Support": "accounting:exchange_rate_list",  # bullet
    },
    # 2.3 Accounts Payable (AP)
    "2.3": {
        "Vendor Management": "accounting:vendor_profile_list",   # bullet (Party vendor role + terms)
        "Bill Capture": "accounting:bill_list",                  # bullet
        "Bill Processing": "accounting:bill_list",               # bullet (approval routing)
        "Payment Processing": "accounting:payment_list",         # bullet
        "Payment Scheduling": "accounting:payment_schedule",     # bullet (discount-aware due-date schedule)
        "Aging Reports": "accounting:ap_aging",                  # bullet
        "Early Payment Discounts": "accounting:payment_term_list",  # bullet
    },
    # 2.4 Accounts Receivable (AR)
    "2.4": {
        "Customer Management": "accounting:customer_profile_list",  # bullet (Party customer role + credit)
        "Invoice Generation": "accounting:invoice_list",         # bullet
        "Recurring Invoicing": "accounting:recurringinvoice_list",  # bullet (subscription/cadence billing)
        "Payment Collection": "accounting:payment_list",         # bullet
        "Cash Application": "accounting:allocation_list",        # bullet (payment→invoice matching)
        "Collections Management": "accounting:ar_aging",         # bullet
        "Credit Management": "accounting:customer_profile_list",  # bullet (credit limits/holds)
        "Aging Analysis": "accounting:ar_aging",                 # bullet
    },
    # 2.5 Cash Management
    "2.5": {
        "Bank Account Management": "accounting:bank_account_list",  # bullet
        "Bank Feeds": "accounting:bank_transaction_list",        # bullet (CSV import / feed rows)
        "Reconciliation Engine": "accounting:reconciliation_list",  # bullet
        "Cash Positioning": "accounting:accounting_dashboard",   # bullet (live cash position)
        "Treasury Forecasting": "accounting:cash_forecast",      # bullet (short/long-term cash projection)
        "Inter-company Transfers": "accounting:intercompany_list",  # bullet (cross-entity fund movements)
    },
    # 2.6 Fixed Assets
    "2.6": {
        "Asset Register": "accounting:fixed_asset_list",         # bullet
        "Depreciation Engine": "accounting:fixed_asset_list",    # bullet (per-asset run action)
        "Disposals & Retirements": "accounting:asset_disposal_list",  # bullet
    },
    # 2.7 Inventory & Cost Management (the accounting slice — Item master arrives with Inventory)
    "2.7": {
        "Cost of Goods Sold": "accounting:cost_allocation_list",  # bullet (cost allocation/posting)
        "Cost Allocation": "accounting:cost_allocation_list",     # extra
    },
    # 2.8 Payroll Integration — Employee Master is owned by HRM (Module 3); the rest is the GL slice.
    "2.8": {
        "Employee Master": "hrm:employee_list",                  # bullet (HRIS = HRM employee directory)
        "Payroll Journal": "accounting:payroll_run_list",        # bullet
        "Payroll Reconciliation": "accounting:payroll_run_list",  # bullet
    },
    # 2.9 Project/Job Costing
    "2.9": {
        "Project Setup": "accounting:project_list",              # bullet
        "Time & Expense": "accounting:job_cost_entry_list",      # bullet (time/expense booked to a job)
        "Profitability Analysis": "accounting:project_list",     # bullet (budget vs actual on detail)
        "Job Cost Entries": "accounting:job_cost_entry_list",    # extra
    },
    # 2.10 Multi-Entity & Consolidation
    "2.10": {
        "Entity Management": "core:orgunit_list",                # bullet (entities = OrgUnits)
        "Inter-company Transactions": "accounting:intercompany_list",  # bullet
        "Currency Translation": "accounting:exchange_rate_list",  # bullet (FX rates drive translation)
        "Consolidation Engine": "accounting:intercompany_list",  # bullet (eliminations)
    },
    # 2.11 Tax
    "2.11": {
        "Sales Tax Engine": "accounting:tax_code_list",          # bullet
        "Tax Returns": "accounting:tax_return_list",             # bullet
        "Tax Calendar": "accounting:tax_return_list",            # bullet (filing due dates)
    },
    # 2.12 Reporting & Compliance
    "2.12": {
        "Financial Statements": "accounting:balance_sheet",      # bullet
        "Management Reports": "accounting:profit_and_loss",      # bullet (P&L = the management report)
        "Scheduled Reports": "accounting:scheduled_report_list",  # bullet
        "Dashboards": "accounting:accounting_dashboard",         # bullet
    },
    # 2.13 Budgeting & Planning
    "2.13": {
        "Budget Creation": "accounting:budget_list",             # bullet
        "Version Control": "accounting:budget_list",             # bullet (budget versions)
        "Variance Analysis": "accounting:budget_variance",       # bullet
    },
    # 2.14 Audit & Controls
    "2.14": {
        "SOX Controls": "accounting:internal_control_list",      # bullet
        "Audit Trail": "core:auditlog_list",                     # bullet (immutable log)
        "Access Controls": "accounts:role_list",                 # bullet (RBAC)
        "Document Management": "core:document_list",              # bullet
    },
    # 2.15 Integration & API — each connector category deep-links to the integrations list filtered
    # to that category (the IntegrationConfig list already supports ?category=).
    "2.15": {
        "Banking APIs": "accounting:integration_list?category=banking",      # bullet
        "Payment Gateways": "accounting:integration_list?category=payments",  # bullet
        "E-commerce": "accounting:integration_list?category=ecommerce",      # bullet
        "CRM": "accounting:integration_list?category=crm",                   # bullet
        "ERP": "accounting:integration_list?category=erp",                   # bullet
        "HRIS": "accounting:integration_list?category=hris",                 # bullet
        "Tax Software": "accounting:integration_list?category=tax",          # bullet
        "Document Storage": "accounting:integration_list?category=storage",  # bullet
        "Custom API": "accounting:integration_list",                         # bullet (full list)
    },
    # ========================= Module 3 — Human Resource Management (HRM)
    # 3.1 Employee Management — employee is core.Party + core.Employment + hrm.EmployeeProfile.
    "3.1": {
        "Employee Directory": "hrm:employee_list",       # bullet
        "Employee Profile": "hrm:employee_list",         # bullet (rich profile = detail page)
        "Employment Details": "hrm:employee_list",        # bullet (job/dept/manager on the profile)
        "Document Management": "hrm:employee_document_list",   # bullet (personnel-file vault)
        "Employee Lifecycle": "hrm:employee_lifecycle_list",  # bullet (dated job-history timeline)
        "HRM Overview": "hrm:hrm_overview",               # extra (module landing/dashboard)
    },
    # 3.2 Organizational Structure — rebuilt with the full entity set. Departments/cost-centers are
    # canonical core.OrgUnit nodes enriched by HRM companion profiles (head/owner/budget/code);
    # the org chart is derived from Employment.manager; Company Setup reads OrgUnit + branding.
    "3.2": {
        "Company Setup": "hrm:company_setup",              # bullet (company OrgUnit + branding)
        "Department Management": "hrm:department_list",    # bullet (OrgUnit + HRM dept profile/head)
        "Designation/Job Titles": "hrm:designation_list",  # bullet (job grade + salary band + JD)
        "Organization Chart": "hrm:org_chart",             # bullet (reporting-line / by-department)
        "Cost Centers": "hrm:costcenter_list",             # bullet (budget allocation + owner)
        "Job Grades": "hrm:jobgrade_list",                 # extra (grade catalog for designations)
    },
    # 3.3 Employee Onboarding — template→program→task model; Welcome Kit fields live on the program.
    "3.3": {
        "Onboarding Tasks": "hrm:onboardingprogram_list",       # bullet (tasks are managed on the program)
        "Document Collection": "hrm:onboardingdocument_list",   # bullet
        "Asset Allocation": "hrm:assetallocation_list",         # bullet
        "Orientation Schedule": "hrm:orientationsession_list",  # bullet
        "Welcome Kit": "hrm:onboardingprogram_list",            # bullet (welcome fields live on the program)
        "Onboarding Templates": "hrm:onboardingtemplate_list",  # extra (reusable checklist admin)
        "Template Tasks": "hrm:onboardingtemplatetask_list",    # extra (cross-template task catalog)
    },
    # 3.9 Attendance Management
    "3.9": {
        "Check-in/Check-out": "hrm:attendancerecord_list",  # bullet
        "Attendance Calendar": "hrm:attendancerecord_list",  # bullet (date-filtered list)
        "Attendance Regularization": "hrm:attendanceregularization_list",  # bullet (correction requests + approval)
        "Shift Management": "hrm:shift_list",                # bullet
        "Geofencing": "hrm:geofence_list",                  # bullet (GPS zones for field attendance)
        "Shift Assignments": "hrm:shiftassignment_list",     # extra (employee↔shift mapping)
    },
    # 3.10 Leave Management
    "3.10": {
        "Leave Types": "hrm:leavetype_list",             # bullet
        "Leave Policy": "hrm:leave_policy",              # bullet (accrual/carry-forward engine + config)
        "Leave Balance": "hrm:leaveallocation_list",     # bullet (per-employee allocation + balance)
        "Leave Application": "hrm:leaverequest_list",    # bullet
        "Leave Calendar": "hrm:leaverequest_list",       # bullet (request list as calendar source)
        "Leave Encashment": "hrm:leaveencashment_list",  # extra (encash unused balance → payout workflow)
    },
    # 3.11 Time Tracking
    "3.11": {
        "Timesheet": "hrm:timesheet_list",                          # bullet
        "Project Time Tracking": "hrm:timesheet_list",              # bullet (entries logged on the timesheet hub)
        "Billable Hours": "hrm:timesheet_utilization_report",       # bullet (billable/utilization report)
        "Overtime Tracking": "hrm:overtimerequest_list",            # bullet
        "Timesheet Approval": "hrm:timesheet_list?status=pending",  # bullet (pending-approval queue)
        "Project Time Report": "hrm:project_time_report",           # extra (logged hours vs project budget)
    },
    # 3.4 Employee Offboarding — resignation→clearance→F&F→letters. Experience Letter opens the
    # dedicated letters landing page (eligible cases + relieving/experience letter actions).
    "3.4": {
        "Resignation Management": "hrm:separationcase_list",   # bullet
        "Exit Interview": "hrm:exitinterview_list",            # bullet
        "Clearance Process": "hrm:clearanceitem_list",         # bullet
        "F&F Settlement": "hrm:finalsettlement_list",          # bullet
        "Experience Letter": "hrm:offboarding_letters",        # bullet (relieving + experience letters)
    },
    # 3.12 Holiday Management — all 3 NavERP.md bullets now live: the calendar, per-employee
    # floating-holiday elections (optional holidays + quota), and location/eligibility policies.
    "3.12": {
        "Holiday Calendar": "hrm:publicholiday_list",              # bullet
        "Floating Holidays": "hrm:floatingholidayelection_list",   # bullet
        "Holiday Policies": "hrm:holidaypolicy_list",              # bullet
    },
    # 3.13 Salary Structure — one PayComponent catalog serves 4 bullets; ?component_type= deep-links
    # let Variable Pay / Tax Components / Reimbursements each highlight on their filtered slice
    # (most-specific-match nav). Employee assignments are an extra live leaf.
    "3.13": {
        "Pay Components": "hrm:paycomponent_list",                                   # bullet
        "Salary Structure Templates": "hrm:salarystructuretemplate_list",            # bullet
        "Variable Pay": "hrm:paycomponent_list?component_type=variable",             # bullet
        "Tax Components": "hrm:paycomponent_list?component_type=statutory_deduction",  # bullet
        "Reimbursements": "hrm:paycomponent_list?component_type=reimbursement",      # bullet
        "Employee Salary Structures": "hrm:employeesalarystructure_list",            # extra
    },
    # 3.14 Payroll Processing — the PayrollCycle (run/approval) + Payslip (holds/arrears) surfaces serve
    # all 5 bullets; ?query deep-links keep Payroll Approval / Salary Holds / Bonus distinct on their slices.
    "3.14": {
        "Payroll Run": "hrm:payrollcycle_list",                              # bullet (calc engine / cycles)
        "Payroll Approval": "hrm:payrollcycle_list?status=pending_approval",  # bullet (approval queue)
        "Salary Holds": "hrm:payslip_list?on_hold=True",                     # bullet (held payslips)
        "Arrears Calculation": "hrm:payslip_list",                          # bullet (arrears entered per payslip)
        "Bonus Processing": "hrm:payrollcycle_list?cycle_type=bonus",        # bullet (bonus/off-cycle runs)
    },
    # 3.15 Statutory Compliance — StatutoryReturn (scheme-filtered) is the challan/return register
    # for the schemes computed IN payroll (PF/ESI/TDS), so those bullets deep-link to it; PT/LWF are
    # STATE-scoped config, so their bullets point at StatutoryStateRule (the state-wise slab/rule
    # table IS the PT/LWF surface the bullet describes). Mirrors 3.14's deep-linked ?query pattern.
    "3.15": {
        "PF Management": "hrm:statutoryreturn_list?scheme=pf",               # bullet (PF challan/return)
        "ESI Management": "hrm:statutoryreturn_list?scheme=esi",             # bullet (ESI contributions)
        "PT Management": "hrm:statutorystaterule_list?scheme=pt",            # bullet (state-wise PT slabs)
        "TDS Management": "hrm:statutoryreturn_list?scheme=tds_24q",         # bullet (Form 24Q / Form 16)
        "LWF Management": "hrm:statutorystaterule_list?scheme=lwf",          # bullet (state-wise LWF rules)
        "Statutory Configuration": "hrm:statutoryconfig_detail",             # extra (employer registrations/rates)
        "Statutory Identifiers": "hrm:employeestatutoryidentifier_list",     # extra (UAN/PF/ESI per employee)
        "Compliance Calendar": "hrm:statutory_compliance_calendar",          # extra (cross-scheme due-date view)
    },
    # 3.16 Tax & Investment — TaxRegimeConfig serves Tax Regime; InvestmentDeclaration serves Investment
    # Declaration; InvestmentProof (pending filter) serves Investment Proof; TaxComputation serves Tax
    # Computation; Form 16 Generation routes through the computation list (its detail links to the
    # form16_partb report — no standalone Form-16 model, per the reuse of StatutoryReturn(tds_form16)).
    "3.16": {
        "Tax Regime": "hrm:taxregimeconfig_list",                                   # bullet (old/new slabs + comparison)
        "Investment Declaration": "hrm:investmentdeclaration_list",                 # bullet (80C/80D/HRA/…)
        "Investment Proof": "hrm:investmentproof_list?verification_status=pending",  # bullet (upload + verify)
        "Tax Computation": "hrm:taxcomputation_list",                               # bullet (annual projection engine)
        "Form 16 Generation": "hrm:taxcomputation_list",                            # bullet (detail → Form 16 Part B)
        "Regime Comparison": "hrm:tax_regime_comparison",                           # extra (old-vs-new side-by-side)
    },
    # 3.17 Payout & Reports — PayoutBatch (generate/approve/disburse from a locked cycle) serves Bank
    # Integration; PayslipDistribution serves Payslip Generation; the payout-exceptions report + batch
    # payment-register serve Payment Register; BankReconciliation serves Reconciliation.
    "3.17": {
        "Bank Integration": "hrm:payoutbatch_list",                                 # bullet (disbursement batches + bank file)
        "Payslip Generation": "hrm:payslipdistribution_list",                       # bullet (digital payslip send/view/download)
        "Payment Register": "hrm:payout_exceptions",                                # bullet (exception/register reports; batch detail → register)
        "Reconciliation": "hrm:bankreconciliation_list",                            # bullet (bank statement match by UTR)
    },
    # 3.18 Goal Setting — first Performance-Management sub-module (OKR mechanics only; review
    # cycles/ratings/360/kudos/PIPs are later 3.19-3.21). Objective+KeyResult CRUD serve OKR/KPI
    # Management + Weight Assignment (KR weight editable on objective_detail); the objective_tree
    # serves Goal Alignment (cascade view); GoalPeriod serves Goal Timeline; the GoalCheckIn history
    # log serves Goal Tracking.
    "3.18": {
        "OKR/KPI Management": "hrm:objective_list",            # bullet (Objective + KeyResult CRUD)
        "Goal Alignment": "hrm:objective_tree",               # bullet (cascade/alignment tree view)
        "Weight Assignment": "hrm:objective_list",            # bullet (per-KR weight on objective_detail)
        "Goal Timeline": "hrm:goalperiod_list",               # bullet (quarterly/annual cycle catalog)
        "Goal Tracking": "hrm:goalcheckin_list",              # bullet (check-in history log)
    },
    # 3.19 Performance Review — second Performance-Management sub-module (formal appraisal cycles;
    # continuous feedback/kudos/1:1s are 3.20, PIP/coaching is 3.21). ReviewCycle serves Review
    # Cycles; the review list filtered by review_type serves Self-Assessment/Manager Review; the
    # unfiltered list (all review types incl. peer/upward) serves 360 Feedback; the calibration
    # board serves Calibration.
    "3.19": {
        "Review Cycles": "hrm:reviewcycle_list",                              # bullet (cycle catalog + phase machine)
        "Self-Assessment": "hrm:performancereview_list?review_type=self",     # bullet (self review_type slice)
        "Manager Review": "hrm:performancereview_list?review_type=manager",   # bullet (manager review_type slice)
        "360° Feedback": "hrm:performancereview_list",                        # bullet (all review types incl. peer/upward)
        "Calibration": "hrm:calibration_board",                               # bullet (calibration board)
    },
    # 3.20 Continuous Feedback — third Performance-Management sub-module: the ongoing/informal layer
    # (real-time kudos/appreciation/constructive feedback incl. a request-pull workflow + anonymous
    # masking; 1:1 meetings with shared/private notes + action items; a computed given/received/
    # requested feedback dashboard). PIP/warning-letters/coaching are 3.21. Real-time Feedback →
    # the Feedback CRUD; Anonymous Feedback → the is_anonymous=1 slice (most-specific match wins).
    "3.20": {
        "Real-time Feedback": "hrm:feedback_list",                            # bullet (Feedback CRUD, all types/visibility)
        "1:1 Meetings": "hrm:oneononemeeting_list",                           # bullet (OneOnOneMeeting + action items)
        "Feedback Dashboard": "hrm:feedback_dashboard",                       # bullet (given/received/requested computed view)
        "Anonymous Feedback": "hrm:feedback_list?is_anonymous=1",             # bullet (is_anonymous=True slice)
    },
    # 3.21 Performance Improvement — the FOURTH & FINAL Performance-Management sub-module (the
    # corrective-action / disciplinary layer): Performance Improvement Plans with an HR-approval
    # workflow, progressive warning letters, and manager-only coaching notes. The most confidential
    # HRM records — Coaching Notes intentionally has NO employee-facing view (coach/admin only).
    "3.21": {
        "PIP Management": "hrm:pip_list",                # bullet (PerformanceImprovementPlan CRUD + workflow)
        "Warning Letters": "hrm:warningletter_list",     # bullet (WarningLetter CRUD + issue/acknowledge/print)
        "Coaching Notes": "hrm:coachingnote_list",       # bullet (CoachingNote — coach/admin only)
    },
    # 3.22 Training Management — Instructor-Led Training scheduling/catalog (a NEW HRM domain, not a
    # Performance-Management continuation). Classroom/Virtual/External all resolve to filtered slices
    # of the one TrainingSession list (delivery_mode) so each highlights on its own page (most-specific
    # match wins). 3.23 Learning Management (LMS) and 3.24 Training Administration (nomination/
    # attendance/feedback/certificates/budget) are deferred sibling sub-modules, not built here.
    "3.22": {
        "Training Calendar": "hrm:training_calendar",                              # bullet (upcoming TrainingSession query view)
        "Training Catalog": "hrm:trainingcourse_list",                             # bullet (TrainingCourse CRUD)
        "Classroom Training": "hrm:trainingsession_list?delivery_mode=classroom",  # bullet (classroom slice)
        "Virtual Training": "hrm:trainingsession_list?delivery_mode=virtual",      # bullet (virtual slice)
        "External Training": "hrm:trainingsession_list?delivery_mode=external",    # bullet (external slice)
    },
    # 3.23 Learning Management (LMS) — the self-paced digital-learning layer on top of the 3.22
    # TrainingCourse catalog (no new course table). "Assessments" is a filtered slice of the Course
    # Content list (content_type=assessment) rather than a dedicated question-bank UI this pass;
    # "Gamification" is the computed points leaderboard (levels/leaderboard derived, not stored).
    # 3.24 Training Administration (nomination/attendance/feedback/certificates/budget) is deferred.
    "3.23": {
        "Course Content": "hrm:learningcontentitem_list",                              # bullet (LearningContentItem CRUD)
        "Learning Paths": "hrm:learningpath_list",                                     # bullet (LearningPath CRUD)
        "Assessments": "hrm:learningcontentitem_list?content_type=assessment",         # bullet (assessment-type slice)
        "Gamification": "hrm:learning_leaderboard",                                    # bullet (computed points leaderboard)
        "Progress Tracking": "hrm:learningprogress_list",                             # bullet (LearningProgress CRUD)
    },
    # 3.24 Training Administration — the operational/admin layer over 3.22 (TrainingSession) + 3.23
    # (LearningProgress): nomination + approval workflow, attendance, feedback, certificates. "Training
    # Budget" is a COMPUTED aggregate view (TrainingSession costs vs CostCenterProfile.budget_annual) —
    # no stored model. Final sub-module of the 3.22/3.23/3.24 training cluster.
    "3.24": {
        "Nomination": "hrm:trainingnomination_list",                # bullet (TrainingNomination CRUD + approval workflow)
        "Attendance Tracking": "hrm:trainingattendance_list",        # bullet (TrainingAttendance CRUD)
        "Training Feedback": "hrm:trainingfeedback_list",            # bullet (TrainingFeedback CRUD)
        "Certificates": "hrm:trainingcertificate_list",              # bullet (TrainingCertificate CRUD + issue/revoke/print)
        "Training Budget": "hrm:training_budget",                    # bullet (computed budget aggregate view)
    },
    # 3.25 Personal Information (Self-Service) — the ESS layer over the existing EmployeeProfile.
    # Profile Management/Contact Update get NO new model — they're the my_info hub + its direct-edit
    # form over EmployeeProfile's existing flat columns. Emergency Contacts/Bank Details/Family
    # Details are proper child tables lifting the 2-slot/1-slot flat-column limits. The
    # EmployeeInfoChangeRequest maker-checker workflow connecting all five is an extra live leaf.
    "3.25": {
        "Profile Management": "hrm:my_info",                        # bullet (ESS hub — view + employment context)
        "Contact Update": "hrm:my_info_edit",                       # bullet (direct-edit: address/personal email/mobile/photo)
        "Emergency Contacts": "hrm:emergencycontact_list",          # bullet (EmergencyContact CRUD, direct self-edit)
        "Bank Details": "hrm:employeebankaccount_list",             # bullet (EmployeeBankAccount CRUD, admin-gated writes)
        "Family Details": "hrm:familymember_list",                  # bullet (FamilyMember CRUD, admin-gated writes)
        "Change Requests": "hrm:changerequest_list",                # extra (EmployeeInfoChangeRequest maker-checker queue)
    },
    # 3.26 Request Management (Self-Service) — the employee request portal. Leave Requests /
    # Attendance Regularization reuse the existing 3.10/3.9 models verbatim (NO new model — this is
    # the second place their list URLs surface, alongside 3.9/3.10). Document Requests / ID Card
    # Request / Asset Requests are the three new request models (CRUD + submit/approve/reject +
    # fulfil/issue). My Requests is the unified ESS hub over all five request types.
    "3.26": {
        "Leave Requests": "hrm:leaverequest_list",                          # bullet (reuse 3.10 LeaveRequest, no new model)
        "Attendance Regularization": "hrm:attendanceregularization_list",   # bullet (reuse 3.9 AttendanceRegularization, no new model)
        "Document Requests": "hrm:documentrequest_list",                    # bullet (new DocumentRequest CRUD + workflow)
        "ID Card Request": "hrm:idcardrequest_list",                        # bullet (new IdCardRequest CRUD + workflow)
        "Asset Requests": "hrm:assetrequest_list",                          # bullet (new AssetRequest CRUD + workflow)
        "My Requests": "hrm:my_requests",                                   # extra (unified ESS hub over all five types)
    },
    # 3.27 Communication Hub — the internal employee-comms surface. Announcements (audience-targeted
    # admin posts), Birthday/Anniversary (a derived celebrations view, no model), Surveys (engagement
    # surveys + responses), Suggestions (employee idea box, admin-reviewed). Help Desk now resolves to
    # the dedicated 3.36 Helpdesk ticket list (built) — no longer the interim Suggestions box.
    "3.27": {
        "Announcements": "hrm:announcement_list",          # bullet (new Announcement CRUD + publish/pin/archive)
        "Birthday/Anniversary": "hrm:celebrations",        # bullet (derived view, no model)
        "Surveys": "hrm:survey_list",                      # bullet (new Survey + SurveyResponse engine)
        "Suggestions": "hrm:suggestion_list",              # bullet (new Suggestion, clones the 3.26 workflow)
        "Help Desk": "hrm:ticket_list",                    # bullet (now live — 3.36 Helpdesk tickets)
    },
    # 3.28 HR Reports — derived, read-only, @tenant_admin_required aggregate pages (no models). The
    # `hr_reports_index` landing hub is reachable from each report's Back link (not itself a bullet —
    # NavERP.md 3.28 has exactly 5 report bullets, each deep-linking to its drill-in report).
    "3.28": {
        "Headcount Report": "hrm:headcount_report",   # bullet (active/new-joins/exits, dept/designation/type)
        "Attrition Report": "hrm:attrition_report",   # bullet (SHRM annualized turnover, voluntary/involuntary, trend)
        "Diversity Report": "hrm:diversity_report",   # bullet (gender/age/tenure demographics, dept cross-tab)
        "Cost Reports": "hrm:cost_report",            # bullet (salary cost total + department-wise, CTC breakdown)
        "Hiring Reports": "hrm:hiring_report",        # bullet (time-to-hire/fill, source mix, funnel, offer accept %)
    },
    # 3.29 Attendance Reports — derived, read-only, @tenant_admin_required (no models). The
    # Utilization Report bullet REUSES the existing 3.11 timesheet_utilization_report (not rebuilt).
    "3.29": {
        "Attendance Summary": "hrm:attendance_summary_report",   # bullet (status breakdown + attendance %, trend)
        "Late/Early Departure": "hrm:late_early_report",         # bullet (late/early counts + avg mins, top offenders)
        "Absenteeism Report": "hrm:absenteeism_report",          # bullet (absence rate + frequent absentees, trend)
        "Overtime Report": "hrm:overtime_report",                # bullet (OT hours + pay-equivalent hours, no currency)
        "Utilization Report": "hrm:timesheet_utilization_report",  # bullet (REUSE 3.11 utilization report)
    },
    # 3.30 Leave Reports — derived, read-only, @tenant_admin_required (no models). Leave balance is
    # derived (allocated − used − encashed via _used_days_subquery). Comp-off has no first-class model.
    "3.30": {
        "Leave Register": "hrm:leave_register_report",   # bullet (employee×type grid: allocated/used/balance)
        "Leave Liability": "hrm:leave_liability_report", # bullet (encashable balance × rate, CTC/365 estimate fallback)
        "Comp-off Report": "hrm:comp_off_report",        # bullet (earned OT-comp-leave vs availed comp-off leave)
        "Leave Trend": "hrm:leave_trend_report",         # bullet (monthly leave-days by type/department, top takers)
    },
    # 3.31 Payroll Reports — derived, read-only, @tenant_admin_required (no models).
    # payroll_reports_index is the landing hub, not itself a bullet. cost_center_report has no direct
    # bullet either (NavERP.md's single "Cost Analysis" bullet covers both ctc_report and
    # cost_center_report) — reachable via the hub + a cross-link on ctc_report.html.
    "3.31": {
        "Salary Register": "hrm:salary_register_report",  # bullet (per-cycle earnings/deductions/net grid)
        "Tax Reports": "hrm:tax_report",                   # bullet (TDS/regime split, declarations, Form 16 register)
        "Statutory Reports": "hrm:statutory_report",       # bullet (PF/ESI/PT/LWF register, masked employee coverage)
        "Cost Analysis": "hrm:ctc_report",                 # bullet (structural CTC breakdown; cost_center_report cross-linked)
    },
    # 3.32 Analytics Dashboard — 2 new models (HRDashboard/HRDashboardWidget, mirrors CRM 1.6's
    # Analytics Dashboard mechanic) + 3 derived @tenant_admin_required views. Custom Dashboards ->
    # the CRUD list (any tenant user, @login_required); the other 3 bullets -> admin-only derived views.
    "3.32": {
        "Executive Dashboard": "hrm:executive_dashboard",   # bullet (curated KPI strip + alerts, admin-only)
        "Custom Dashboards": "hrm:hr_dashboard_list",        # bullet (saved widget dashboards, owner's + shared)
        "Predictive Analytics": "hrm:predictive_analytics",  # bullet (attrition-risk heuristic + hiring-needs projection, admin-only)
        "Benchmarking": "hrm:benchmarking",                  # bullet (period-over-period + vs-target scorecard, admin-only)
    },
    # 3.33 Asset Management — 2 new models (Asset, AssetMaintenance) + a nullable AssetAllocation.asset FK.
    # Asset Allocation deep-links into the register filtered to currently-assigned assets; Asset Return stays
    # on the existing 3.3 AssetAllocation list (its own system of record) filtered to returned; Depreciation
    # has no dedicated page — book value/accumulated depreciation are computed columns on the register itself.
    "3.33": {
        "Asset Register": "hrm:asset_list",                           # bullet (the central register)
        "Asset Allocation": "hrm:asset_list?status=assigned",          # bullet (register filtered to assigned)
        "Asset Return": "hrm:assetallocation_list?status=returned",    # bullet (existing 3.3 allocation list, filtered)
        "Maintenance": "hrm:assetmaintenance_list",                    # bullet (service/repair/AMC/warranty records)
        "Depreciation": "hrm:asset_list",                              # bullet (register w/ book-value column)
    },
    # 3.34 Expense Management — 3 new models (ExpenseCategory, ExpenseClaim, ExpenseClaimLine).
    # Approval Workflow deep-links to the "submitted" awaiting-action queue (manager_approved rows are one
    # status-dropdown click away); Reimbursement to the "approved" ready-to-pay queue; Policy Compliance to
    # the category list (where the limits/thresholds are configured — violations surface as claim badges).
    "3.34": {
        "Expense Categories": "hrm:expensecategory_list",
        "Expense Claims": "hrm:expenseclaim_list",
        "Approval Workflow": "hrm:expenseclaim_list?status=submitted",
        "Reimbursement": "hrm:expenseclaim_list?status=approved",
        "Policy Compliance": "hrm:expensecategory_list",
    },
    # 3.35 Travel Management — 3 new models (TravelPolicy, TravelRequest, TravelBooking); settlement reuses
    # hrm.ExpenseClaim (3.34). Booking Integration has no standalone page (bookings are inline rows under a
    # trip) so it deep-links to the request list. Travel Advance -> "approved" (advance actions actionable);
    # Travel Settlement -> "completed" (the closed-loop slice) — both one status-dropdown click from the list.
    "3.35": {
        "Travel Request": "hrm:travelrequest_list",
        "Booking Integration": "hrm:travelrequest_list",
        "Travel Policy": "hrm:travelpolicy_list",
        "Travel Advance": "hrm:travelrequest_list?status=approved",
        "Travel Settlement": "hrm:travelrequest_list?status=completed",
    },
    # 3.36 Helpdesk — the employee HR/IT/Admin/Facilities service desk. Ticket Management -> the central
    # ticket register; Ticket Categories -> the routing taxonomy (doubling as the KB taxonomy); SLA
    # Management -> the per-priority response/resolution target catalog (where SLAs are defined);
    # Knowledge Base -> the internal FAQ/self-help repository; Satisfaction Survey -> the CSAT-rated
    # tickets (?rated=1). An extra "SLA Breaches" leaf deep-links to open tickets past their SLA
    # (?sla=breached) — most-specific-match keeps it distinct from the bare Ticket Management list.
    "3.36": {
        "Ticket Management": "hrm:ticket_list",
        "Ticket Categories": "hrm:helpdeskcategory_list",
        "SLA Management": "hrm:helpdesksla_list",
        "Knowledge Base": "hrm:knowledgearticle_list",
        "Satisfaction Survey": "hrm:ticket_list?rated=1",
        "SLA Breaches": "hrm:ticket_list?sla=breached",
    },
    # 3.37 Compensation & Benefits — 4 of the 6 NavERP.md bullets are live; Compensation Planning
    # (merit/promotion cycles) and a formal monetary Rewards & Recognition are deferred (peer kudos
    # already ship in 3.20 Feedback/KudosBadge), so those two bullets stay roadmap placeholders.
    # Salary Benchmarking -> market-percentile catalog; Benefits Administration -> the benefit-plan
    # catalog; Flexible Benefits -> the opt-in/opt-out enrollment elections; Stock/ESOP Management ->
    # the equity-grant register (computed cliff/graded vesting).
    "3.37": {
        "Salary Benchmarking": "hrm:salarybenchmark_list",
        "Benefits Administration": "hrm:benefitplan_list",
        "Flexible Benefits": "hrm:employeebenefitenrollment_list",
        "Stock/ESOP Management": "hrm:equitygrant_list",
    },
    # 3.38 Talent Management & Succession Planning — 5 of the 6 bullets live. TWO of them need NO new
    # table and REUSE what already ships: "Talent Reviews" -> the 3.19 calibration board, and "Internal
    # Mobility" -> JobRequisition(posting_type=internal) from 3.5 (+ the 3.6 JobApplication pipeline).
    # "Retention Strategies" deep-links to the high-flight-risk member slice. "Career Pathing" is DEFERRED
    # (needs a CareerPath + EmployeeSkill taxonomy of its own), so it stays a roadmap placeholder.
    # Everything here is @tenant_admin_required — HiPo/9-box/flight-risk/bench data is HR-confidential.
    "3.38": {
        "Talent Pool": "hrm:talentpool_list",
        "Succession Planning": "hrm:successionplan_list",
        "Talent Reviews": "hrm:calibration_board",                            # REUSE (3.19)
        "Internal Mobility": "hrm:jobrequisition_list?posting_type=internal",  # REUSE (3.5/3.6)
        "Retention Strategies": "hrm:talentpoolmembership_list?flight_risk=high",
        "9-Box Grid": "hrm:talent_nine_box",                                  # extra (computed grid)
        "Talent Pool Members": "hrm:talentpoolmembership_list",               # extra
    },
    # 3.39 Compliance & Legal — all 6 bullets live, but "Disciplinary Actions" needs NO new model: it
    # REUSES the 3.21 WarningLetter (progressive discipline + issue/acknowledge + printable letter).
    # Labor Law Compliance deep-links to the labour-law slice of the one ComplianceRegister; Statutory
    # Registers is the same register unfiltered (muster rolls / wage registers / inspection reports).
    # Grievance is CONFIDENTIAL (own-vs-admin; is_anonymous masks the complainant from non-admins).
    "3.39": {
        "Labor Law Compliance": "hrm:complianceregister_list?register_type=labor_law_requirement",
        "Contract Management": "hrm:employmentcontract_list",
        "Policy Management": "hrm:hrpolicy_list",
        "Disciplinary Actions": "hrm:warningletter_list",                    # REUSE (3.21)
        "Grievance Handling": "hrm:grievance_list",
        "Statutory Registers": "hrm:complianceregister_list",
        "Policy Acknowledgments": "hrm:policyacknowledgment_list",           # extra
    },
    # 3.40 Workforce Planning — the demand side is the WorkforcePlan (+ its per-department lines), the
    # supply side is the EmployeeSkill inventory, and Gap/Analytics are derived views over both. Budget
    # Planning deep-links to the approved plans (that's the slice whose budget_impact is committed);
    # most-specific match wins, so it highlights on its own filtered page.
    "3.40": {
        "Demand Forecasting": "hrm:workforceplan_list",
        "Supply Analysis": "hrm:employeeskill_list",
        "Gap Analysis": "hrm:workforce_gap_analysis",
        "Budget Planning": "hrm:workforceplan_list?status=approved",
        "Scenario Planning": "hrm:workforcescenario_list",
        "Workforce Analytics": "hrm:workforce_analytics",
    },
    # 3.41 Employee Engagement & Wellbeing — an EXTENSION pass. "Engagement Surveys" deep-links to the NEW
    # SurveyActionPlan list (the one real gap this pass fills); pulse/eNPS survey DELIVERY itself stays
    # reachable via 3.27's own "Surveys" bullet (hrm:survey_list) — not duplicated here. The other four
    # bullets are program_type-filtered slices of the single WellbeingProgram catalog (the 3.40 "Budget
    # Planning" pattern: a query-string filter on the base entity's own list, most-specific match wins).
    "3.41": {
        "Engagement Surveys": "hrm:surveyactionplan_list",
        "Wellbeing Programs": "hrm:wellbeingprogram_list?program_type=wellness_challenge",
        "Work-Life Balance": "hrm:flexibleworkarrangement_list",
        "Employee Assistance": "hrm:wellbeingprogram_list?program_type=eap_counseling",
        "Culture & Values": "hrm:wellbeingprogram_list?program_type=culture_assessment",
        "Social Connect": "hrm:wellbeingprogram_list?program_type=team_event",
    },
    # 3.5 Job Requisition — authorization-to-hire hub, sequential approval chain, JD templates. The
    # list bullets deep-link to filtered slices of the one requisition list so each highlights on its
    # own page (most-specific match wins): Job Posting → the posted/published openings, Approval
    # Workflow → the pending-approval queue. Budget Management + Requisition Tracking are both the
    # full unfiltered list (budget columns / all-status tracking) so they co-highlight only there.
    "3.5": {
        "Job Posting": "hrm:jobrequisition_list?status=posted",                    # bullet (published openings)
        "Approval Workflow": "hrm:jobrequisition_list?status=pending_approval",    # bullet (pending queue)
        "Budget Management": "hrm:jobrequisition_list",                            # bullet (salary/cost columns)
        "Job Templates": "hrm:jobdescriptiontemplate_list",                        # bullet (reusable JD library)
        "Requisition Tracking": "hrm:jobrequisition_list",                         # bullet (all-status tracking)
    },
    # 3.6 Candidate Management — ATS candidate database, applications pipeline, talent-pool tags,
    # recruiting email templates + an append-only communication log, and the public career portal.
    # Resume Parser/Database/Search all resolve to the one candidate list (its filter bar covers
    # name/skill/resume-text search; NLP parsing is deferred) — they co-highlight on that page.
    "3.6": {
        "Application Portal": "hrm:application_list",           # bullet (applications pipeline — staff view)
        "Resume Parser": "hrm:candidate_list",                 # bullet (candidate DB w/ resume_text search)
        "Candidate Database": "hrm:candidate_list",            # bullet (talent pool + filters)
        "Resume Search": "hrm:candidate_list",                 # bullet (skill / full-text filter bar)
        "Candidate Communication": "hrm:communication_list",   # bullet (append-only email log)
        "Email Templates": "hrm:emailtemplate_list",           # extra (recruiting template library)
        "Talent Pool Tags": "hrm:candidatetag_list",           # extra (tag catalog)
        "Public Careers Page": "hrm:careers_list",             # extra (web-to-candidate portal)
    },
    # 3.7 Interview Process — interview scheduling + panel + structured scorecards over the 3.6
    # JobApplication spine. Scheduling/Panel/Reminders resolve to the interview list (panel is managed
    # on the interview detail; reminders are detail-page actions); Video Interview deep-links to the
    # video-mode filter (most-specific match highlights it distinctly); Feedback is its own scorecard
    # list. Live calendar/Zoom-Teams-Meet/SMS dispatch + AI scoring are deferred.
    "3.7": {
        "Interview Scheduling": "hrm:interview_list",          # bullet (calendar/slot list)
        "Interview Panel": "hrm:interview_list",               # bullet (panel managed on interview detail)
        "Interview Feedback": "hrm:interviewfeedback_list",    # bullet (structured scorecards)
        "Video Interview": "hrm:interview_list?mode=video",    # bullet (video-mode filtered slice)
        "Interview Reminders": "hrm:interview_list",           # bullet (invite/reminder = detail actions)
    },
    # 3.8 Offer Management — offer letter + multi-step approval + tracking + background check + pre-boarding
    # over the 3.6 JobApplication spine. Offer Letter Generation → the reusable letter-template library;
    # Offer Approval deep-links to the pending-approval queue (most-specific slice highlights it distinctly);
    # Offer Tracking → the all-status offer list; Background Verification → its own BGV records; Pre-boarding
    # → the accepted offers whose pre-boarding checklist is active (managed on the offer detail). Approval
    # chain + status machine mirror 3.5 Job Requisition; emails reuse the 3.6 candidate pipeline. Live
    # e-sign / background-check vendor APIs + acceptance-rate analytics are deferred.
    "3.8": {
        "Offer Letter Generation": "hrm:offerlettertemplate_list",     # bullet (letter-template library)
        "Offer Approval": "hrm:offer_list?status=pending_approval",    # bullet (pending-approval queue)
        "Offer Tracking": "hrm:offer_list",                            # bullet (all-status offer list)
        "Background Verification": "hrm:backgroundverification_list",  # bullet (BGV records)
        "Pre-boarding": "hrm:offer_list?status=accepted",              # bullet (accepted offers = active preboarding)
    },

    # ========================================= Module 4 — Supply Chain Management (SCM)
    # 4.1 owns the procure-to-pay transaction chain (PR → RFQ → quote award → PO → GRN → 3-way match
    # against accounting.Bill). Ownership note: NavERP-ERD.md originally listed PurchaseRequisition/
    # RFQ/VendorQuote/GoodsReceiptNote under Module 6 (Procurement); SCM ships first, so per the L29
    # "module that ships first owns the spine" precedent it owns them and Module 6 will EXTEND these
    # tables by FK (strategic sourcing, e-auctions, contract authoring, scorecards) rather than
    # re-declaring parallel schema. The ERD rows were updated to match.
    "4.1": {
        "Purchase Requisition": "scm:requisition_list",        # bullet (internal requests + approval + budget check)
        "Request for Quotation (RFQ)": "scm:rfq_list",         # bullet (multi-vendor RFQ + quote comparison)
        "Purchase Order (PO) Management": "scm:purchaseorder_list",  # bullet (generate/approve/amend/cancel)
        # The NavERP bullet asks for a supplier self-service portal. A real vendor login is deferred:
        # lesson L32 bars a STAFF sidebar bullet from pointing at a login-gated portal page, so this
        # points at the staff-side order list where acknowledgement/ship-date are recorded instead.
        "Vendor Portal": "scm:purchaseorder_list?status=sent",  # bullet (orders awaiting vendor acknowledgement)
        "Invoice Reconciliation": "scm:goodsreceipt_list",      # bullet (GRN + 3-way match vs accounting.Bill)
    },
    # 4.2 Supplier Relationship Management — SRM on the core.Party supplier spine (ships-first owner of
    # the supplier scorecard/contract/risk tables per L29; Module 6 extends by FK). Scorecards derive
    # delivery/quality/price/responsiveness from real 4.1 GRN + RFQQuote signals.
    "4.2": {
        "Supplier Onboarding": "scm:supplierprofile_list",       # bullet (qualification + due diligence)
        "Supplier Scorecard": "scm:scorecard_list",              # bullet (signal-derived performance rating)
        "Contract Management": "scm:contract_list",              # bullet (renewal alerts + T&C)
        "Supplier Catalog Management": "scm:catalog_list",       # bullet (free-text price lists, pending core.Item)
        "Risk Management": "scm:riskassessment_list",            # bullet (financial/geo/compliance/operational)
    },
    # 4.3 Inventory Management — SCM owns the inventory SPINE (Item/UOM/Location/StockMove/LotSerial)
    # ships-first (L29/L36); Module 5 Inventory will extend by FK. On-hand + valuation are DERIVED from
    # the append-only StockMove ledger, never stored.
    "4.3": {
        "Stock Control": "scm:item_list",                        # bullet (items + derived on-hand + lot/serial)
        "Warehouse Transfer": "scm:stocktransfer_list",          # bullet (between-location transfers, posts StockMove)
        "Stock Adjustment": "scm:stockadjustment_list",          # bullet (write-off/damage/cycle-count, posts StockMove)
        "Reorder Point Automation": "scm:reorder_alerts",        # bullet (low-stock alerts + one-click requisition)
        "Inventory Valuation": "scm:valuation_report",           # bullet (FIFO/LIFO/WAC over StockMove cost layers)
    },
    # 4.4 Warehouse Management — layered ON the 4.3 spine: bins are Locations (extended with
    # capacity/pick_sequence/abc_class), every movement posts through the same StockMove service, and
    # cycle counts resolve into the existing StockAdjustment rather than a second correction path.
    "4.4": {
        "Inbound Operations": "scm:putawaytask_list",            # bullet (receiving -> directed putaway)
        "Outbound Operations": "scm:picktask_list",              # bullet (wave/batch/zone picking + packing)
        "Bin/Location Management": "scm:location_list",          # bullet (the 4.3 locations, now with bin attributes)
        "Cycle Counting": "scm:cyclecounttask_list",             # bullet (scheduled counts -> StockAdjustment)
        "Yard Management": "scm:yardvisit_list",                 # bullet (trucks/trailers + dock doors)
    },
    # 4.5 OWNS the SalesOrder/SalesOrderLine document (ships-first, L28/L29/L36/L37): CRM built the
    # pre-order pipeline (Lead -> Opportunity -> Quote) across all twelve of its sub-modules and
    # deliberately never built an order, and Modules 8/9 don't exist. Module 8.6 "Order Management"
    # is a DIFFERENT, later feature set (amend/cancel with impact analysis, revenue recognition)
    # that will FK into this order rather than re-declare it. See research-scm-4.5.md.
    "4.5": {
        "Order Capture": "scm:salesorder_list",                       # bullet (manual entry + quote conversion)
        "Order Validation": "scm:salesorder_list?status=on_hold",     # bullet (the credit/fraud hold queue)
        "Order Allocation": "scm:salesorderallocation_list",          # bullet (soft reservations per location)
        "Backorder Management": "scm:salesorder_list?status=partially_fulfilled",  # bullet (part-covered orders)
        "Customer Notifications": "scm:salesorder_list?status=fulfilled",          # bullet (the notify hooks)
    },
    # 4.6 Transportation Management System (TMS) — Carrier master (spine-backed profile on core.Party),
    # Load (route + cube utilization), Shipment (append-only TrackingEvent log + POD), FreightInvoice
    # (3-way freight audit → drafts an accounting.Bill, L29). Route Planning and Load Optimization are
    # two facets of the same Load page (they co-highlight — the Load detail carries both the route stops
    # and the derived weight/volume utilization headline).
    "4.6": {
        "Route Planning": "scm:load_list",                # bullet (loads + ordered route stops)
        "Freight Audit & Payment": "scm:freightinvoice_list",  # bullet (billed-vs-contract match → Bill draft)
        "Carrier Management": "scm:carrier_list",         # bullet (3PL master + rate cards + scorecard)
        "Shipment Tracking": "scm:shipment_list",         # bullet (status/GPS event log + POD)
        "Load Optimization": "scm:load_list",             # bullet (cube utilization on the load detail)
    },
    # 4.7 Demand Planning & Forecasting — DemandForecast (+ its period waterfall) is the spine;
    # SeasonalityProfile doubles as the promotional-event window; DemandSignal is the short-horizon
    # sensing log; and Safety Stock Calculation points at a computed REPORT over the 4.3 ReorderRule
    # that 4.7 extended (the scm:reorder_alerts / scm:valuation_report precedent — a bullet may be a
    # report rather than a CRUD list).
    "4.7": {
        "Sales Forecasting": "scm:demandforecast_list",          # bullet (statistical forecast + period grid)
        "Seasonality Analysis": "scm:seasonalityprofile_list",   # bullet (seasonal curves AND promo events)
        "Demand Sensing": "scm:demandsignal_list",               # bullet (short-horizon signal triage log)
        # Deliberately the FULL list, not `?status=proposed`: the sidebar entry is the sub-module's
        # home, and the queue is one chip on that page. Filtering here would hide the accepted and
        # rejected history behind a link labelled "Collaborative Planning".
        "Collaborative Planning": "scm:forecastadjustment_list", # bullet (consensus + its review queue)
        "Safety Stock Calculation": "scm:safety_stock_report",   # bullet (computed policy over ReorderRule)
    },
    "4.8": {
        "Bill of Materials (BOM)": "scm:billofmaterials_list",      # bullet (versioned recipes + explosion)
        "Production Scheduling": "scm:production_schedule",         # bullet (infinite-capacity load board)
        "Work Order Management": "scm:workorder_list",              # bullet (the run lifecycle)
        "Material Resource Planning (MRP)": "scm:mrp_report",       # bullet (netting → make/buy suggestions)
        # The time-log list, not the work-centre master: the bullet is about TRACKING machine time,
        # labour time and progress, and that is what the log records. Work centres are reachable
        # from it and from the schedule board.
        "Shop Floor Control": "scm:productiontimelog_list",         # bullet (machine/labour/downtime log)
    },
    # 4.9 Quality Management System — InspectionPlan is the criteria master (no sidebar key: it is a
    # master reached from the inspection list, the WorkCenter / ReorderRule precedent) and doubles
    # as the audit checklist. QualityInspection is the execution record whose results are
    # SNAPSHOTTED, so editing a plan can never rewrite a past certificate. NonConformance is the ONE
    # finding register fed by inspections, receipts, production, suppliers and audits alike — audit
    # findings are NCR rows with source="audit", not a second table. Scrap posts an `adjustment`
    # StockMove (no new move type); quarantine flips LotSerial.status and posts NOTHING; SCM posts
    # no JournalEntry (L29). "Certificate of Analysis (CoA)" points at a computed REPORT over the
    # outgoing inspections (the scm:mrp_report / scm:safety_stock_report / scm:valuation_report
    # precedent — a bullet may be a report rather than a CRUD list).
    "4.9": {
        "Quality Inspection": "scm:qualityinspection_list",              # bullet (criteria + execution)
        "Non-Conformance Reports (NCR)": "scm:nonconformance_list",      # bullet (the finding register)
        "Corrective and Preventive Action (CAPA)": "scm:capaaction_list",  # bullet (RCA → tasks → verify)
        "Audit Management": "scm:qualityaudit_list",                     # bullet (schedule → findings → CAPA)
        "Certificate of Analysis (CoA)": "scm:coa_report",               # bullet (computed issue/print page)
    },
    # 4.10 Returns Management (Reverse Logistics) — ReturnReason and ReturnPolicy are masters with no
    # sidebar key (the InspectionPlan / WorkCenter / ReorderRule precedent), reached from the return
    # portal console. ReturnDisposition is the receiving bench and the ONLY thing in 4.10 that touches
    # the ledger: restock posts a POSITIVE `receipt` at a graded, written-down cost; everything else
    # posts nothing off the bench. Refund Processing points at a computed settlement QUEUE that drafts
    # an accounting.Invoice(kind="credit_note", status="draft") and stops — SCM posts no JournalEntry
    # (L29). "Return Portal" points at the STAFF console, not the token page: L32 bars a staff sidebar
    # bullet from pointing at a customer-facing page (this app already applied that at 4.1's
    # "Vendor Portal").
    "4.10": {
        "Return Merchandise Authorization (RMA)": "scm:returnauthorization_list",  # bullet (authorise + approve)
        "Refund Processing": "scm:refund_queue",                                   # bullet (computed settlement queue)
        "Disposition Management": "scm:returndisposition_list",                    # bullet (the receiving bench)
        "Return Portal": "scm:return_portal",                                      # bullet (STAFF console — L32)
        "Warranty Claims": "scm:warrantyclaim_list",                               # bullet (supplier recovery)
    },
    # 4.11 Supply Chain Analytics — all five bullets are COMPUTED pages. That is not a shortcut: the
    # survey of thirteen control-tower/spend-analytics products found the same shape in every one of
    # them, and the only things they store are metric targets, point-in-time snapshots and alert
    # instances carrying human acknowledgement state. So 4.11's three models are cross-cutting
    # machinery rather than one table per bullet, and none of them takes a sidebar key: KpiTarget and
    # KpiSnapshot are masters reached from the analytics pages (the InspectionPlan / WorkCenter /
    # ReorderRule / ReturnReason precedent), and the alert inbox `scm:supplychainalert_list` is
    # reached from the open-count chip in every analytics page header.
    #
    # 4.11 is READ-ONLY over every sub-module that precedes it: it writes no StockMove and no
    # JournalEntry. (Written as "4.1-4.10" when 4.11 shipped; 4.12 and 4.13 have landed since and
    # the statement still holds, so the range is now stated as a rule rather than a list that goes
    # stale on every release.) 4.13's `maintenance` moves are visible to 4.11's inventory
    # recency metrics and deliberately excluded from its COGS ones — see
    # `apps/scm/analytics.py` OUTBOUND_MOVE_TYPES vs COGS_MOVE_TYPES. "Financial
    # Reporting" is an OPERATIONAL margin estimate over SCM rows and says so on the page — the
    # statutory P&L belongs to apps.accounting (L29). "Predictive Analytics" is a deterministic,
    # fully explainable weighted composite rendered with its own component arithmetic; genuine
    # ML/AutoML is Module 10's 10.13, and the page deliberately never says "AI".
    #
    # The dashboard BUILDER stays out: 10.8 owns drag-and-drop canvases and 10.11 owns a
    # formula-authored KPI library, so 4.11 ships a CLOSED metric registry instead.
    "4.11": {
        "Inventory Dashboards":  "scm:inventory_analytics",   # bullet (turnover, dead stock, aging buckets)
        "Procurement Analytics": "scm:spend_analytics",       # bullet (spend cube + savings + supplier trend)
        "Logistics KPIs":        "scm:logistics_kpis",        # bullet (OTD/OTIF, freight/unit, utilization)
        "Financial Reporting":   "scm:margin_analytics",      # bullet (margin + cost-to-serve — NOT the ledger)
        "Predictive Analytics":  "scm:disruption_risk",       # bullet (explainable composite + spike detection)
    },
    # 4.12 Contract & Compliance Management. "Contract Repository" points at 4.2's EXISTING
    # scm:contract_list rather than standing up a second contract table: SupplierContract already
    # carries party, type (incl. nda/sla and now logistics), status, dates, value, currency, terms
    # and the renewal window, and 4.12 adds only the amendment hierarchy + owner it was missing.
    # Same precedent as 4.4 pointing its "Bin/Location Management" bullet at 4.3's scm:location_list.
    #
    # The carbon-footprint report is reached from a chip in the Sustainability list header rather
    # than from a sixth key — 4.12 has five bullets in NavERP.md and the sidebar mirrors it exactly.
    #
    # 4.12 writes no StockMove and no JournalEntry. The tonne-km figure is an OPERATIONAL estimate
    # from published per-mode factors and says so on its own page; statutory emissions disclosure is
    # not SCM's to make. Audit findings and remediation stay with 4.9 (NonConformance/CapaAction) —
    # a failed compliance check links out by reference rather than growing a second finding table.
    "4.12": {
        "Contract Repository":     "scm:contract_list",                  # bullet (4.2's list, extended)
        "Compliance Tracking":     "scm:compliancerequirement_list",     # bullet (the obligation register)
        "Trade Documentation":     "scm:tradedocument_list",             # bullet (BoL / CI / packing list)
        "License Management":      "scm:tradelicense_list",              # bullet (register + balance + expiry)
        "Sustainability Tracking": "scm:sustainabilityassessment_list",  # bullet (ESG + carbon report chip)
    },
    # 4.13 Asset Management — the maintenance side of the plant, and the L36 ownership call is that
    # `scm.Asset` IS the operational asset spine. Module 11 (Asset Management) EXTENDS this table
    # rather than standing up a second one, exactly as 4.12 extended 4.2's SupplierContract instead
    # of growing a parallel contract register. One machine, one row, one code.
    #
    # **`MaintenanceWorkOrder` is NOT 4.8's `WorkOrder`.** They share four letters and nothing else:
    # 4.8's WorkOrder MAKES product — it explodes a BOM, consumes components and produces finished
    # goods through `consumption`/`production` stock moves — while 4.13's MaintenanceWorkOrder
    # REPAIRS a machine, consumes spares through a `maintenance` move and carries the downtime,
    # failure codes and labour that every reliability figure (MTBF/MTTR/availability) is derived
    # from. Two tables, two prefixes (`work-orders/` vs `maintenance-work-orders/`, distinct whole
    # path components), two sidebar bullets in two different sub-modules. Merging them would put a
    # production schedule and a breakdown queue in one list.
    #
    # **"Spare Parts Inventory" is a COMPUTED page over 4.3, not a table.** There is no `SparePart`
    # model: a spare part is an `scm.Item` flagged `is_spare_part`, its on-hand is the live SUM of
    # the append-only `StockMove` ledger (nothing stored to drift from it) and its min/max come from
    # the same `ReorderRule` the buyer already maintains. A second parts catalogue would be a second
    # thing to keep in step with the ledger. Precedent: 4.4 points its "Bin/Location Management"
    # bullet at 4.3's `scm:location_list`, and 4.12 points "Contract Repository" at 4.2's list.
    #
    # **"Asset Depreciation" is a COMPUTED report over `accounting.FixedAsset`.** Acquisition cost,
    # accumulated depreciation, method and useful life belong to apps.accounting, which also posts
    # the depreciation JOURNAL; 4.13 READS those figures, stores none of them, recomputes none of
    # them and posts NO JournalEntry (L29). The page's own contribution is the SCM half — issued
    # parts at the cost they were drawn at, plus labour, plus contractor charges — and the
    # repair-vs-replace ratio between the two. Two writers of one accumulated figure is exactly how
    # the two numbers on the two pages come to disagree.
    #
    # NO sidebar key for `MeterReading`, `AssetSparePart`, `MaintenanceWorkOrderPart` or
    # `MaintenanceWorkOrderTask` — NavERP.md gives 4.13 five bullets and the sidebar mirrors it
    # exactly. The reading log is reached from the asset's meter panel and from
    # `scm:meterreading_list`; the three children are panels on their parent's detail page. That is
    # the WorkCenter / ReorderRule / ReturnReason / InspectionPlan precedent: a master or child
    # reached from the page that uses it takes no bullet of its own. The PM forecast board
    # (`scm:pm_forecast`) is likewise reached from a chip in the Preventive Maintenance list header
    # rather than from a sixth key.
    "4.13": {
        "Asset Registry":         "scm:asset_list",                   # bullet (the plant register + 360° page)
        "Preventive Maintenance": "scm:maintenanceplan_list",         # bullet (PM programme + generate)
        "Breakdown Maintenance":  "scm:maintenanceworkorder_list",    # bullet (the job ladder + downtime)
        "Spare Parts Inventory":  "scm:sparepart_list",               # bullet (COMPUTED over 4.3 — no table)
        "Asset Depreciation":     "scm:asset_depreciation_report",    # bullet (COMPUTED over accounting)
    },
    # 4.14 Labor Management. Five bullets, five staff-facing pages, and three of the five are worth
    # explaining because the obvious reading of each is the wrong one.
    #
    # **"Time & Attendance" does NOT point at an attendance table, because HRM already owns one.**
    # `hrm.AttendanceRecord` is unique per (tenant, employee, date) with punch times, derived hours,
    # geofence and biometric source — it answers "did this person come to work today". A second table
    # answering the same question is how two systems come to disagree about whether somebody was
    # there. `scm:laborsession_list` is the layer BENEATH it: a shift at a warehouse whose minutes are
    # split into booked activity intervals, which is what an LMS measures and what a one-row-per-day
    # attendance record structurally cannot hold. `LaborSession.work_date` is deliberately the same
    # grain as `AttendanceRecord.date` so the two can be reconciled in a report — WITHOUT a FK.
    # `apps/scm` contains zero `hrm.*` references and this sub-module did not add the first.
    #
    # **"Payroll Integration" is a read-only CSV hand-off, not a posting.** `scm:labor_payroll_export`
    # aggregates approved sessions per worker per period and writes NOTHING — not to `hrm.*`, not to
    # `accounting.*`. It is not merely being cautious: `accounting.PayrollRun` is a whole-company
    # period ACCRUAL with no employee lines and no hours columns, so "drafting" one from warehouse
    # labour would be wrong rather than redundant. Contrast 4.6's freight audit, which DOES draft an
    # `accounting.Bill` — because a Bill is a document with lines and a payee, and a PayrollRun isn't.
    #
    # **"Task Assignment" is a COMPUTED console over 4.4's EXISTING tables.** `PickTask`,
    # `PutawayTask` and `CycleCountTask` already carry `assigned_to`, a status and lifecycle stamps,
    # so `scm:labor_board` groups and re-assigns those rows and 4.14 declares NO task table and adds
    # NO second assignee column (migration 0024 has no `AddField` at all, which is the evidence).
    # Same precedent as 4.13's "Spare Parts Inventory" computing over 4.3 and 4.4's "Bin/Location
    # Management" pointing at 4.3's `scm:location_list`.
    #
    # **"Performance Tracking" points at the standards library** rather than at a figures page,
    # because the engineered standard is what makes productivity measurable at all — units per hour
    # with nothing to compare it against is trivia. The scorecard itself (`scm:labor_scorecard`) is
    # reached from a chip in that list's header, the `pm_forecast` precedent.
    #
    # NO sidebar key for `LaborActivity` or `LaborPlanLine` — NavERP.md gives 4.14 five bullets and
    # the sidebar mirrors it exactly. Activities are a panel on their session (and have their own
    # list page reached from there); plan lines are the grid on their plan. That is the established
    # WorkCenter / ReorderRule / ReturnReason / InspectionPlan / KpiTarget rule: a child or master
    # reached from the page that uses it takes no bullet of its own.
    "4.14": {
        "Labor Planning":       "scm:laborplan_list",         # bullet (volume -> required headcount)
        "Time & Attendance":    "scm:laborsession_list",      # bullet (the warehouse SHIFT, not HR)
        "Task Assignment":      "scm:labor_board",            # bullet (COMPUTED over 4.4 - no table)
        "Performance Tracking": "scm:laborstandard_list",     # bullet (the library + scorecard chip)
        "Payroll Integration":  "scm:labor_payroll_export",   # bullet (CSV hand-off - zero writes)
    },
    # --- 4.15 Cold Chain Management ---
    # Five bullets, five pages, and THREE of the five are COMPUTED pages rather than tables — which is
    # the headline fact about this sub-module and the reason the mapping below needs explaining.
    #
    # **"Temperature Monitoring" points at the MONITOR register, not at the reading ledger.** A
    # monitoring point is "one device, watching one thing, from one date, against these limits", and
    # that row is what a user configures, retires and calibrates. `TemperatureReading` is the
    # append-only interval log underneath it (~17.5k rows per monitor per year) and has no edit and no
    # delete by design; it is reached from the monitor it belongs to and from
    # `scm:temperaturereading_list`, exactly as 4.13's `MeterReading` log is. A ledger takes no bullet
    # of its own — the WorkCenter / ReorderRule / ReturnReason / InspectionPlan / KpiTarget rule.
    #
    # **"Cold Storage Inventory" is 4.3 FILTERED, and declares no table.** On-hand is the live SUM of
    # the append-only `StockMove` ledger, the condition mismatch is the two `storage_condition`
    # columns disagreeing, expiry is `LotSerial.expiry_date` and quarantine is `LotSerial.status` —
    # which **4.9's non-conformance verb writes and 4.15 only READS**. Same precedent as 4.13's
    # "Spare Parts Inventory" computing over 4.3 rather than forking a second parts master.
    #
    # **"Compliance Reporting" is a computed page plus three stored columns** (the monitor's
    # calibration triple). The excursion log is 4.15's own rows filtered by window, the temperature
    # profile is derived over `TemperatureReading` through `apps/scm/coldchain.py`, and the audit
    # trail is `core.AuditLog` — there is no second audit table. The page states its own NON-CLAIM:
    # it is not a validated 21 CFR Part 11 / EU Annex 11 system.
    #
    # **"Maintenance of Reefers" is a BOARD over 4.13, and 4.15 declares ZERO maintenance entities.**
    # A reefer is DERIVED as *an `Asset` with an active `ColdChainMonitor`* — no `reefer` asset type
    # and deliberately never one, because a hand-set type goes stale the day a unit is repurposed
    # while "has a live probe pointed at it" cannot. Every maintenance column on it is 4.13's own.
    "4.15": {
        "Temperature Monitoring":  "scm:coldchainmonitor_list",           # bullet (the monitor register)
        "Excursion Management":    "scm:temperatureexcursion_list",       # bullet (the triage queue)
        "Cold Storage Inventory":  "scm:cold_storage_report",             # bullet (COMPUTED over 4.3)
        "Compliance Reporting":    "scm:cold_chain_compliance_report",    # bullet (COMPUTED + CSV)
        "Maintenance of Reefers":  "scm:reefer_board",                    # bullet (COMPUTED over 4.13)
    },
    # 4.16 Customer Portal. Five bullets, five STAFF-reachable pages — and the staff/customer split
    # is the whole design decision here, so it is worth stating rather than inferring.
    #
    # **Every bullet points at a STAFF page (L32).** The sidebar is the staff application; a bullet
    # that opened a login-gated customer page would be a dead end for the person clicking it, since
    # a staff user has no `crm.CustomerPortalAccess` row and `_portal_account()` would refuse them
    # at the first step. The gated customer surface (`scm:portal_home` and its seven siblings) is
    # reached BY CUSTOMERS at `/scm/portal/`, and by staff only through the render-as preview. Same
    # resolution 4.1's "Vendor Portal" and 4.10's "Return Portal" already reached.
    #
    # **"Order Tracking" and "Catalog Browsing" are COMPUTED pages, not tables** — the `labor_board`
    # / `sparepart_list` precedent. 4.16 declares NO order table, NO shipment table and NO catalog
    # table: 4.5 owns the order, 4.6 owns tracking and POD, 4.3 owns the item and the append-only
    # ledger that on-hand is derived from. `portal_order_tracking` exists because it JOINS 4.5 to
    # 4.6 in one row, which neither module's own list page shows; `portal_catalog_preview` renders
    # one customer's projection server-side (# SECURITY: render-as, never authenticate-as).
    #
    # **"Account Management" points at `portalaccount_list`, not at a customer profile page.** The
    # bullet is about MANAGING accounts — enablement, entitlements, who has never logged in — and
    # L32 bars a staff bullet from targeting the login-gated `portal_profile`.
    #
    # **NO sidebar key for `PortalActivity`.** NavERP.md gives 4.16 five bullets and the sidebar
    # mirrors it exactly. The activity log is a panel on the account detail page and has its own
    # list page reached from there. That is the established WorkCenter / ReorderRule / ReturnReason
    # / InspectionPlan / KpiTarget / MeterReading rule: a child or master reached from the page that
    # uses it takes no bullet of its own.
    "4.16": {
        "Order Tracking":     "scm:portal_order_tracking",      # bullet (COMPUTED join of 4.5 + 4.6 - no table)
        "Account Management": "scm:portalaccount_list",         # bullet (the enablement + entitlement console)
        "Document Retrieval": "scm:portaldocumentshare_list",   # bullet (what was shared, and the proof it was fetched)
        "Support Ticketing":  "scm:portalorderinquiry_list",    # bullet (the triage queue over crm.Case)
        "Catalog Browsing":   "scm:portal_catalog_preview",     # bullet (staff as-seen-by-customer-X, render-as)
    },
    # 4.17 Third-Party Logistics (3PL) Management. Five bullets in NavERP.md, five keys here, and
    # every one of them lands on a page that exists.
    #
    # **NO sidebar key for `ClientRateCard`.** The rate card is the pricing a billing run is
    # calculated against, reached from the client detail page, from the billing-run list and from
    # the client list — the same WorkCenter / ReorderRule / ReturnReason / KpiTarget / MeterReading /
    # PortalActivity rule every sub-module before this one follows: a master reached from the page
    # that uses it takes no bullet of its own. Adding a sixth key here would put a link in the
    # sidebar that NavERP.md does not name.
    #
    # "Client Integration" points at the CLIENT LIST rather than at a sync console, because there is
    # no sync console to point at and inventing a dead link is worse than pointing at the real thing
    # (L32). `integration_mode`, `client_system`, `edi_partner_id`, `edi_qualifier` and
    # `last_synced_at` are a field block ON `LogisticsClient` — the client list filters by
    # integration mode and the detail page shows the block, so this bullet is where a user actually
    # configures and inspects the connection today.
    "4.17": {
        "Client Billing":               "scm:clientbillingrun_list",     # bullet (ledger-derived run -> DRAFT accounting.Invoice)
        "Client Inventory Segregation": "scm:client_inventory_report",   # bullet (COMPUTED over Item.owner_client + StockMove - no table)
        "SLA Management":               "scm:clientsla_list",            # bullet (recompute derives the achievement, never typed)
        "Client Integration":           "scm:logisticsclient_list",      # bullet (the EDI/API field block lives on the client master)
        "Warehouse Rental Management":  "scm:client_space_report",       # bullet (COMPUTED - committed space beside reserved bins)
    },
    # 4.18 Finance & Accounting Integration. THREE of these five bullets are READ-ONLY COMPUTED
    # pages, and that is the sub-module's central ruling rather than a shortcut: what we owe and what
    # we are owed already exist as POINTERS into `apps/accounting` from six shipped models, so an AP
    # table, an AR table or a budget table here would be a second copy of the same money that drifts
    # the first time Accounting voids something (L29). Every target below is a real STAFF-facing page
    # that renders today; none is a placeholder (L32).
    "4.18": {
        "Accounts Payable":         "scm:finance_payables",          # bullet (READ-ONLY register over 4.1 GoodsReceiptNote.bill + 4.6 FreightInvoice.bill + 4.18 LandedCostVoucher.bill - no AP table)
        "Accounts Receivable":      "scm:finance_receivables",       # bullet (READ-ONLY register over 4.5 SalesOrder.invoice + 4.17 ClientBillingRun.invoice + 4.10 ReturnAuthorization.credit_note - no AR table)
        "Landed Cost Calculation":  "scm:landedcostvoucher_list",    # bullet (the one genuinely new capability - voucher + charges + derived allocations)
        "Budgeting":                "scm:finance_budget_variance",   # bullet (COMPUTED over accounting.BudgetLine.org_unit vs PR/PO commitments vs freight+landed actuals - no Budget table)
        "Tax Management":           "scm:dutytariff_list",           # bullet (HS x origin duty master; sales/VAT/GST stays accounting.TaxCode, FK'd from the charge line)
    },
    # NO sidebar key for `LandedCostCharge` or `LandedCostAllocation`, and none for the landed-cost
    # variance report: the charges are reached from the voucher detail page and the allocations are a
    # derived ledger shown there too — the `ClientRateCardLine` / `ReorderRule` / `ReturnReason` /
    # `MeterReading` rule. A sidebar entry per child row would list plumbing, not features.
    # 4.19 Integration & API Gateway. The first FOUR bullets are four CATEGORY-SCOPED ROUTES over one
    # `IntegrationEndpoint` table — `integrationendpoint_erp_list` and its three siblings all bind
    # the same view with `category` pinned by the route's extra-options dict. That is deliberate and
    # it is the honest shape: ERP, e-commerce, IoT and EDI are four kinds of the same thing (a
    # registered connection with a transport, an auth method and a health state), so four tables
    # would be one table copied four times with the copies free to drift. Pinning the category in the
    # ROUTE rather than in a query string is what keeps each bullet a real page with its own heading
    # and its own header chips — a `?category=` link is a filter a user loses on the next click.
    # Every target below renders today; none is a placeholder (L32).
    "4.19": {
        "ERP Integration":        "scm:integrationendpoint_erp_list",        # bullet (category-pinned route: SAP / Oracle / NetSuite / Dynamics connections)
        "E-commerce Integration": "scm:integrationendpoint_ecommerce_list",  # bullet (category-pinned route: Shopify / Magento / WooCommerce / Amazon)
        "IoT Gateway":            "scm:integrationendpoint_iot_list",        # bullet (category-pinned route: RFID readers / scanners / sensor gateways)
        "EDI Management":         "scm:integrationendpoint_edi_list",        # bullet (category-pinned route: VAN / AS2 interchange + the X12 exchange log)
        "Webhooks":               "scm:webhooksubscription_list",            # bullet (the standing push rules; their attempt log hangs off each rule's detail page)
    },
    # --- Module 5 Inventory Management System ---------------------------------------------------
    # 5.1 Product & Catalog Management. The SKU master and its hierarchical categorization are
    # 4.3's `scm.Item` / `scm.ItemCategory` (L36: extend the spine, never re-declare it), so those
    # two bullets point AT the owning module's live pages. What 5.1 itself adds is the catalog
    # layer around that spine — typed attributes, sell-side price rows, imagery & documents.
    "5.1": {
        "SKU Management":              "scm:item_list",
        "Product Categorization":      "scm:category_list",
        "Product Attributes":          "inventory:itemattribute_list",
        "Pricing & Costing":           "inventory:itemprice_list",
        "Product Imagery & Documents": "inventory:productfile_list",
    },
    # 5.2 Vendor / Supplier Management. Three of the four bullets are ALREADY the 4.2 SRM pages —
    # the supplier spine (directory/scorecard/contract) is owned by SCM per L36, and re-declaring
    # any of it here would be a second master for the same vendor. The one genuine gap is the
    # conversation itself, so 5.2's only new table is the inventory.VendorCommunication log.
    "5.2": {
        "Supplier Directory":            "scm:supplierprofile_list",          # bullet (4.2 SRM master)
        "Supplier Performance Tracking": "scm:scorecard_list",                # bullet (4.2 signal-derived)
        "Contract & Terms Management":   "scm:contract_list",                 # bullet (terms on the contract; lead time/MOQ on catalog lines)
        "Vendor Communication Log":      "inventory:vendorcommunication_list",  # bullet (the new log)
    },
    # 5.3 Purchase Order (PO) Management. The PO DOCUMENT is 4.1's scm.PurchaseOrder (L36:
    # extend the spine, never re-declare it) - manual drafting and status tracking point AT
    # the spine's own pages. What SCM's built-in lifecycle lacks is the management layer this
    # sub-module adds: reorder-point AUTO-drafting into spine orders, multi-tier approval
    # ROUTING (rules + per-tier decisions; scm's approve is a single signature), and an
    # email/EDI dispatch log (scm's send is a bare status flip with no proof of transmission).
    "5.3": {
        "PO Creation & Drafting":         "scm:purchaseorder_create",   # bullet (the spine's full creation form)
        "Auto-Draft from Reorder Points": "inventory:reorderdraft",     # extra (reorder rules -> draft spine POs)
        "Approval Workflows":             "inventory:approval_queue",   # bullet (multi-tier routing + decision trail)
        "PO Dispatch":                    "inventory:dispatch_list",    # bullet (email/EDI transmission log)
        "PO Tracking":                    "scm:purchaseorder_list",     # bullet (Draft/Sent/Partially Received/Closed live on the spine)
    },
    # 5.4 Receiving & Putaway. Bullets 1-3 are SCM-owned (L29/L36): the GRN document, its
    # three-way match machine and 4.9's receiving inspections already exist - the sidebar
    # points AT them. The genuine gap is bullet 4: "directed" putaway has a strategy label
    # on scm.PutawayTask but no engine, so inventory owns the rule table + a computed
    # suggestions page over open tasks (zero writes into SCM; overrides happen there).
    "5.4": {
        "Goods Receipt Note (GRN)":       "scm:goodsreceipt_list",          # bullet (4.1 document)
        "Three-Way Matching":             "scm:goodsreceipt_list",          # bullet (match_status badges live there)
        "Quality Inspection (Receiving)": "scm:qualityinspection_list",     # bullet (4.9 QMS)
        "Putaway Logic":                  "inventory:putaway_suggestions",  # bullet (computed queue; rules CRUD linked from its header)
    },
    # 5.5 Warehousing & Bin Management. The warehouse/zone/aisle/rack/bin STRUCTURE is
    # 4.3's self-referential scm.Location tree (L36 - extend the spine, never re-declare
    # it), so the structure bullet points AT the spine's own pages. What nothing else
    # records is the per-bin capacity ENVELOPE (weight AND volume AND quantity - the one
    # generic Location.capacity number cannot say "full by weight before full by count"),
    # a layout map computed over that tree plus the ledger, and the bypass-storage
    # cross-dock flow whose two legs post into the same append-only StockMove book.
    "5.5": {
        "Warehouse Structure":      "scm:location_list",           # bullet (4.3's location tree master)
        "Bin Capacity Management":  "inventory:bincapacity_list",  # bullet (per-bin weight/volume/qty envelopes)
        "Warehouse Mapping":        "inventory:warehousemap",      # bullet (computed layout page - declares no table)
        "Cross-Docking":            "inventory:crossdockorder_list",  # bullet (dock-to-dock flow posting StockMoves)
    },
    # 5.6 Inventory Tracking & Control. The QUANTITY spine is 4.3's append-only StockMove
    # ledger and its FIFO/LIFO/WAC cost-layer walk already lives on scm's valuation report
    # (L36 - point at it, never re-declare it). What this sub-module adds is the CONTROL
    # layer around that ledger: real-time availability derived from every claim on stock
    # (4.5 allocations + reservations), a status classification for damaged/expired/held
    # units, and general-purpose soft locks against any reference.
    "5.6": {
        "Real-Time Stock Levels":   "inventory:stocklevels",       # bullet (computed page - on-hand/allocated/available/on-order)
        "Stock Status Management":  "inventory:stockstatus_list",  # bullet (active/damaged/expired/on-hold classifications)
        "Inventory Valuation":      "scm:valuation_report",        # bullet (4.3's FIFO/LIFO/WAC cost-layer walk owns this)
        "Inventory Reservations":   "inventory:reservation_list",  # bullet (RSV- soft claims vs SO/job/project)
    },
    # 5.7 Stock Movement & Transfers. The movement DOCUMENT is 4.3's scm.StockTransfer
    # (L36 - extend the spine, never re-declare it): drafting and execution stay on its
    # SCM pages, whose complete action still posts the paired StockMove legs (the spine
    # grew a pending_approval/approved pair of governed states plus a nullable route FK
    # for exactly this). What this sub-module adds is the governance around that
    # document: the board classifies every movement live into inter- vs intra-warehouse,
    # tiered approval rules gate who may move stock, and the routing catalog says how.
    "5.7": {
        "Inter-Warehouse Transfers":   "inventory:transfer_board?scope=inter",   # bullet (board lens over the spine register)
        "Intra-Warehouse Transfers":   "inventory:transfer_board?scope=intra",   # bullet (same ledger, within one warehouse root)
        "Transfer Approval Workflow":  "inventory:transfer_queue",               # bullet (tiered sign-off; TA- decision rows)
        "Transfer Routing":            "inventory:transferroute_list",           # bullet (routing catalog + transit windows)
    },
    # 5.8 Lot & Serial Number Tracking. The lot/serial ROWS are 4.3's scm.LotSerial
    # (L36 - point at it, never re-declare it), so Serial Number Tracking maps straight
    # at that master. What nothing else provides is the management layer around it:
    # pattern-based batch NUMBER generation (the spine's create form is free-typed), an
    # expiry/FEFO board that turns per-SKU shelf-life policy into a do-not-ship line
    # over the ledger, and recall tracing that walks the append-only book backward and
    # forward through transformation references.
    "5.8": {
        "Lot/Batch Generation":           "inventory:lotrule_list",   # bullet (rules CRUD + one-click mint into scm.LotSerial)
        "Serial Number Tracking":         "scm:lotserial_list",       # bullet (4.3's lot/serial master owns the rows)
        "Shelf-Life & Expiry Management": "inventory:fefo_board",     # bullet (FEFO pick order + policies linked from its header)
        "Traceability & Genealogy":       "inventory:traceability",   # bullet (computed recall trace over StockMove)
    },
    # 5.11 Stocktaking & Cycle Counting. The count EXECUTION spine is 4.4's
    # scm.CycleCountTask (+lines): blind server-side expected snapshots and
    # reconciliation into exactly one StockAdjustment (L36 - point at it, never
    # re-declare it), so the Blind Counts bullet maps straight at that master.
    # What nothing else provides is the recurring CALENDAR (programs minting spine
    # sheets on a daily/weekly/monthly cadence over zones or ABC classes), the
    # warehouse-wide FREEZE event that spawns one sheet per bin and holds until
    # every sheet closes, and the analysis lens over counted-vs-expected variance.
    "5.11": {
        "Full Physical Inventory":         "inventory:physicalinventory_list",  # bullet (PHY- freeze event orchestrating spine sheets)
        "Cycle Count Scheduling":          "inventory:countprogram_list",       # bullet (CTP- recurring cadence minting spine sheets)
        "Blind Counts":                    "scm:cyclecounttask_list",           # bullet (4.4 execution master owns blind counting)
        "Variance Analysis & Adjustments": "inventory:variance_report",         # bullet (computed page - no table of its own)
    },
    # 5.13 Inventory Forecasting & Planning. The FORECAST and the MATH are SCM 4.7's:
    # DemandForecast predicts, SeasonalityProfile carries the index curve, ReorderRule
    # computes safety stock / reorder point and is the only writer that may promote
    # them (L36 - point at it, never re-declare it), so Demand Forecasting maps straight
    # at the spine's list. What inventory adds is the DECISION layer: a seasonality-aware
    # stock target plan per SKU, and the review board over each rule's live-vs-computed
    # parameter gap with a tenant-admin apply into the spine's own writer.
    "5.13": {
        "Demand Forecasting":              "scm:demandforecast_list",        # bullet (4.7 forecast master owns prediction)
        "Reorder Point (ROP) Calculation": "inventory:planning_board",       # bullet (computed page over rules' live-vs-computed gap)
        "Safety Stock Calculation":        "inventory:planning_board",       # bullet (same board - computed SS column + gated apply)
        "Seasonality Planning":            "inventory:stocklevelplan_list",  # bullet (SLP- seasonal targets applying SCM index curves)
    },
    # 5.14 Barcode & RFID Integration. The IDENTIFIED THINGS are the spine's own masters -
    # scm.Item.sku, scm.Location.code and scm.LotSerial.number are already the codes a scanner
    # emits (L36 - resolve against them, never mint parallel identities). What inventory adds is
    # the DEVICE layer: BarcodeLabel [LBL-] renders real Code39/Code128/EAN-13/QR SVG payloads
    # for items/bins/pallet refs (python-barcode + qrcode, both pillow-free), ScanSession [SSN-]
    # records handheld/wedge scans through one shared resolver (unknowns recorded, never dropped,
    # single or pasted-batch mode), and RfidTag [TAG-] is the EPC registry (passive/active,
    # assign/retire/lost lifecycle) whose bulk-read stamps last-seen snapshots. Zero stock writes.
    "5.14": {
        "Label Generation":                 "inventory:barcodelabel_list",  # bullet (LBL- label register + SVG render/print)
        "Mobile/Handheld Scanner Integration": "inventory:scan_console",   # bullet (live resolver console recording SSN- events)
        "RFID Tag Management":              "inventory:rfidtag_list",       # bullet (TAG- EPC registry + lifecycle verbs)
        "Batch Scanning":                   "inventory:scan_console",       # bullet (?mode=batch paste-many on the same console)
    },
    # 5.12 Multi-Location Management. The SITE structure is 4.3's self-referential scm.Location
    # tree and per-location rules largely exist elsewhere (safety stock = scm.ReorderRule,
    # transfer lanes = 5.7 TransferRoute, pricing deliberately channel-scoped in 5.1 ItemPrice).
    # What nothing records is the ORG tier above sites - company > region > DC/store grouping -
    # so inventory adds LocationNetwork [LNW-] as a self-FK tree whose nodes attach spine
    # warehouses, plus a computed global-stock page rolling the ledger UP that tree.
    "5.12": {
        "Location Hierarchy Setup":   "inventory:locationnetwork_list",  # bullet (org-tier tree CRUD over the location spine)
        "Global Stock Visibility":    "inventory:global_stock",          # bullet (computed network rollup of the StockMove ledger)
        "Location-Specific Rules":    "scm:reorderrule_list",            # bullet (per-item x per-location safety stock lives on 4.3 ReorderRule)
    },
    # 5.9 Order Management & Fulfillment. The order DOCUMENT and its fulfilment lifecycle are
    # 4.5's scm.SalesOrder (credit checks, soft allocations, backorders) with 4.4 PickTask doing
    # the picking and 4.6 TMS owning carriers/shipments (L36 - point at them, never re-declare).
    # What nothing else records is Wave Planning: grouping orders into picker-efficient waves -
    # inventory adds FulfillmentWave [WAV-] + membership rows pointing AT spine orders, a
    # computed board, and zero SCM writes (release/close/cancel are wave-side bookkeeping only).
    "5.9": {
        "Sales Order Processing":   "scm:salesorder_list",   # bullet (4.5's order spine + full lifecycle)
        "Pick, Pack, Ship Workflow": "scm:picktask_list",    # bullet (4.4 guided picks + packing data; 4.6 dispatch)
        "Wave Planning":            "inventory:wave_board",  # bullet (computed wave board; wave CRUD linked from it)
        "Shipping Integration":     "scm:carrier_list",      # bullet (4.6 carrier master + rate cards; label APIs deferred)
    },
    # 5.10 Returns Management (RMA). The primary RMA document and financial/ledger postings
    # belong to SCM 4.10 (ReturnAuthorization, ReturnDisposition, refund settlement queue) per L36:
    # point RMA and Credit/Refund bullets at the spine. What 5.10 adds is the warehouse floor
    # receiving inspection layer (checklists, condition grading, restock eligibility) and the
    # automated disposition routing engine directing returned items to warehouse locations.
    "5.10": {
        "Return Merchandise Authorization": "scm:returnauthorization_list",        # bullet (4.10 spine master)
        "Return Inspection":                "inventory:returninspection_list",     # bullet (warehouse inspection records & checklists)
        "Disposition Routing":             "inventory:dispositionrule_list",       # bullet (routing rules + suggested destination bins)
        "Credit/Refund Processing":         "scm:refund_queue",                    # bullet (4.10 settlement queue into accounting)
    },
    # 5.16 Alerts & Notifications. Every bullet is a LENS over ONE engine-raised inbox
    # (the 5.7 board-lens pattern): low/out-of-stock evaluates the spine's own ReorderRules
    # against the StockMove ledger, overstock reads 5.5's BinCapacity envelopes, expiry reads
    # scm.LotSerial.expiry_date, and workflow triggers watch scm.PurchaseOrder pending
    # approval and overdue scm.Shipments - so the sub-module declares no second copy of any
    # threshold. AlertRule [ARL-] is the watch catalog, InventoryAlert [ALT-] the deduped
    # snapshot row, NotificationDelivery [NDL-] the append-only dispatch log (gateways
    # honestly deferred; the in-app inbox is the live surface).
    "5.16": {
        "Low Stock & Out-of-Stock Alerts": "inventory:alert_list?type=low_stock",       # bullet (inbox lens; out_of_stock shares it)
        "Overstock Alerts":                "inventory:alert_list?type=overstock",      # bullet (bin envelopes breached)
        "Expiry Alerts":                   "inventory:alert_list?type=expiry",         # bullet (lots inside their window)
        "Workflow Triggers":               "inventory:alert_list",                     # bullet (whole inbox - delayed shipments share the po_approval lens' type axis)
    },
    # 5.15 Quality Control (QC) & Inspection. The quality-ENGINEERING layer is SCM 4.9's
    # (InspectionPlan, QualityInspection, NonConformance - L36: point at it, never re-declare
    # it). What inventory adds is the warehouse-FLOOR gate around that spine: QcChecklist is
    # the mandatory pre-acceptance check set per product/vendor (the dock operator's tick-list,
    # not a metrology plan), QcRoutingRule decides whether an inbound receipt detours through
    # a QC zone before putaway, QuarantineOrder [QRD-] physically segregates suspect stock by
    # posting REAL transfer legs into 4.3's ledger (SCM's own NCR ruling names that move), and
    # DefectReport [DEF-] is the floor defect log with photo evidence whose write-off posts
    # the same negative-adjustment shape NCR scrap does.
    "5.15": {
        "QC Checklists":          "inventory:qcchecklist_list",      # bullet (per-product / per-vendor mandatory checks)
        "Inspection Routing":     "inventory:qcroutingrule_list",    # bullet (route via QC zone before main inventory)
        "Quarantine Management":  "inventory:quarantineorder_list",  # bullet (QRD- segregation orders with real legs)
        "Defect & Scrap Reporting": "inventory:defectreport_list",   # bullet (DEF- floor log + write-off posting)
    },
    # 5.17 Reporting & Analytics. All four bullets are LENSES over SCM 4.3's append-only
    # StockMove ledger — computed pages, no rival totals: the accounting-grade valuation stays
    # scm:valuation_report and the single-number KPI tiles stay 4.11. What 5.17 adds is the
    # DRILL-DOWN slice (per item x location, filtered windows) plus the IRS- point-in-time
    # freeze, so a month-end reader can prove what the live pages said.
    "5.17": {
        "Inventory Valuation Report": "inventory:report_valuation",  # bullet (per-spot costing-method value + grand total)
        "Stock Turnover Ratio":       "inventory:report_turnover",   # bullet (COGS / avg inventory value over ?days window)
        "Aging Analysis":             "inventory:report_aging",      # bullet (physical FIFO age buckets + slow/dead flags)
        "ABC Analysis":               "inventory:report_abc",        # bullet (consumption-value Pareto A/B/C + velocity overlay)
    },
    # 5.18 Accounting & Financial Integration. The ledger stays Module 2's (L29) and the
    # purchasing/sales documents stay 4.x's (L36); what this sub-module adds is the SYNC
    # ENGINE between them — the one capability nothing else provides. 4.18's AP/AR pages
    # are READ-ONLY registers over pointers that already exist; here the queues actually
    # DRAFT the accounting documents (bill from a received GRN at PO prices, invoice from
    # a delivered shipment's order lines), the JE automation turns posted stock events
    # into balanced posted JournalEntries (SCM deliberately posts none), and TaxRule is
    # product x geography → accounting.TaxCode (4.18's DutyTariff answers HS x origin
    # import duty — a different question).
    "5.18": {
        "Accounts Payable (AP) Integration":   "inventory:ap_sync",         # bullet (received-GRN queue → draft accounting.Bill + synced register)
        "Accounts Receivable (AR) Integration": "inventory:ar_sync",        # bullet (delivered-shipment queue → draft accounting.Invoice)
        "Journal Entry Automation":            "inventory:je_automation",   # bullet (pending adjustments + COGS batch runner over GLPostRule map)
        "Tax Management":                      "inventory:taxrule_list",    # bullet (product × geography → TaxCode catalog)
        "GL Posting Rules":                    "inventory:glpostrule_list", # extra (the account map; linked from JE Automation's header)
    },
    # 5.19 Third-Party Integrations & API. scm 4.19 owns the generic gateway/webhook tables and
    # inventory 5.18 owns the internal GL/JE automation; what this sub-module adds is the
    # commerce-stock layer around them: the external channel register (e-commerce platforms /
    # ERP suites / accounting software), SKU-to-channel listing maps, the append-only
    # stock-sync run log, and the INBOUND half of API Management (clients we issue keys to).
    # No transport exists yet — runs record themselves as `simulated`, credentials persist
    # only prefix + SHA-256 hash, and nothing ever dials base_url (SSRF-guarded for the
    # future pass).
    "5.19": {
        "E-commerce Integration":          "inventory:integrationchannel_list?kind=ecommerce",
        "ERP Integration":                 "inventory:integrationchannel_list?kind=erp",
        "Accounting Software Integration": "inventory:integrationchannel_list?kind=accounting",
        "API Management":                  "inventory:apiclient_list",
    },
    # 5.20 Units of Measure (UOM). The UOM MASTER is 4.3's scm.UOM (code/name/factor -
    # the overview's Catalog card links it); what its own docstring deferred is the full
    # N:N CONVERSION MATRIX - "1 Case = 12 Units, 1 Pallet = 40 Cases" - and that is
    # exactly what inventory adds here: UomConversion rules (item-pinned rows beating
    # tenant-wide defaults, most-specific-wins) plus a shared resolver that converts
    # quantities directly or through chained hops, surfaced on a read-only calculator.
    # Zero spine writes - converting units on paper moves no stock.
    "5.20": {
        "Units of Measure (UOM)": "inventory:uomconversion_list",  # bullet (the conversion matrix)
        "Conversion Calculator":  "inventory:uom_calculator",      # extra (live resolve + hop breakdown)
    },
    # --- Module 6 Procurement Management System -------------------------------------------------

    # 6.1 User Dashboard & Portal. The requisition/PO documents the portal reads and writes are
    # 4.1's `scm.PurchaseRequisition` / `scm.PurchaseOrder` (L36: extend the spine, never
    # re-declare it) — the Quick Requisition Entry bullet lands on the fast-track form that drafts
    # INTO that spine, and the activity feed is `core.AuditLog` filtered to procurement content
    # types, so no bullet needs a second copy of either table.
    "6.1": {
        "Personalized Overview":   "procurement:dashboard",       # bullet (the landing page itself)
        "Task & Alert Center":     "procurement:alert_list",      # bullet (the alert inbox + its acknowledge/resolve actions)
        "Quick Requisition Entry": "procurement:quickreq_create", # bullet (one-screen fast track drafting into scm.PurchaseRequisition)
        "Recent Activity Feed":    "procurement:activity_list",   # bullet (core.AuditLog scoped to procurement documents)
        "Self-Service Reporting":  "procurement:report_index",    # bullet (personal usage/spend report + own-requisitions CSV)
    },
    # 6.2 Requisition Management. The requisition DOCUMENTS stay 4.1's scm.PurchaseRequisition
    # (L36), so the Creation bullet maps to the spine's own full form (item descriptions,
    # quantities, required dates and account codes — exactly what the bullet names) rather than a
    # second copy of it; the other four bullets land on 6.2's management layer around that spine.
    "6.2": {
        "Requisition Creation":            "scm:requisition_create",           # bullet (4.1's full creation form on the spine)
        "Requisition Tracking":            "procurement:req_list",             # bullet (register + draft→approval→PO tracking detail)
        "Duplicate Requisition Check":     "procurement:req_list?dupes=1",     # bullet (register filtered to flagged rows; reasons on each detail)
        "Requisition Templates":           "procurement:template_list",        # bullet (recurring-order blueprints + apply-into-draft)
        "Requisition Cancellation/Amendment": "procurement:amendment_list",    # bullet (request → admin approve/reject workflow)
    },
    # 6.3 Approval Workflow Engine. The requisition DOCUMENT and its status machine stay
    # 4.1's scm.PurchaseRequisition (L36 - its own single-step approve remains); this layer
    # adds the multi-tier governance AROUND it: ApprovalRoutingRule resolves how many
    # sequential signatures spend needs (department/commodity/amount dimensions,
    # most-specific-wins, no match = ONE tier never zero), RequisitionApproval [RQA-] is the
    # append-only signature log whose final tier performs the spine's own transition under a
    # row lock, ApprovalDelegation is the dated DOA register stamped onto signatures made
    # under delegated authority, and EscalationPolicy + its Run engine raise 6.1
    # ProcurementAlerts for chains idle past their window.
    "6.3": {
        "Dynamic Routing Rules":         "procurement:routingrule_list",  # bullet (dept × commodity × amount band → tier count)
        "Delegation of Authority (DOA)": "procurement:delegation_list",   # bullet (dated grants; signatures credit via_delegation)
        "Approval History & Audit Trail": "procurement:approval_history",  # bullet (the RQA- signature register)
        "Escalation Management":         "procurement:escalation_queue",  # bullet (idle-chain board + idempotent Run)
        "Mobile Approval Interface":     "procurement:approval_mine",     # bullet (pocket triage surface with one-tap decisions)
    },
    # 6.4 Vendor Management. The vendor MASTER stays scm.SupplierProfile (L36 — 4.2 SRM owns
    # onboarding/qualification/tier and the risk assessments), so three of the five bullets are
    # mapped onto those existing pages rather than re-declared. This sub-module ADDS the pieces
    # scm never built: VendorPortalAccess [VPA-] — the login↔supplier binding behind the gated
    # vendor portal pages — VendorSuspension [VSU-], a request→decide→lift register around scm's
    # one-click suspended flag, and VendorInvoiceSubmission [VIS-], supplier-filed invoices that
    # procurement reviews WITHOUT any GL posting (the bill stays keyed in accounting AP).
    "6.4": {
        "Vendor Onboarding":                  "scm:supplierprofile_list",              # bullet (4.2's application + due-diligence process)
        "Vendor Portal":                      "procurement:vpa_list",                  # bullet (access console; gated home + invoice submit live behind it)
        "Vendor Classification & Segmentation": "scm:supplierprofile_list?tier=strategic",  # bullet (4.2's qualification tiers)
        "Vendor Risk Profiling":              "scm:riskassessment_list",               # bullet (4.2's risk register)
        "Vendor Blacklisting/Suspension":     "procurement:vsu_list",                  # bullet (VSU- register: request → decide → lift)
    },
    # 6.6 RFx Management (RFI, RFP, RFQ). One questionnaire event model drives all five bullets:
    # RfxEvent [RFX-] carries the builder (typed questions + weights, reordered in place), its
    # RfxResponses hold each supplier's answers/attachment in the central repository, weighted
    # scoring is derived on read (never stored), ?compare=1 deep-links the register to events
    # ready for side-by-side review (?query= nav convention), and is_template=True rows ARE the
    # template library cloned into real events via Use. Suppliers are core.Party roles and the
    # sourcing link is an optional scm.PurchaseRequisition FK (L36) — no second vendor master.
    "6.6": {
        "Questionnaire Builder":      "procurement:rfx_list",           # bullet (register + inline question formset + reorder)
        "Response Collection":        "procurement:rfx_response_list",  # bullet (central repository of answers + attachments)
        "Side-by-Side Comparison":    "procurement:rfx_list?compare=1", # bullet (deep-link to events with 2+ submissions)
        "Scoring & Weighting System": "procurement:rfx_scoring",        # bullet (weighted leaderboard across events)
        "RFx Template Library":       "procurement:rfx_library",        # bullet (is_template blueprints + one-click clone)
    },
    # 6.7 E-Auction Management. Eauction [EAUC-] is the reverse-auction event: the setup form IS
    # the Auction Setup & Configuration bullet (start/reserve price, per-supplier min decrement,
    # anti-snipe extension trio), EaucBid [EBID-] is the append-only lowering-bid log whose
    # write-time rule engine executes Bid Extension & Rule Enforcement (window open, invitee
    # only, own-pace undercut, auto close-extension capped), "live" is DERIVED from the window
    # (never a stored status - one writer per field), suppliers are core.Party roles and the
    # sourcing link is an optional scm.PurchaseRequisition FK (L36). Rankings/savings are
    # derived from the log at read time; the award is recorded once, leader-only, from closed.
    "6.7": {
        "Auction Setup & Configuration":   "procurement:eauc_list",          # bullet (register + setup form with pricing ladder and rules)
        "Live Bidding Interface":          "procurement:eauc_floor",         # bullet (live floor: HTMX-polled boards + lowering-bid screen)
        "Bid Extension & Rule Enforcement": "procurement:eauc_rules",        # bullet (house-rules reference + per-auction extension usage)
        "Auction Monitoring Console":      "procurement:eauc_list?state=live", # bullet (?query= deep-link to open windows; console per row)
        "Post-Auction Results":            "procurement:eauc_list?state=closed", # bullet (?query= deep-link to finished auctions; results + award per row)
    },
    # 6.5 Sourcing & Tendering. The competitive-strategic layer above scm's operational RFQ
    # (L36): SourcingEvent [SEV-] owns the event setup/timeline/rules with an optional
    # traceability FK to the triggering requisition, EventCriterion is its evaluation matrix,
    # SourcingBid [BID-] carries whole-package supplier proposals whose award state (won/lost)
    # IS the award decision, and BidScore records matrix scores. The matrix itself lives on
    # each closed event's page and bid detail; the board and analytics pages are COMPUTED
    # (nothing stored to drift).
    "6.5": {
        "Event Creation & Scheduling": "procurement:event_list",        # bullet (register + header/criteria form + open/close verbs)
        "Bid Submission Portal":       "procurement:bid_list",          # bullet (bid register; staff-captured this pass, gated portal is 6.4's follow-up)
        "Bid Evaluation Matrix":       "procurement:event_list?status=closed",  # bullet (deep-link to events in evaluation)
        "Award Recommendation":        "procurement:award_board",       # bullet (computed scenarios: score × compliance, one-click admin award)
        "Sourcing Analytics":          "procurement:sourcing_analytics",  # bullet (savings vs budget, participation, cycle time)
    },
    # 6.8 Contract Management. The AGREEMENT stays scm.SupplierContract (L36 - 4.2/4.12 own
    # the spine and its activate/renew/terminate verbs); 6.8 adds the CLM surface around it:
    # ContractClause is the pre-approved authoring library selected onto agreements via
    # ContractClauseLink, ContractSigner carries per-signer bearer tokens for the PUBLIC sign
    # page (crm 1.9's exact token flow; completion derived, never stored back), ContractAmendment
    # [CAM-] is the gated change workflow that writes header terms only on approve under lock,
    # and ContractMilestone [CMI-] tracks one-shot deliverables/penalties/payments - distinct
    # from 4.12's recurring ComplianceRequirement register. The renewal board + Run are COMPUTED
    # over the spine's per-contract notice windows and raise 6.1 ProcurementAlerts idempotently.
    "6.8": {
        "Contract Authoring & Templating":   "procurement:clause_list",
        "E-Signature Integration":           "procurement:contract_list",
        "Renewal & Expiration Alerts":       "procurement:renewals_board",
        "Contract Amendment Tracking":       "procurement:camendment_list",
        "Obligation & Milestone Management": "procurement:milestone_list",
    },
    # 6.9 Catalog Management. The governed buy-side layer OVER 4.2's simple supplier price
    # lists (L36 - scm.SupplierCatalog/SupplierCatalogItem are NOT re-declared): CatalogItem
    # [PCI-] is the approval-gated catalog line (internal scm.Item FK or free-text supplier
    # product), CatalogPriceTier is the volume/contract effective-dated break whose own
    # propose->approve lifecycle IS the price-change path, PunchOutEndpoint [POE-] holds the
    # cXML/OCI/manual-link connection config with a WRITE-ONLY secret (live handshake deferred
    # behind the CRM-webhooks SSRF-guard precedent), and CatalogUploadBatch [CUB-] is the
    # supplier-hosted file intake whose validate pass stages DRAFT items for review.
    "6.9": {
        "Catalog Item Creation":         "procurement:catalog_item_list",
        "Pricing & Tier Management":     "procurement:catalog_tier_list",
        "Catalog Approval Workflow":     "procurement:catalog_item_list?status=pending_approval",
        "Punch-out Catalog Integration": "procurement:punchout_endpoint_list",
        "Supplier Catalog Hosting":      "procurement:catalog_upload_list",
    },
    # 6.10 Purchase Order (PO) Management. The spine (scm.PurchaseOrder, L28) already owns the
    # order lifecycle, so this dict maps MOSTLY to existing pages: dispatch logging is inventory
    # 5.3's PurchaseOrderDispatch register (first dispatch flips the order to `sent`), and
    # cancel/close verbs live on the order detail page (admin-gated, reason-required). The two
    # NEW pages: requisition->PO generation (before this, an approved PR became an order only
    # through RFQ award) and the change-order workflow (file -> admin decide -> atomic apply
    # under a row lock, mirroring 6.2's amendments for dispatched commitments), plus the
    # computed per-line delivery board (received quantities derived from GRNs, never stored).
    "6.10": {
        "PO Generation":                  "procurement:po_generation",
        "PO Dispatch & Acknowledgment":   "inventory:dispatch_list",
        "PO Change Order Management":     "procurement:poc_list",
        "PO Cancellation & Close-out":    "scm:purchaseorder_list",
        "PO Line Item Tracking":          "procurement:po_line_tracking",
    },
    # 6.11 Order Fulfillment & Tracking. Three tables + two COMPUTED boards. The ASN [ASN-]
    # (+ AsnLine) is the supplier's declaration of what is on the truck, DeliverySchedule [DSC-]
    # is the split-delivery instalment ladder under a PO line, and Backorder [BKO-] is the
    # recorded shortfall with its revised promise. "Real-time Freight Tracking" is deliberately
    # a BOARD over those ASNs joined to scm.Shipment rather than a new tracking table: SCM 4.6
    # (scm.Shipment + scm.TrackingEvent) owns freight milestones, ETA and last-known-location
    # (L36), and a second log inside procurement would give the buyer two ETAs that disagree.
    # "Delivery Confirmation" is likewise the arrivals QUEUE over the same rows - its inline
    # confirm form posts to the ASN's own asn_confirm_delivery verb, so there is exactly one
    # place that stamps the POD block and keeps the double-submit guard.
    "6.11": {
        "Advanced Shipping Notice (ASN)": "procurement:asn_list",
        "Real-time Freight Tracking":     "procurement:inbound_tracking",
        "Delivery Confirmation":          "procurement:delivery_confirmation",
        "Backorder Management":           "procurement:backorder_list",
        "Split Delivery Management":      "procurement:deliveryschedule_list",
    },
    # 6.12 Goods Receipt & Inspection. SIX of these ten bullets map to pages that already exist,
    # and that is the point (L36): quality checklists, the quarantine hold, lot/serial capture and
    # barcode labels are inventory 5.14/5.15 and scm 4.3, and inventory posting is scm 4.1's
    # `_post_grn_receipt`. A second quality register, a second quarantine, a second lot table or a
    # second barcode label inside procurement would give one workspace two answers to the same
    # question - which of the two is the stock actually in? So 6.12 adds only what was genuinely
    # missing: the ADVISORY tolerance band (ReceiptTolerancePolicy - it colours the console and
    # drives the exceptions board; it never blocks scm:goodsreceipt_receive), the typed
    # discrepancy claim [RDS-] with evidence and escalation pointers, and ReturnToVendor [RTV-],
    # which the repo really did lack (scm.ReturnAuthorization is the CUSTOMER RMA). "GRN Creation"
    # is the receiving console: it books a DRAFT scm.GoodsReceiptNote from an ASN declaration -
    # the 6.1 quick-requisition precedent - while the stock effect stays on SCM's admin-gated
    # receive verb. An RTV posts NO StockMove and NO JournalEntry: `_post_grn_receipt` only ever
    # moved the ACCEPTED quantity, so a quantity rejected at the dock never entered stock, and
    # accounting owns the ledger (L29) - `credit_note_ref` is a reference, not a posting.
    "6.12": {
        "Goods Receipt Note (GRN) Creation": "procurement:receiving_console",
        "Receipt Tolerances":                "procurement:tolerancepolicy_list",
        "Quality Inspection Checklists":     "inventory:qcchecklist_list",
        "Quarantine & Inspection Hold":      "inventory:quarantineorder_list",
        "Lot, Batch & Serial Capture":       "scm:lotserial_list",
        "Discrepancy Reporting":             "procurement:discrepancy_list",
        "Return to Vendor (RTV) Processing": "procurement:rtv_list",
        "Item Tagging & Barcoding":          "inventory:barcodelabel_list",
        "Inventory Posting":                 "scm:goodsreceipt_list?status=received",
        "Receipt Reversal & Audit Trail":    "procurement:receipt_audit",
    },
    # 6.13 maps all five of its NavERP.md bullets, and deliberately no more. The register pages
    # every bullet here runs on are STAFF-reachable: only the two write-only verbs that need a
    # tenant admin (``supplierinvoice_override``, ``supplierinvoice_reverse``) are left out, and
    # both are reached from the invoice detail page they act on. "Early Payment Discount Tracking"
    # has no page of its own — it is a computed panel, so it deep-links the dashboard card that
    # IS that panel (``#discount``, anchored with scroll-margin-top in the template).
    "6.13": {
        "Invoice Capture (OCR)":               "procurement:supplierinvoice_capture",
        "Three-Way Matching":                  "procurement:invoice_match_board",
        "Dispute Resolution Workflow":         "procurement:invoicedispute_list",
        "Payment Schedule/Terms Management":   "procurement:paymentschedule_list",
        "Early Payment Discount Tracking":     "procurement:invoicevoucher_dashboard#discount",
    },
    "6.14": {
        "Spend Dashboards":                    "procurement:spend_dashboard",
        # The builder is GUIDED, not drag-and-drop: measure, dimensions, window and Top-N are
        # chosen from dropdowns. The bullet's wording is aspirational; the label a user clicks
        # must describe the page they actually land on.
        "Custom Report Builder":               "procurement:spendreport_list",
        "Category Spend Analysis":             "procurement:category_spend",
        "Maverick Spend Tracking":             "procurement:maverick_dashboard",
        # CSV download today. There is no BI/PowerBI connector anywhere in this sub-module, and
        # the page says so verbatim rather than letting the sidebar imply one.
        "Data Export & Visualization":         "procurement:spend_export",
    },
    # 6.15 maps all five of its NavERP.md bullets, and deliberately no more. The budget itself
    # stays in accounting (L29 — link out, never restate): this sub-module adds the mapping that
    # points departments/projects at a budget and three pages DERIVED at view time — no
    # encumbrance table, no stored balance. "Budget Availability Check" is advisory (the same
    # posture as scm 4.1's budget_check(): no lock, two checks at once see the same figure), and
    # "Forecasting & Projection" is arithmetic only — committed open POs and a run rate carried
    # forward — with no label on the page claiming a predictive model.
    "6.15": {
        "Budget Allocation & Mapping":         "procurement:budgetmapping_list",
        "Budget Availability Check":           "procurement:budget_availability",
        "Commitment Accounting":               "procurement:commitment_register",
        "Variance Analysis":                   "procurement:budget_variance",
        "Forecasting & Projection":            "procurement:costforecast_list",
    },
    # 6.16 maps all five of its NavERP.md bullets and deliberately no more. "Scorecard
    # Generation" points at the EVALUATION REGISTER rather than a generate page, because
    # generating is a POST verb on one scorecard, not a page you can navigate to - the register
    # is where you pick the period and press it. The three boards share one key: "Benchmarking &
    # Trending" lands on the benchmark board, which carries the links across to the trend and
    # perception-gap boards, so the sidebar names the bullet rather than listing three views of
    # one idea.
    "6.16": {
        "KPI Definition & Setup":              "procurement:supplierkpi_list",
        "Scorecard Generation":                "procurement:supplierevaluation_list",
        "360-Degree Feedback Collection":      "procurement:supplierfeedback_list",
        "Performance Improvement Plans (PIP)": "procurement:improvementplan_list",
        "Benchmarking & Trending":             "procurement:supplier_benchmark_board",
    },
    # NO sidebar key for `SupplierKpiScore`, whose register is reached from the evaluation it
    # belongs to (a score line is a child of a period document, the `SpendReportSnapshot` rule),
    # nor for the trend and perception-gap boards, which are two more views of the benchmarking
    # bullet above and are linked from the board that IS that bullet.
    # 6.18 is an INTEGRATION sub-module: it owns three tables and points the other two bullets at
    # aggregates over rows `scm`/`inventory` own (L36). "Stock Level Visibility",
    # "Warehouse Location Mapping" and "Cycle Count Integration" are DERIVED read-only pages with
    # no model behind them — storing any of those figures would be a second source of truth for
    # on-hand. Nothing here re-declares Item/Location/StockMove/LotSerial/ReorderRule, and
    # "Goods Issue/Return to Stock" posts by minting a DRAFT `scm.StockAdjustment` rather than
    # writing a StockMove, so stock still changes in exactly one place.
    # 6.17 Risk & Compliance Management — five bullets, five DISTINCT destinations (L30: sibling
    # bullets sharing one URL is the defect a route-reverses check cannot see).
    #
    # Two boundaries worth stating, because both look like duplication and are not:
    #   * "Policy Management & Acknowledgment" points at 6.17's ACKNOWLEDGEMENT register, not at
    #     6.19's policy library. 6.19 owns `ProcurementPolicy` and its authoring; 6.17 owns the
    #     sign-off ledger over it (contract §6a). 6.17 links TO `ppolicy_detail` (eight times);
    #     the return link from 6.19's policy detail is 6.19's to add and is not built, so the
    #     traversal is one-way today.
    #   * "Audit Trail & Logging" is deliberately the audit-trail REGISTER, not the seal list.
    #     The register is the page an auditor actually wants; the hash-chain seal is the evidence
    #     behind it and is reached from there. The page states plainly that the trail is
    #     tamper-EVIDENT, not tamper-proof — `core.AuditLog` has no immutability guarantee, and a
    #     control people wrongly believe in is worse than none.
    "6.17": {
        "Regulatory Compliance Checks":        "procurement:screening_list",
        "Supplier Financial Risk Monitoring":  "procurement:risksignal_list",
        "Audit Trail & Logging":               "procurement:audit_trail",
        "Fraud Detection Rules":               "procurement:fraudalert_list",
        "Policy Management & Acknowledgment":  "procurement:policy_list",
    },
    "6.18": {
        "Stock Level Visibility":              "procurement:stock_position",
        "Reorder Point Automation":            "procurement:replenishmentrun_list",
        "Goods Issue/Return to Stock":         "procurement:materialissue_list",
        "Warehouse Location Mapping":          "procurement:receipt_bin_map",
        "Cycle Count Integration":             "procurement:count_accuracy",
    },
    # NO sidebar key for `ReplenishmentPolicy`: it is configuration behind an analysis page,
    # reached from the run register (the `ReceiptTolerancePolicy` / `SpendClassificationRule` /
    # `ReorderRule` precedent above). This dict maps NavERP.md feature bullets to pages, and the
    # policy register is not a bullet — it is how the "Reorder Point Automation" bullet is tuned.
    "6.19": {
        "Central Document Repository":         "procurement:pdocument_list",
        "Version Control":                     "procurement:pdocrevision_list",
        "Procurement Policy Library":          "procurement:ppolicy_list",
        "Best Practices & Templates":          "procurement:knowledgeresource_list",
        # The search bullet is not a page of its own - full-text search IS the register's filter
        # card, which searches title, tags and the text extracted from each document's current
        # approved revision. The fragment scrolls to it (`_safe_reverse` supports `url#frag`; the
        # 6.13 `#discount` precedent), so the register's filter card carries `id="search"`.
        "Full-Text Search & Indexing":         "procurement:pdocument_list#search",
    },
    # ----- Module 7: Project Management -----
    "7.1": {
        "Project Request & Intake":              "projects:prq_list",
        # The business case lives ON the request (cost/benefit, risk-adjusted ROI, the go/no-go
        # decision verbs), so this bullet is the same register filtered to the gate where those
        # numbers are actually being weighed - the 2.15 `?category=` precedent.
        # `?status=submitted`, NOT `assessment`: no verb or form can put a request into
        # `screening`/`assessment` (only the seeder does), so the assessment filter landed on an
        # empty register on a real workspace. `submitted` is the reachable state where a business
        # case is waiting to be weighed.
        "Business Case & Feasibility":           "projects:prq_list?status=submitted",
        "Project Charter Authoring":             "projects:prj_list",
        "Stakeholder Identification & Analysis": "projects:pst_list",
        "Project Kickoff & Launch":              "projects:pko_list",
    },
    # ----- 7.2 Project Planning & Scheduling -----
    "7.2": {
        "Work Breakdown Structure (WBS)":        "projects:tsk_tree",
        # NavERP.md bullet order: Task Sequencing precedes Duration & Effort Estimation. The
        # estimation bullet lands on the task register filtered to work packages — the
        # rows that actually carry planned dates, effort and an estimation method (7.1's
        # `?query=` precedent: a bullet may map to a lens on a register, not a new page).
        "Task Sequencing & Dependency Mapping":  "projects:dep_list",
        "Duration & Effort Estimation":          "projects:tsk_list?node_type=work_package",
        "Milestone & Phase-Gate Definition":     "projects:mst_list",
        "Schedule Baseline & Version Control":   "projects:bsl_list",
        # Extra live leaf: the flat register behind the WBS tree (labels that don't match a
        # NavERP.md bullet are appended to the sub-module by the parser).
        "Task Register":                         "projects:tsk_list",
    },
    # ----- 7.3 Resource Management -----
    "7.3": {
        "Resource Pool & Skills Inventory":      "projects:rsp_list",
        # The leveling bullet lands on the computed capacity board — bookings vs capacity with
        # over-allocation alerts and the manual-rebalance lens (7.2's lens-on-a-register
        # precedent; the smoothing engine is deliberately not built).
        "Resource Allocation & Leveling":        "projects:capacity_demand",
        "Team Assembly & Role Assignment":       "projects:ral_list",
        # The forecasting bullet is the demand section of the same board (`#demand` fragment —
        # the 6.13 `#search` precedent; `_safe_reverse` supports `url#frag`).
        "Resource Forecasting & Demand Planning": "projects:capacity_demand#demand",
        "Time Tracking & Timesheets":            "projects:rte_list",
        # Extra live leaf: the approval queue is the register's `?status=submitted` lens.
        "Time Approvals":                        "projects:rte_list?status=submitted",
    },
    # ----- 7.4 Cost & Budget Management -----
    "7.4": {
        "Budget Planning & Estimation":         "projects:pbl_list",
        "Cost Baseline & Control Accounts":     "projects:cca_list",
        "Expense Tracking & Commitments":       "projects:pex_list",
        # Forecasting & EAC is a lens on the same register as bullet 2 on purpose — the EVM
        # columns (CPI/SPI/EAC/ETC/TCPI/VAC) are control-account columns, so the CA register and
        # detail are where they render (7.2's lens-on-a-register precedent).
        "Forecasting & EAC":                    "projects:cca_list",
        "Change Control & Budget Revisions":    "projects:bvr_list",
        # Extra live leaf: the flat register behind the revisions (7.2's "Task Register" precedent).
        "Budget Register":                      "projects:pbl_list",
    },
    # ----- 7.5 Risk & Issue Management -----
    # Two of the five bullets map to COMPUTED pages rather than registers, and deliberately so:
    # the probability/impact matrix, the EMV table and the Monte Carlo are *computations over* the
    # register, and so are the top-risk board, the exposure burn-down and the review queue. 7.3's
    # `capacity_demand` board is the precedent — a computed page, not a model. Neither stores
    # anything: a saved simulation goes stale the instant a register row changes, so the run is
    # seeded and reproducible from `?seed=` instead.
    "7.5": {
        "Risk Identification & Register":        "projects:rsk_list",
        # The matrix + EMV + seeded Monte Carlo, all computed over the register (no stored table).
        "Qualitative & Quantitative Analysis":   "projects:risk_analysis",
        # The response ACTIONS are their own register; the strategy column also renders on the
        # risk register, but "action owners and triggers" is what the action rows carry.
        "Risk Response Planning":                "projects:rra_list",
        "Issue Logging & Escalation":            "projects:iss_list",
        # Top-risk board + exposure burn-down + review queue + lessons lens — computed over the
        # same register, no snapshot table.
        "Risk Monitoring & Reporting":           "projects:risk_monitoring",
        # Extra live leaf: the escalation queue is the issue log's `?escalated=1` lens.
        "Issue Escalation Queue":                "projects:iss_list?escalated=1",
    },
    # ----- 7.6 Quality Management -----
    # Bullet 2 (QA) deep-links the review register's `?kind=assurance` lens and bullet 4 (continuous
    # improvement) is the COMPUTED improvement board — the kaizen/retro rows, the computed maturity
    # score, the defect trend and the lessons lens, no stored maturity table (the 7.5 monitoring
    # precedent). Bullet 5 is the COMPUTED acceptance board over the WBS deliverable tree; the
    # acceptance DECISION itself lives on the inspection row (qci_accept), so the board's queue
    # hosts the action. The two extra live leaves are the full review register and the punch list.
    "7.6": {
        "Quality Planning & Standards":          "projects:qpl_list",
        # The methodology/compliance/gate half of the review register — the assurance lens.
        "Quality Assurance (QA)":                "projects:qrv_list?kind=assurance",
        "Quality Control (QC) & Inspections":    "projects:qci_list",
        # Kaizen/retrospective rows + computed maturity + defect trend + lessons lens.
        "Continuous Improvement":                "projects:quality_improvement",
        "Deliverable Acceptance & Sign-off":     "projects:quality_acceptance",
        # Extra live leaves: the full register (both review kinds) and the defect punch list.
        "Quality Review Register":               "projects:qrv_list",
        "Defect & Punch List":                   "projects:qdf_list",
    },
    # ----- 7.7 Scope & Requirements Management -----
    # Two of the five bullets are LENSES rather than pages, and deliberately so. Elicitation has no
    # register of its own: the technique and the party a requirement came from are columns ON the
    # requirement, so that bullet deep-links the register (7.1's business-case precedent). And
    # documentation/traceability is the COMPUTED matrix — a stored traceability table goes stale the
    # instant somebody links a requirement, so the matrix is a view over the register's `wbs_node`
    # links and the verification log (7.3's `capacity_demand` precedent). The three registers that
    # do exist — the boundary/assumption/constraint registry, the CCB change register and the
    # deliverable acceptance log — are bullets 3, 4 and 5.
    "7.7": {
        "Requirements Elicitation":              "projects:req_list",
        # The requirement × work-package traceability matrix plus the coverage gaps and the scope
        # creep board — all computed over the registers, nothing stored.
        "Requirements Documentation & Traceability": "projects:scope_matrix",
        "Scope Definition & Boundaries":         "projects:sci_list",
        "Change Request Management":             "projects:scr_list",
        "Scope Verification & Control":          "projects:svr_list",
        # Extra live leaf: the requirements awaiting a decision are the register's
        # `?status=submitted` lens (7.2's "Task Register" / 7.5's escalation-queue precedent).
        "Requirement Approval Queue":            "projects:req_list?status=submitted",
    },
    # 7.8 Task & Work Management. The five bullets map: creation/assignment is 7.2's task register
    # EXTENDED in place with the execution fields (the documented hand-off — there is no second
    # task table); priority/urgency is the COMPUTED MoSCoW + Eisenhower lens; the board is the
    # COMPUTED kanban page; the gantt is the COMPUTED timeline — all three derived on read, none
    # is a table (7.5's boards ruling). Dependencies/blocking: bullet 5's LINKS half is 7.2's
    # TaskDependency register (the L31 boundary — 7.8 owns only the blocking STATE, reached from
    # the task-detail panels); the checklist register is a real 7.8 register and takes the extra
    # live leaf. Both deliberate register mappings are per the pinned sidebar map.
    "7.8": {
        "Task Creation & Assignment":            "projects:tsk_list",
        "Priority & Urgency Scoring":            "projects:task_priority",
        "Kanban & Scrum Boards":                 "projects:task_board",
        "Gantt Charts & Timeline Views":         "projects:gantt_timeline",
        "Task Dependencies & Blocking":          "projects:dep_list",
        # Extra live leaf: the per-task tick items are 7.8's own second register.
        "Task Checklist Register":               "projects:tcl_list",
    },
    "7.9": {
        "Team Messaging & Channels":             "projects:chn_list",
        # Bullet 2 maps to the SHARE register, not a document repository: the file store, the
        # folders and the VERSION HISTORY are 7.10 Document & Knowledge Management's. What 7.9
        # owns — and what this page shows — is the share itself: the access level, the optional
        # recipient and the single-editor claim that stands in for real-time co-editing.
        "Document Sharing & Co-Editing":         "projects:dsh_list",
        "Meeting Management":                    "projects:mtg_list",
        # Bullet 4 maps to the notification ROWS, not a rules engine: the customizable triggers,
        # the reminders and the escalation-on-timeout belong to 7.17 Workflow & Automation
        # ("Notification & Reminder Rules"). This page is the delivery half — one row per
        # recipient, with read state.
        "Notifications & Alerts":                "projects:ntf_list",
        # Bullet 5 is the one COMPUTED page of the five: it merges the four registers above with
        # the tenant's audit trail into one reverse-chronological stream, and holds no table.
        "Activity Streams & Feeds":              "projects:activity_feed",
        # Extra live leaf: bullet 1 has two halves, and the message register is the second — the
        # searchable cross-channel view of the conversation.
        "Message Register":                      "projects:msg_list",
    },
    "7.10": {
        # The folder tree is bullet 1's other half — the hierarchy the NavERP bullet mandates and
        # 7.9's own sidebar comment assigned here ("the file store, the folders and the VERSION
        # HISTORY are 7.10's"). It takes the extra live leaf, the 7.8/7.9 idiom.
        "Document Repository & Folders":         "projects:pdm_list",
        "Folder Tree":                           "projects:pfd_list",
        # Bullet 2 maps to the standards library: FILE-BACKED standards only. A written standard
        # that is prose lives in the knowledge register as kind="template"/"standard" (Ruling 4) —
        # deliberately two lenses, not two near-duplicate tables.
        "Document Templates & Standards":        "projects:dtm_list",
        # Bullet 3 maps to the revision LOG: the immutable chain itself is reached from each
        # document's detail page (upload/approve/restore are its verbs), and this register is the
        # cross-document history view. It is NOT a diff — redlining is 13.2's.
        "Version Control & Check-in/Out":        "projects:pdv_list",
        # Bullet 4 maps to the insight library; the full-text page over it is a lens
        # (knowledge/search/) linked from the register, not a bullet of its own.
        "Knowledge Base & Lessons Learned":      "projects:kne_list",
        # Bullet 5 is the one COMPUTED page of the five: the retention & archiving board, with the
        # idempotent reminder Run. 7.10 deletes nothing on a schedule — enforcement is 13.9/13.14's.
        "Document Retention & Archiving":        "projects:doc_retention",
    },
    "7.11": {
        "Timesheet Entry & Submission":          "projects:rte_list",
        "Approval Workflows":                    "projects:rte_list?status=submitted",
        "Billable vs. Non-Billable Hours":       "projects:utilization_dashboard#billing",
        "Overtime & Leave Integration":          "projects:time_calendar",
        "Time Reporting & Utilization":          "projects:utilization_dashboard",
        # Extra live leaves:
        "Activity Codes":                        "projects:tac_list",
        "Overtime Records":                      "projects:pot_list",
        "Overtime Rules":                        "projects:otr_list",
    },
    "7.12": {
        "Portfolio Dashboard & Heat Maps":       "projects:pfm_dashboard",
        "Program Dependency Mapping":            "projects:pdep_list",
        "Strategic Alignment & Scoring":         "projects:pin_list",
        "Capacity & Pipeline Planning":          "projects:pfm_dashboard#pipeline",
        "Portfolio Reporting & Governance":      "projects:prt_list",
        # Extra live leaves:
        "Portfolios":                            "projects:prt_list",
        "Programs":                              "projects:pgm_list",
        "Investments & Scoring":                 "projects:pin_list",
        "Program Dependencies":                  "projects:pdep_list",
    },
    "7.13": {
        "Sprint Planning & Backlog Grooming":    "projects:sprint_backlog",
        "Sprint Execution & Daily Standups":     "projects:sprint_execution",
        "Release & Version Planning":            "projects:rel_list",
        "Epic & Feature Management":             "projects:epc_list",
        "Retrospectives & Team Health":          "projects:ret_list",
        # Extra live leaves:
        "Sprint Register":                       "projects:spt_list",
        "Impediment Register":                   "projects:imp_list",
        "Velocity & Health":                     "projects:velocity_report",
        "Release Roadmap":                       "projects:release_roadmap",
    },
    "7.14": {
        "Client Portal & Visibility":            "projects:cpa_list",
        "Client Feedback & Approvals":           "projects:cfb_list",
        "Contract & SOW Management":             "projects:sow_list",
        "External Vendor Coordination":          "projects:vhd_list",
        "Billing & Invoicing to Clients":        "projects:pci_list",
        # Extra live leaves:
        "Statement of Work Register":            "projects:sow_list",
        "Vendor Coordination":                   "projects:vhd_list",
        "Client Billing & Invoices":             "projects:pci_list",
    },
    "7.15": {
        "Project Accounting & Cost Centers": "projects:prs_list",
        "Invoice Generation & Delivery":     "projects:pbr_list",
        "Payment Tracking & Reconciliation": "projects:ppr_list",
        "Budget vs. Actual Analysis":        "projects:financial_variance",
        "Multi-Currency & Tax Handling":     "projects:rtc_list",
        # Extra live leaves:
        "Rate Card Register":                "projects:rtc_list",
        "Billing Runs":                      "projects:pbr_list",
        "Revenue Schedules":                 "projects:prs_list",
        "Collections & Payment Records":     "projects:ppr_list",
        "Project P&L":                       "projects:financial_pnl",
        "A/R Aging Dashboard":               "projects:ar_aging",
        "Cash Flow Forecast":                "projects:cash_flow_forecast",
    },
    "7.16": {
        "Standard Project Reports":              "projects:report_library",
        "Custom Report Builder":                 "projects:rep_list",
        "Real-Time Dashboards & Widgets":        "projects:pdb_home",
        "Executive & Steering Committee Packs":  "projects:exec_pack",
        "Data Export & API Connectivity":        "projects:run_list",
        # Extra live leaves: a run is minted from a report page and a tile renders only inside its
        # board, so neither gets a register of its own here — this dict maps bullets to pages.
        "Reporting & BI Home":                   "projects:rbi_home",
        "Saved Reports":                         "projects:rep_list",
        "Standard Report Runner":                "projects:report_standard?type=status_report",
        "Report Runs (frozen)":                  "projects:run_list",
        "Dashboards":                            "projects:pdb_list",
        "Portfolio Heat Map":                    "projects:pfm_dashboard",
    },
    "7.17": {
        "Visual Workflow Designer":          "projects:pwf_list",
        "Approval Automation":               "projects:par_list",
        "Notification & Reminder Rules":     "projects:pwf_list",
        "Recurring Task Automation":         "projects:rts_list",
        "Integration Automation (iPaaS)":    "projects:pwh_list",
        # Extra live leaves:
        "Automation Cockpit":                "projects:automation_overview",
        "Approval Inbox":                    "projects:approval_inbox",
        "Recurrence Calendar":               "projects:recurrence_calendar",
        "Webhook Diagnostics":               "projects:webhook_diagnostics",
        "Workflow Rules":                    "projects:pwf_list",
        "Approval Gates":                    "projects:par_list",
        "Recurring Schedules":               "projects:rts_list",
        "Webhook Endpoints":                 "projects:pwh_list",
        "Webhook Deliveries":                "projects:pwh_delivery_list",
    },
    # 7.18 — the five domain leaves are five category-scoped routes onto the ONE project-scoped
    # connector register (`ProjectIntegrationConnector`), not five separate registries. The
    # neighbouring integration registers are owned elsewhere and are deliberately not merged (L36):
    # scm 4.19 `IntegrationEndpoint` (supply-chain EDI/IoT/3PL, CNX-), inventory 5.19
    # `IntegrationChannel` (commerce stock, INT-), accounting 2.15 `IntegrationConfig` (finance).
    # 7.18 performs no outbound HTTP and writes no accounting row.
    "7.18": {
        "ERP & Financial System Sync":       "projects:ixc_erp_list",
        "CRM Integration":                   "projects:ixc_crm_list",
        "HR & Talent Systems":               "projects:ixc_hris_list",
        "Development & DevOps Tools":        "projects:ixc_devops_list",
        "File Storage & Collaboration":      "projects:ixc_storage_list",
        # Extra live leaves:
        "Integration Hub":                   "projects:integration_hub",
        "Sync Monitor":                      "projects:sync_monitor",
        "Connector Register":                "projects:ixc_list",
        "Field Mappings":                    "projects:ixm_list",
        "Sync Jobs":                         "projects:syj_list",
        "Sync Runs":                         "projects:syr_list",
    },
    # ----- 7.19 Master Data & Configuration -----
    "7.19": {
        "Project Templates & Methodologies": "projects:ptm_list",
        "Custom Fields & Forms":             "projects:pcf_list",
        "Organization Hierarchy & Teams":    "projects:pte_list",
        "Localization & Multi-Language":     "projects:pls_list",
        # Extra live leaves:
        "Configuration Hub":                 "projects:configuration_hub",
    },




    "8.1": {
        "Lead Capture & Ingestion": "crm:formsubmission_list",
        "Lead Scoring & Grading": "sales:lead_score_event_list",
        "Lead Qualification & Routing": "sales:lead_qualification_list",
        "Lead Nurturing & Drip Campaigns": "sales:lead_nurture_enrollment_list",
        "Lead Conversion & Handoff": "sales:lead_overview#handoff",
        "Lead Operations Board": "sales:lead_overview",
        "Score Events": "sales:lead_score_event_list",
        "Qualification Assessments": "sales:lead_qualification_list",
        "Routing Rules": "sales:lead_routing_rule_list",
        "Nurture Enrollments": "sales:lead_nurture_enrollment_list",
    },
    "8.2": {
        "Opportunity Creation & Staging": "sales:opportunity_pipeline_list",
        "Pipeline Visibility & Forecasting": "sales:opportunity_pipeline_visibility",
        "Opportunity Tracking & Updates": "sales:opportunity_workspace_list",
        "Competitive Intelligence": "sales:opportunity_competitor_profile_list",
        "Deal Collaboration & Team Selling": "sales:opportunity_workspace_list",
        "Pipeline Board": "sales:opportunity_pipeline_board",
        "Win / Loss Reasons": "sales:opportunity_win_loss_reason_list",
    },
    "8.3": {

        "Account Hierarchy & Parent-Child": "sales:account_hierarchy",
        "Contact Profiles & Enrichment": "sales:account_workspace#enrichment",
        "Relationship Mapping": "sales:account_coverage",
        "Account Segmentation & Tiering": "sales:account_classification_list",
        "Account Plans & Growth Strategies": "sales:account_plan_list",
        "Account Workspace": "sales:account_workspace",
        "Enrichment Review Queue": "sales:party_enrichment_list",
        "Stakeholder Register": "sales:account_stakeholder_list",
        "Account Classification": "sales:account_classification_list",
        "Coverage Matrix": "sales:account_coverage",
        "Account Plans": "sales:account_plan_list",
        "White-Space Board": "sales:account_white_space",
    },
    "8.4": {
        # The five NavERP.md 8.4 bullet strings, verbatim. parse_catalog() keys the module
        # tree off them, so a typo silently produces a dead bullet. Every value is a
        # staff-reachable management page -- never a login-gated portal view (L32).
        "Forecast Categories & Commitments": "sales:forecast_submission_list",
        "AI-Powered Predictive Forecasting": "sales:forecast_board",
        "Quota Management & Attainment": "sales:forecast_attainment",
        "Forecast Rollups & Adjustments": "sales:forecast_adjustment_list",
        "Forecast Accuracy & Variance Analysis": "sales:forecast_accuracy",
        # Extra live leaves (not NavERP.md bullets):
        "Forecast Periods": "sales:forecast_period_list",
        "Scenarios & What-If": "sales:forecast_scenario_list",
        "Forecast Call": "sales:forecast_call",
    },
    "8.5": {
        # The five NavERP.md 8.5 bullet strings, verbatim.
        "Quote Configuration (CPQ)": "sales:cpq_quote_list",
        "Pricing & Discount Approval": "sales:quote_approval_queue",
        "Proposal Generation & Templating": "sales:quote_proposal_board",
        "Quote Versioning & Comparison": "sales:quote_version_list",
        "Quote-to-Order Conversion": "sales:quote_conversion_board",
        # Extra live leaves:
        "Product Bundle Options": "sales:product_bundle_list",
        "Quote Approval Rules": "sales:quote_approval_rule_list",
        "CPQ Guided Selling": "sales:cpq_guided_selling",
    },
    "8.6": {
        # OWNERSHIP RULING (L36/L37) — one of the three durable places it is written down; the
        # other two are the `apps/sales/models/OrderManagement/__init__.py` docstring and
        # lessons.md. `apps.scm` OWNS the sales order: `scm.SalesOrder` / `SalesOrderLine` /
        # `SalesOrderAllocation` are SCM 4.5's, and `SalesOrders.py` says so verbatim and
        # reserves the amend/cancel flow for 8.6. Module 8.6 therefore EXTENDS that order by
        # FK and DECLARES NO SECOND ORDER MASTER — there is no `sales.SalesOrder`, and a class
        # by that name in this app would be a bug, not a variant. What this block links to is
        # the commercial LAYER over 4.5's order: the typed validation rule set, the auditable
        # hold, the change order, and the ASC 606 schedule.
        # The five NavERP.md 8.6 bullet strings, verbatim — parse_catalog() keys the module
        # tree off them, so a typo silently produces a dead bullet.
        "Order Capture & Validation": "sales:order_capture_board",
        "Order Fulfillment Tracking": "sales:order_fulfillment_board",
        "Order Amendments & Cancellations": "sales:order_amendment_list",
        "Revenue Recognition & Scheduling": "sales:revenue_schedule_list",
        "Order History & Reorder": "sales:order_history_board",
        # Extra live leaves (not NavERP.md bullets):
        "Order Validation Rules": "sales:order_validation_rule_list",
        "Order Hold Workbench": "sales:order_hold_list",
        "Reorder & Renewal Watch": "sales:reorder_customers_board",
        "Revenue Recognition Board": "sales:revenue_recognition_board",
    },
    "8.7": {
        # OWNERSHIP RULING (L36/L37) — one of the durable places it is written down; the other two
        # are `apps/sales/models/TerritoryQuotaManagement/__init__.py` and the 8.7 build contract.
        # `crm.Territory` / `crm.SalesQuota` are CRM 1.2's. 8.7 EXTENDS both by FK and declares NEITHER
        # again. There is NO `class Territory` and NO `class SalesQuota` anywhere in `apps/sales` — a
        # class by either name in this app is a bug, not a variant.
        # The five NavERP.md 8.7 bullet strings, VERBATIM:
        "Territory Design & Mapping": "sales:territory_rule_list",
        "Territory Assignment & Rebalancing": "sales:account_territory_assignment_list",
        "Quota Planning & Allocation": "sales:quota_plan_list",
        "Coverage Model Optimization": "sales:territory_member_list",
        "Territory Performance Analytics": "sales:territory_performance",
        # Extra live leaves (not NavERP.md bullets):
        "Territory Rules": "sales:territory_rule_list",
        "Territory Members": "sales:territory_member_list",
        "Quota Plans": "sales:quota_plan_list",
        "Account Territory Assignments": "sales:account_territory_assignment_list",
        "Rebalance Preview": "sales:territory_rebalance_preview",
        "Coverage Gaps": "sales:territory_coverage_gap",
        "Territory White Space": "sales:territory_white_space",
    },
    "8.8": {
        # OWNERSHIP RULING (L36/L37) — one of the four durable places it is written down; the other
        # three are `apps/sales/models/SalesActivityTaskManagement/__init__.py`, the 8.8 build
        # contract, and `.claude/tasks/lessons.md`.
        #
        # `crm.CommunicationLog` / `crm.CrmTask` / `crm.CalendarEvent` are CRM 1.5's. 8.8 EXTENDS
        # that stack — it FKs the first, GENERATES `crm.CrmTask` rows from a playbook, and reads the
        # third — and declares NEITHER again. There is NO `class Activity`, `class Task`,
        # `class Meeting`, `class Call` or `class EmailLog` anywhere in `apps/sales`; a class by one
        # of those names in that app is a bug, not a variant.
        #
        # THIS IS THE MOST TEMPTING APPLICATION OF L36 IN THE PROJECT SO FAR, because 8.8's title
        # and CRM 1.5's title are near-synonyms — "Sales Activity & Task Management" against
        # "Activity & Communication Management". The module with "Activity" in its title does not
        # get to re-declare the activity. That is L37 applied to a NAME collision rather than a
        # domain one.
        #
        # What is genuinely new, and un-owned anywhere in the project: the activity-type CATALOGUE
        # (both CRM fields are closed five-value vocabularies), recurring task TEMPLATES that fan
        # out to many tasks, email open/click/reply TRACKING, and day/week plans with activity
        # GOALS. The five NavERP.md 8.8 bullet strings, VERBATIM:
        "Activity Logging & Tracking": "sales:activity_log_list",
        "Task & Follow-up Management": "sales:task_template_list",
        "Calendar & Meeting Scheduling": "sales:sales_activity_plan",
        "Email Integration & Tracking": "sales:sales_email_engagement",
        "Daily/Weekly Sales Planning": "sales:sales_plan_cycle_list",
        # Extra live leaves (not NavERP.md bullets):
        "Activity Types": "sales:activity_type_list",
        "My Plan (day/week board)": "sales:sales_activity_plan",
        "Next Best Actions": "sales:sales_next_best_actions",
        "Email Engagement Rollup": "sales:sales_email_engagement",
    },
    "8.9": {
        # OWNERSHIP RULING (L36/L37)
        # Reuses 8.2 CompetitorProfile (CMP-) for competitor battlecards; reuses CRM 1.5 CommunicationLog (COM-)
        # and Sales 8.8 ActivityLog (SAL-) for coaching scorecards; reuses core.Document for collateral files.
        # Zero duplicate competitor, call log, activity, or document models declared.
        "Content Repository & Search": "sales:enablement_content_hub",
        "Sales Playbooks & Guidance": "sales:sales_playbook_board",
        "Training & Certification Tracking": "sales:sales_readiness_board",
        "Coaching & Call Recording": "sales:sales_coaching_workbench",
        "Competitive Intelligence Library": "sales:sales_competitive_intelligence_library",
        # Extra live leaves
        "Content Assets": "sales:enablement_content_list",
        "Sales Playbooks": "sales:sales_playbook_list",
        "Sales Certifications": "sales:sales_certification_list",
        "Coaching Scorecards": "sales:coaching_scorecard_list",
    },
    "8.10": {
        # OWNERSHIP RULING (L36/L37)
        # Reuses CRM 1.3 Opportunity (OPP-) and OpportunitySplit; reuses CRM 1.8 SalesQuota (QTA-);
        # reuses Sales 8.7 QuotaPlan (QPA-); reuses SCM 4.5 SalesOrder (SO-); reuses Accounting 2.2 Currency;
        # links statements directly to Accounting 2.8 PayrollRun (PRUN-).
        # Zero duplicate deals, orders, quotas, currencies, or payroll runs declared.
        "Commission Plan Design": "sales:sales_commission_plan_hub",
        "Real-Time Earnings Tracking": "sales:sales_commission_earnings_dashboard",
        "Clawbacks & Adjustments": "sales:sales_commission_adjustment_workbench",
        "Multi-Currency & Global Plans": "sales:sales_global_compensation_matrix",
        "Payout Processing & Integration": "sales:sales_commission_payout_processing",
        # Extra live leaves
        "Commission Plans": "sales:commission_plan_list",
        "Commission Earnings": "sales:commission_earning_list",
        "Commission Statements": "sales:commission_statement_list",
        "Commission Adjustments": "sales:commission_adjustment_list",
    },
    "8.11": {
        # OWNERSHIP RULING (L36/L37)
        # Reuses core.Party (customer roles) for account master; reuses crm.Opportunity (OPP-) for expansion deals;
        # reuses scm.SalesOrder (SO-) for onboarding contract commitments; reuses sales.AccountPlan (ACPL-);
        # reuses accounting.Currency for multi-currency contracts.
        # Zero duplicate customer, deal, order, account plan, or currency models declared.
        "Health Scoring & Risk Alerts": "sales:customer_health_console",
        "Renewal & Expansion Pipeline": "sales:customer_renewal_pipeline",
        "Onboarding & Implementation": "sales:customer_onboarding_hub",
        "Advocacy & Reference Management": "sales:customer_advocacy_hub",
        "Quarterly Business Reviews (QBRs)": "sales:customer_qbr_studio",
        # Extra live leaves
        "Health Scores": "sales:customer_health_score_list",
        "Customer Renewals": "sales:customer_renewal_list",
        "Customer Onboardings": "sales:customer_onboarding_list",
        "Business Reviews": "sales:customer_business_review_list",
    },
    "8.12": {
        # OWNERSHIP RULING (L36/L37)
        # EXTENDS (never redeclares) the Sales 8.2 win/loss spine -- WinLossReason (WLR-) and
        # OpportunityOutcome (OUT-); links the Sales 8.9 CoachingScorecard (CSC-) call rubric by
        # FK. Reuses crm.Opportunity (OPP-), crm.Lead (LEAD-), crm.Territory,
        # crm.CommunicationLog (COM-), crm.AnalyticsReport / AnalyticsDashboard / DashboardWidget
        # / ReportSnapshot (the CRM 1.6 report engine), sales.Pipeline (PIPE-) / PipelineStage
        # (target_days) / OpportunityPipelinePlacement (stage_entered_at), sales.ActivityLog
        # (SAL-) / ActivityType, sales.QuotaPlan (QPA-), sales.ForecastPeriod, core.Party,
        # accounting.Currency and accounts.User. The six consoles RENDER OVER the existing
        # apps/sales/opportunity_analytics.py and apps/crm/analytics.py engines.
        # Zero duplicate reason, outcome, competitor, report, widget, quota, currency, activity,
        # coaching-scorecard, benchmark or funnel-stage models declared.
        "Win/Loss Analysis": "sales:win_loss_console",
        "Sales Velocity & Cycle Time": "sales:velocity_console",
        "Conversion Funnel Analytics": "sales:funnel_console",
        "Rep Performance Scorecards": "sales:rep_scorecard_console",
        "Benchmarking & Peer Comparison": "sales:benchmark_console",
        # Extra live leaves
        "Sales Analytics Console": "sales:analytics_console",
        "Win/Loss Debriefs": "sales:win_loss_debrief_list",
        "Stage Velocity Analyses": "sales:stage_velocity_analysis_list",
        "Funnel Conversion Records": "sales:funnel_conversion_record_list",
        "Rep Scorecard Records": "sales:rep_performance_scorecard_list",
    },
    "8.13": {
        # OWNERSHIP RULING (L36/L37)
        # Reuses crm.Campaign (CAM-) for the campaign master -- budget, actual spend and the
        # UTM triple; reuses crm.Lead (LEAD-) and crm.Opportunity (OPP-) for the journey and
        # the conversion endpoint; reuses core.Party for customer accounts; reuses
        # sales.EnablementContent (ECN-) for the content master.
        # Zero duplicate campaign, lead, opportunity, account or content models declared.
        # "Campaign Influence & Attribution" points at the touch ledger (its own landing page)
        # rather than at the console: two top-level NavERP bullets resolving to the SAME url
        # would render the identical page twice under two bullet names. The console stays the
        # landing page for "Campaign Performance Integration", which is the bullet that owns
        # ROI / cost-per-lead / pipeline.
        "Campaign Influence & Attribution": "sales:attribution_touchpoint_list",
        "MQL-to-SQL Tracking": "sales:mql_handoff_list",
        "Campaign Performance Integration": "sales:marketing_attribution_console",
        "Content Performance & Engagement": "sales:content_engagement_list",
        "Event & Webinar Management": "sales:marketing_event_list",
        # Extra live leaves
        "Attribution Touchpoints": "sales:attribution_touchpoint_list",
        "Campaign Attributions": "sales:campaign_attribution_list",
    },
    "8.14": {
        "Partner Recruitment & Onboarding": "sales:partner_profile_list",
        "Deal Registration & Protection": "sales:deal_registration_list",
        "Partner Portal & Collaboration": "sales:joint_account_plan_list",
        "Partner Performance Tracking": "sales:partner_performance_console",
        "Channel Conflict Management": "sales:channel_conflict_list",
        # Extra live leaves
        "Partner Profiles": "sales:partner_profile_list",
        "Deal Registrations": "sales:deal_registration_list",
        "Joint Account Plans": "sales:joint_account_plan_list",
        "Channel Conflicts": "sales:channel_conflict_list",
    },
    "8.15": {
        # OWNERSHIP RULING (L36/L37)
        # Reuses core.Party for customer/client account and counterparty;
        # reuses core.Document (DOC-) for executed agreement PDFs and redline attachments;
        # reuses accounting.Currency for multi-currency contract values, MRR, and overage rates;
        # reuses accounts.User for contract owners, CSMs, and obligation assignees;
        # reuses sales.CPQQuote (CPQ-) for originating proposals and automated renewal quotes;
        # reuses scm.SalesOrder (SO-) for originating customer sales orders;
        # reuses crm.DocTemplate (TPL-) for standard contract authoring templates.
        # Zero duplicate customer/company, quote, order, user, currency, document, or platform subscription tables declared.
        "Contract Authoring & Redlining": "sales:customer_contract_list",
        "Subscription Lifecycle": "sales:customer_subscription_list",
        "Renewal Automation": "sales:renewal_automation_dashboard",
        "Usage-Based Billing": "sales:usage_meter_record_list",
        "Contract Compliance & Obligations": "sales:contract_obligation_list",
        # Extra live leaves
        "Customer Contracts": "sales:customer_contract_list",
        "Customer Subscriptions": "sales:customer_subscription_list",
        "Renewal Automation Dashboard": "sales:renewal_automation_dashboard",
        "Usage Meter Records": "sales:usage_meter_record_list",
        "Contract Obligations": "sales:contract_obligation_list",
        "Contract & Subscription Workspace": "sales:contract_subscription_workspace",
    },
    "8.16": {
        # OWNERSHIP RULINGS (L36/L37):
        # Reuses core.Party for visited customers and accounts;
        # reuses core.Document (DOC-) for proof-of-visit photos and shelf audit attachments;
        # reuses accounts.User for field sales reps, dispatchers, and notification recipients;
        # reuses crm.Opportunity (OPP-) for pipeline deals advanced in the field;
        # reuses crm.CommunicationLog (COM-) for click-to-dial and voicemail logs;
        # reuses sales.CPQQuote (CPQ-) for on-the-spot field quoting and mobile discount sign-offs.
        # Zero duplicate customer/account, rep, proposal, or geofence tables declared.
        "Mobile CRM Access": "sales:mobile_device_session_list",
        "Field Sales Tools": "sales:field_sales_route_list",
        "Mobile Quoting & Approvals": "sales:field_check_in_list",
        "Voice & Call Integration": "crm:communicationlog_list",
        "Mobile Dashboards & Alerts": "sales:mobile_sales_dashboard",
        # Extra live leaves
        "Field Sales Routes": "sales:field_sales_route_list",
        "Field Check-Ins": "sales:field_check_in_list",
        "Mobile Device Sessions": "sales:mobile_device_session_list",
        "Mobile Deal Alerts": "sales:mobile_deal_alert_list",
        "Mobile Sales Dashboard": "sales:mobile_sales_dashboard",
    },
    "8.17": {
        # OWNERSHIP RULING (L36/L37/L55)
        # Reuses crm.Lead/crm.Opportunity/crm.Case as assignment + trigger targets (CRM owns them);
        # reuses sales.CPQQuote/OrderHold/CustomerContract as approval targets; sales.QuoteApprovalRule (8.5) as the gate;
        # reuses sales.LeadRoutingRule (8.1) + crm.Territory/8.7 TerritoryRule for owner resolution (no second decision);
        # reuses core.NotificationRule/Template/Channel (0.11) for delivery routing and sales.MobileDealAlert (8.16) as the record-side alert row;
        # reuses core.JobDefinition for time-based trigger registration; registers into core.WorkflowDefinition (0.11 registry).
        # Zero duplicate workflow-registry, notification-channel, approval-gate, or enrichment tables declared.
        "Visual Process Designer": "sales:sales_process_definition_list",
        "Auto-Assignment Rules": "sales:sales_assignment_rule_list",
        "Approval Workflows": "sales:sales_approval_decision_list",
        "Notification & Alert Engine": "sales:sales_alert_trigger_list",
        "Data Enrichment & Cleansing": "sales:party_enrichment_list",  # no new model — bullet 5's auto-update half IS 8.3's PartyEnrichmentEvent (verified live route); duplicate-cluster/merge half deferred to gaps-sales-8.17.md
    },
    "8.18": {
        # OWNERSHIP & COEXISTENCE RULING (L55 / L36 / L37)
        # Sales 8.18 builds the 5th integration register across NavERP (SalesIntegrationConnector [SIC-]).
        # Coexists independently with SCM 4.19 (IntegrationEndpoint [CNX-]), Inventory 5.19 (IntegrationChannel [INT-]),
        # Accounting 2.15 (IntegrationConfig), and Projects 7.18 (ProjectIntegrationConnector [IXC-]).
        # Zero outbound HTTP (simulated status is honest diagnostic state); credential secrets Fernet-encrypted.
        "ERP Integration": "sales:sic_list?category=erp",
        "Marketing Automation": "sales:sic_list?category=marketing",
        "Communication Platforms": "sales:sic_list?category=communication",
        "Business Intelligence": "sales:sic_list?category=bi",
        "E-Signature & Document": "sales:sic_list?category=esignature",
        "Integration Hub": "sales:integration_hub",
        "Connectors": "sales:sic_list",
        "Field Mappings": "sales:sfm_list",
        "Sync Jobs": "sales:ssj_list",
        "Sync Runs": "sales:ssr_list",
    },
    "8.19": {
        "Configuration Overview": "sales:master_data_overview",
        "Product Catalog & Pricing": "sales:pbe_list",
        "Custom Fields & Objects": "sales:sco_list",
        "Sales Methodology Configuration": "sales:smd_list",
        "Localization & Multi-Language": "sales:srg_list",
        "Price Book Entries": "sales:pbe_list",
        "Custom Entities": "sales:sco_list",
        "Sales Methodologies": "sales:smd_list",
        "Regional Settings": "sales:srg_list",
    },
    "9.1": {
        "Product Information Management (PIM)": "ecommerce:catalogproduct_list",
        "Category & Navigation Hierarchy": "ecommerce:storecategory_list",
        "Product Variants & Configurations": "ecommerce:productvariant_list",
        "Bulk Import & Export": "ecommerce:product_import_csv",
        "Product Relationships & Bundling": "ecommerce:productrelationship_list",
        # Extra live leaves
        "Catalog Overview": "ecommerce:catalog_overview",
    },
    "9.2": {
        "Real-Time Stock Tracking": "ecommerce:inventoryallocation_list",
        "Warehouse & Fulfillment Center Management": "ecommerce:fulfillmentcenter_list",
        "Stock Transfers & Adjustments": "ecommerce:inventory_operations",
        "Backorder & Pre-Order Management": "ecommerce:backorderpolicy_list",
        "Multi-Channel Inventory Sync": "ecommerce:channelinventorysync_list",
        # Extra live leaves
        "Inventory Operations Console": "ecommerce:inventory_operations",
    },
    "9.3": {
        "Dynamic Pricing Rules": "ecommerce:dynamicpricerule_list",
        "Discount & Coupon Management": "ecommerce:couponpromotion_list",
        "Flash Sales & Limited-Time Offers": "ecommerce:flashsale_list",
        "Loyalty & Rewards Pricing": "ecommerce:couponpromotion_list",
        "Price Matching & Competitive Monitoring": "ecommerce:competitorpricemonitor_list",
    },
    "9.4": {
        "Persistent & Guest Cart": "ecommerce:cart_list",
        "One-Page & Multi-Step Checkout": "ecommerce:checkoutsession_list",
        "Shipping Rate Calculation": "ecommerce:shippingmethodconfig_list",
        "Tax Calculation & Compliance": "ecommerce:checkoutsession_list",
        "Payment Method Orchestration": "ecommerce:paymentmethodconfig_list",
    },
    "9.5": {
        "Order Capture & Validation": "ecommerce:ecommerceorder_list",
        "Order Routing & Splitting": "ecommerce:orderroutingrule_list",
        "Order Status & Tracking": "ecommerce:orderfulfillment_list",
        "Order Modifications & Cancellations": "ecommerce:ecommerceorder_list",
        "Returns & Exchanges (RMA)": "ecommerce:returnmerchandiseauthorization_list",
    },
    "9.6": {
        "Registration & Authentication": "ecommerce:customeraccountprofile_list",
        "Account Dashboard & Order History": "ecommerce:customeraccountprofile_list",
        "Address Book & Preferences": "ecommerce:customeraddresspreference_list",
        "Communication Preferences": "ecommerce:customeraccountprofile_list",
        "Account Security & Privacy": "ecommerce:customerprivacyrequest_list",
        "Customer Profiles": "ecommerce:customeraccountprofile_list",
        "Address Preferences": "ecommerce:customeraddresspreference_list",
        "Wishlists": "ecommerce:customerwishlist_list",
        "Privacy Requests": "ecommerce:customerprivacyrequest_list",
    },
    "9.7": {
        "Site Search & Autocomplete": "ecommerce:search_console",
        "Faceted Search & Filtering": "ecommerce:searchfacetconfig_list",
        "Visual Search & AI Recommendations": "ecommerce:search_console",
        "Search Analytics & Merchandising": "ecommerce:searchmerchandisingrule_list",
        "Personalized Browse Experience": "ecommerce:search_console",
        "Synonyms": "ecommerce:searchsynonym_list",
        "Facet Configurations": "ecommerce:searchfacetconfig_list",
        "Merchandising Rules": "ecommerce:searchmerchandisingrule_list",
        "Query Logs": "ecommerce:searchquerylog_list",
        "Search Analytics": "ecommerce:search_analytics",
    },
    "9.8": {
        "Behavioral Tracking & Profiles": "ecommerce:shopperbehaviorevent_list",
        "AI-Driven Product Recommendations": "ecommerce:recommendationstrategy_list",
        "Personalized Homepages & Content": "ecommerce:personalizedexperience_list",
        "Email & Push Personalization": "ecommerce:personalization_console",
        "Segmentation & Audience Builder": "ecommerce:audiencesegment_list",
        # Extra live leaves
        "Personalization Workbench": "ecommerce:personalization_console",
        "Audience Segments": "ecommerce:audiencesegment_list",
        "Recommendation Strategies": "ecommerce:recommendationstrategy_list",
        "Personalized Experiences": "ecommerce:personalizedexperience_list",
        "Behavioral Telemetry": "ecommerce:shopperbehaviorevent_list",
    },
    "9.9": {
        "Page Builder & Visual Editor": "ecommerce:cmspage_list",
        "Blog & Editorial Content": "ecommerce:blogarticle_list",
        "Landing Page & Campaign Management": "ecommerce:cmspage_list?page_type=landing",
        "Media Library & Asset Management": "ecommerce:mediaasset_list",
        "Content Localization & Translation": "ecommerce:cmspage_list",
        # Extra live leaves
        "CMS Pages": "ecommerce:cmspage_list",
        "Blog Articles": "ecommerce:blogarticle_list",
        "Media Library": "ecommerce:mediaasset_list",
        "Content Blocks": "ecommerce:contentblock_list",
    },
    "9.10": {
        "Email Marketing Automation": "ecommerce:marketingcampaign_list?channel=email",
        "SMS & Push Notification": "ecommerce:marketingcampaign_list?channel=sms",
        "Affiliate & Referral Programs": "ecommerce:affiliatepartner_list",
        "Social Commerce Integration": "ecommerce:marketing_dashboard?tab=social",
        "SEO & Organic Traffic Tools": "ecommerce:seometadatarule_list",
        # Extra live leaves
        "Marketing Dashboard": "ecommerce:marketing_dashboard",
        "Marketing Campaigns": "ecommerce:marketingcampaign_list",
        "Affiliate Partners": "ecommerce:affiliatepartner_list",
        "Referral Conversions": "ecommerce:affiliatereferralconversion_list",
        "SEO Metadata Rules": "ecommerce:seometadatarule_list",
        "Social Catalog Feed": "ecommerce:social_commerce_feed",
    },
    "9.11": {
        "Vendor Onboarding & Verification": "ecommerce:marketplacevendor_list",
        "Vendor Product Management": "ecommerce:vendorproductlisting_list",
        "Vendor Order Fulfillment": "ecommerce:vendorsuborder_list",
        "Vendor Commission & Payouts": "ecommerce:vendorpayout_list",
        "Vendor Ratings & Reviews": "ecommerce:marketplace_console",
        # Extra live leaves
        "Marketplace Console": "ecommerce:marketplace_console",
        "Marketplace Vendors": "ecommerce:marketplacevendor_list",
        "Product Listings & Moderation": "ecommerce:vendorproductlisting_list",
        "Vendor Sub-Orders": "ecommerce:vendorsuborder_list",
        "Commission Payouts": "ecommerce:vendorpayout_list",
    },
    "9.12": {
        "Subscription Plan Design": "ecommerce:subscriptionplan_list",
        "Recurring Billing & Invoicing": "ecommerce:customersubscription_list",
        "Subscription Self-Service Portal": "ecommerce:subscription_portal",
        "Subscription Box & Curation": "ecommerce:subscriptionboxcuration_list",
        "Churn Prediction & Retention": "ecommerce:subscriptionretentionaction_list",
        # Extra live leaves
        "Subscription Portal": "ecommerce:subscription_portal",
        "Subscription Plans": "ecommerce:subscriptionplan_list",
        "Customer Subscriptions": "ecommerce:customersubscription_list",
        "Box Curations": "ecommerce:subscriptionboxcuration_list",
        "Retention Actions": "ecommerce:subscriptionretentionaction_list",
    },
    "9.13": {
        "Review Collection & Moderation": "ecommerce:productreview_list",
        "Rating Aggregation & Display": "ecommerce:reviewsentimentsummary_list",
        "Q&A & Community Forums": "ecommerce:productquestionanswer_list",
        "Visual UGC & Social Proof": "ecommerce:visualugcmedia_list",
        "Review Analytics & Sentiment": "ecommerce:reviewsentimentsummary_list",
        # Extra live leaves
        "Product Reviews": "ecommerce:productreview_list",
        "Product Q&A": "ecommerce:productquestionanswer_list",
        "Visual UGC": "ecommerce:visualugcmedia_list",
        "Sentiment Analytics": "ecommerce:reviewsentimentsummary_list",
    },
    "9.14": {
        "Help Desk & Ticket Management": "ecommerce:customersupportticket_list",
        "Live Chat & Chatbot": "ecommerce:customersupportticket_list?channel=chat",
        "Self-Service Knowledge Base": "ecommerce:knowledgebasearticle_list",
        "Order Inquiry & Issue Resolution": "ecommerce:orderissueclaim_list",
        "Customer Feedback & NPS": "ecommerce:customersatisfactionsurvey_list",
        # Extra live leaves
        "Support Tickets": "ecommerce:customersupportticket_list",
        "Knowledge Base": "ecommerce:knowledgebasearticle_list",
        "Issue Claims": "ecommerce:orderissueclaim_list",
        "Customer Feedback": "ecommerce:customersatisfactionsurvey_list",
    },
    "9.15": {
        "Sales Performance Dashboards": "ecommerce:dailysalessnapshot_list",
        "Customer Analytics": "ecommerce:customercohortmetric_list",
        "Product & Merchandising Analytics": "ecommerce:productmerchandisingmetric_list",
        "Marketing Attribution": "ecommerce:attributiontouchpoint_list",
        "Real-Time Operational Monitoring": "ecommerce:analytics_cockpit",
        # Extra live leaves
        "Sales Snapshots": "ecommerce:dailysalessnapshot_list",
        "Customer Cohorts": "ecommerce:customercohortmetric_list",
        "Merchandising Analytics": "ecommerce:productmerchandisingmetric_list",
        "Attribution Touchpoints": "ecommerce:attributiontouchpoint_list",
        "Analytics Cockpit": "ecommerce:analytics_cockpit",
    },
    "9.16": {
        "Progressive Web App (PWA)": "ecommerce:mobileappconfig_list",
        "Native Mobile Apps (iOS/Android)": "ecommerce:mobiledeviceregistration_list",
        "Mobile Payment Integration": "ecommerce:mobileappconfig_list",
        "Location-Based Services": "ecommerce:mobilelocationrule_list",
        "Social & Messaging Commerce": "ecommerce:mobilepushcampaign_list",
        # Extra live leaves
        "Mobile Hub": "ecommerce:mobile_hub",
        "App Configurations": "ecommerce:mobileappconfig_list",
        "Registered Devices": "ecommerce:mobiledeviceregistration_list",
        "Push Campaigns": "ecommerce:mobilepushcampaign_list",
        "Location Rules": "ecommerce:mobilelocationrule_list",
    },
    "9.17": {
        "Company Account Management": "ecommerce:b2bcompanyaccount_list",
        "Quote Request & Negotiation": "ecommerce:b2bquoterequest_list",
        "Punch-Out Catalog Integration": "ecommerce:b2bcompanyaccount_list",
        "Credit Terms & Net Payment": "ecommerce:b2bcompanyaccount_list",
        "Bulk Ordering & Quick Order": "ecommerce:b2b_quick_order_matrix",
        # Extra live leaves
        "B2B Wholesale Hub": "ecommerce:b2b_wholesale_hub",
        "Company Accounts": "ecommerce:b2bcompanyaccount_list",
        "Company Buyers": "ecommerce:b2bcompanyuser_list",
        "Quote Requests (RFQ)": "ecommerce:b2bquoterequest_list",
        "Quick Order & Templates": "ecommerce:b2bquickordertemplate_list",
    },
    "9.18": {
        "Transaction Fraud Detection": "ecommerce:fraud_rule_list",
        "Machine Learning Risk Scoring": "ecommerce:transaction_risk_assessment_list",
        "Chargeback Management": "ecommerce:chargeback_dispute_list",
        "Account Takeover Prevention": "ecommerce:account_security_alert_list",
        "Compliance Screening": "ecommerce:fraud_risk_hub",
        # Extra live leaves
        "Fraud & Risk Hub": "ecommerce:fraud_risk_hub",
        "Fraud Rules Engine": "ecommerce:fraud_rule_list",
        "Risk Assessments": "ecommerce:transaction_risk_assessment_list",
        "Chargeback Disputes": "ecommerce:chargeback_dispute_list",
        "Security Alerts (ATO)": "ecommerce:account_security_alert_list",
    },
    "9.19": {
        "ERP & Back-Office Sync": "ecommerce:integrationsyncjob_list",
        "Payment Gateway Connectors": "ecommerce:ecommerceconnector_list?category=payment",
        "Shipping & Logistics APIs": "ecommerce:ecommerceconnector_list?category=shipping",
        "Marketing Tool Integrations": "ecommerce:ecommerceconnector_list?category=marketing",
        "Headless Commerce & API-First": "ecommerce:apicredential_list",
        # Extra live leaves
        "Integration Hub": "ecommerce:integration_api_hub",
        "Connectors Registry": "ecommerce:ecommerceconnector_list",
        "Sync Execution Queue": "ecommerce:integrationsyncjob_list",
        "Webhook Subscriptions": "ecommerce:webhooksubscription_list",
        "API Keys & Access Tokens": "ecommerce:apicredential_list",
    },
    "9.20": {
        "Multi-Store & Multi-Brand Management": "ecommerce:storefront_instance_list",
        "Deployment & DevOps (CI/CD)": "ecommerce:deployment_pipeline_list",
        # Extra live leaves
        "Multi-Store Operations Hub": "ecommerce:multi_store_hub",
        "Storefronts": "ecommerce:storefront_instance_list",
        "Catalog Assignments": "ecommerce:storefront_catalog_assignment_list",
        "Platform Environments": "ecommerce:platform_environment_list",
        "CI/CD Pipelines": "ecommerce:deployment_pipeline_list",
    },
    # 10.1 Data Integration & Ingestion
    "10.1": {
        "Source Connectors": "bi:data_source_connector_list",
        "Batch & Real-Time Ingestion": "bi:ingestion_pipeline_list",
        "Change Data Capture (CDC)": "bi:cdc_sync_config_list",
        "API & Webhook Gateway": "bi:ingestion_pipeline_list",
        "File & Cloud Storage Imports": "bi:ingestion_pipeline_list",
        # Extra live leaves
        "Data Integration Hub": "bi:data_integration_hub",
        "Ingestion Runs": "bi:ingestion_run_list",
    },

    # 10.2 ETL/ELT & Data Pipelines
    "10.2": {
        "Visual Pipeline Builder": "bi:etl_pipeline_list",
        "Transformation Library": "bi:transformation_step_list",
        "Orchestration & Scheduling": "bi:etl_pipeline_list",
        "Pipeline Monitoring & Logging": "bi:etl_pipeline_run_list",
        "Version Control & CI/CD": "bi:etl_pipeline_version_list",
        # Extra live leaves
        "ETL Pipelines": "bi:etl_pipeline_list",
        "Transformation Steps": "bi:transformation_step_list",
        "Pipeline Versions": "bi:etl_pipeline_version_list",
        "Execution Runs": "bi:etl_pipeline_run_list",
    },

    # 10.3 Data Warehouse & Storage
    "10.3": {
        "Centralized Data Warehouse": "bi:warehouse_table_list",
        "Data Marts": "bi:data_mart_list",
        "Data Lake & Lakehouse": "bi:lakehouse_zone_list",
        "Partitioning & Compression": "bi:warehouse_storage_policy_list",
        "Archival & Retention": "bi:warehouse_storage_policy_list",
        # Extra live leaves
        "Warehouse Tables": "bi:warehouse_table_list",
        "Storage Policies": "bi:warehouse_storage_policy_list",
        "Lakehouse Zones": "bi:lakehouse_zone_list",
        "Warehouse Overview": "bi:warehouse_overview",
    },

    # 10.4 Data Modeling & Semantic Layer
    "10.4": {
        "Dimensional Modeling": "bi:semantic_model_list",
        "Semantic Layer & Business Glossary": "bi:business_glossary_term_list",
        "Calculated Measures & Hierarchies": "bi:calculated_measure_list",
        "Reusable Datasets & Views": "bi:semantic_model_list",
        "Metadata-Driven Modeling": "bi:semantic_overview",
        # Extra live leaves
        "Semantic Models": "bi:semantic_model_list",
        "Business Glossary": "bi:business_glossary_term_list",
        "Calculated Measures": "bi:calculated_measure_list",
        "Drill Hierarchies": "bi:drill_hierarchy_list",
        "Semantic Overview": "bi:semantic_overview",
    },

    # 10.5 Data Quality & Cleansing
    "10.5": {
        "Data Profiling": "bi:data_quality_profile_list",
        "Validation & Quality Rules": "bi:data_quality_rule_list",
        "Deduplication & Matching": "bi:data_quality_rule_list",
        "Standardization & Enrichment": "bi:data_quality_rule_list",
        "Quality Scorecards & Remediation": "bi:data_quality_scorecard_list",
        # Extra live leaves
        "Quality Profiles": "bi:data_quality_profile_list",
        "Quality Rules": "bi:data_quality_rule_list",
        "Quality Exceptions": "bi:data_quality_exception_list",
        "Quality Scorecards": "bi:data_quality_scorecard_list",
        "Quality Overview": "bi:quality_overview",
    },

    # 10.6 Master Data Management (MDM)
    "10.6": {
        "Golden Record Management": "bi:mdm_golden_record_list",
        "Match, Merge & Survivorship": "bi:mdm_survivorship_rule_list",
        "Hierarchy & Relationship Management": "bi:mdm_hierarchy_node_list",
        "Reference Data Management": "bi:mdm_reference_code_list",
        "Data Stewardship Workflows": "bi:mdm_golden_record_list",
        # Extra live leaves
        "Golden Records": "bi:mdm_golden_record_list",
        "Survivorship Rules": "bi:mdm_survivorship_rule_list",
        "Hierarchy Nodes": "bi:mdm_hierarchy_node_list",
        "Reference Codes": "bi:mdm_reference_code_list",
        "Master Data Overview": "bi:mdm_overview",
    },

    # 10.7 Data Catalog, Lineage & Governance
    "10.7": {
        "Searchable Data Catalog": "bi:catalog_asset_list",
        "Business & Technical Metadata": "bi:catalog_asset_list",
        "End-to-End Data Lineage": "bi:catalog_lineage_edge_list",
        "Policy & Compliance Management": "bi:data_governance_policy_list",
        "Certification & Trust Indicators": "bi:catalog_trust_endorsement_list",
        # Extra live leaves
        "Catalog Assets": "bi:catalog_asset_list",
        "Lineage Edges": "bi:catalog_lineage_edge_list",
        "Governance Policies": "bi:data_governance_policy_list",
        "Trust Endorsements": "bi:catalog_trust_endorsement_list",
        "Catalog Overview": "bi:catalog_overview",
    },

    # 10.8 Dashboards & Visualization
    "10.8": {
        "Interactive Dashboards": "bi:bi_dashboard_list",
        "Visualization Library": "bi:bi_dashboard_widget_list",
        "Drag-and-Drop Dashboard Builder": "bi:bi_dashboard_list",
        "Personalization & Bookmarks": "bi:bi_dashboard_bookmark_list",
        "Real-Time & Streaming Visuals": "bi:bi_dashboard_filter_list",
        # Extra live leaves
        "Dashboards": "bi:bi_dashboard_list",
        "Dashboard Widgets": "bi:bi_dashboard_widget_list",
        "View Bookmarks": "bi:bi_dashboard_bookmark_list",
        "Dashboard Filters": "bi:bi_dashboard_filter_list",
    },

    # 10.9 Standard & Operational Reporting
    "10.9": {
        "Pre-Built Report Templates": "bi:report_definition_list",
        "Pixel-Perfect & Regulatory Reports": "bi:report_definition_list",
        "Parameterized & Drill Reports": "bi:report_parameter_list",
        "Operational & Real-Time Reports": "bi:report_execution_list",
        "Multi-Format Export": "bi:report_execution_list",
        # Extra live leaves
        "Report Definitions": "bi:report_definition_list",
        "Report Parameters": "bi:report_parameter_list",
        "Execution History": "bi:report_execution_list",
        "Drill-Through Paths": "bi:report_drill_path_list",
    },

    # 10.10 Self-Service & Ad-Hoc Analytics
    "10.10": {
        "Ad-Hoc Query Builder": "bi:ad_hoc_query_list",
        "Data Discovery & Exploration": "bi:ad_hoc_query_list",
        "Calculated Fields & Custom Metrics": "bi:ad_hoc_calculated_field_list",
        "Data Blending & Mashups": "bi:data_blend_definition_list",
        "Saved Views & Sharing": "bi:saved_analysis_view_list",
        # Extra live leaves
        "Ad-Hoc Queries": "bi:ad_hoc_query_list",
        "Calculated Fields": "bi:ad_hoc_calculated_field_list",
        "Data Blends": "bi:data_blend_definition_list",
        "Saved Views": "bi:saved_analysis_view_list",
    },

    # 10.11 KPI & Performance Scorecards
    "10.11": {
        "KPI Library & Definitions": "bi:kpi_definition_list",
        "Scorecards & Balanced Scorecard": "bi:performance_scorecard_list",
        "Goal & Target Tracking": "bi:scorecard_kpi_assignment_list",
        "Benchmarking": "bi:kpi_definition_list",
        "Strategy Maps & Alignment": "bi:strategic_objective_list",
        # Extra live leaves
        "KPI Library": "bi:kpi_definition_list",
        "Scorecards": "bi:performance_scorecard_list",
        "Target Tracking": "bi:scorecard_kpi_assignment_list",
        "Strategy Objectives": "bi:strategic_objective_list",
    },
    "10.12": {
        "OLAP Cubes & Aggregations": "bi:olap_cube_list",
        "Pivot & Cross-Tab Analysis": "bi:pivot_view_list",
        "Drill-Down, Up & Through": "bi:pivot_view_list",
        "Time Intelligence": "bi:olap_cube_list",
        "What-If & Writeback": "bi:what_if_scenario_list",
        # Extra live leaves
        "OLAP Cubes": "bi:olap_cube_list",
        "Pivot Views": "bi:pivot_view_list",
        "What-If Scenarios": "bi:what_if_scenario_list",
        "Writeback Cells": "bi:writeback_cell_list",
    },
    "10.13": {
        "Forecasting & Trend Analysis": "bi:forecast_execution_list",
        "Predictive & Propensity Models": "bi:predictive_model_list",
        "Prescriptive & Optimization": "bi:optimization_scenario_list",
        "Anomaly & Outlier Detection": "bi:statistical_anomaly_list",
        "AutoML & Model Lifecycle": "bi:predictive_model_list",
        # Extra live leaves
        "Predictive Models": "bi:predictive_model_list",
        "Forecast Executions": "bi:forecast_execution_list",
        "Statistical Anomalies": "bi:statistical_anomaly_list",
        "Optimization Scenarios": "bi:optimization_scenario_list",
    },
    "10.14": {
        "Auto-Generated Insights": "bi:augmented_insight_list",
        "Smart Insight Feed": "bi:augmented_insight_feed",
        "Automated Data Preparation": "bi:smart_data_prep_suggestion_list",
        "Text & Sentiment Analytics": "bi:text_sentiment_analysis_list",
        "Recommendation Engine": "bi:analytics_recommendation_list",
        # Extra live leaves
        "Augmented Insights": "bi:augmented_insight_list",
        "Data Prep Suggestions": "bi:smart_data_prep_suggestion_list",
        "Sentiment Analyses": "bi:text_sentiment_analysis_list",
        "Recommendations": "bi:analytics_recommendation_list",
    },
    "10.15": {
        "Natural Language Query (NLQ)": "bi:natural_language_query_list",
        "Conversational BI Assistant": "bi:bi_conversation_session_list",
        "Natural Language Generation (NLG)": "bi:narrative_explanation_list",
        "Voice-Enabled Analytics": "bi:narrative_explanation_list",
        "Search-Driven Discovery": "bi:search_discovery_index_list",
        # Plural and convenience aliases
        "Natural Language Queries": "bi:natural_language_query_list",
        "Conversational BI Sessions": "bi:bi_conversation_session_list",
        "Narrative Explanations": "bi:narrative_explanation_list",
        "Search Discovery Indexes": "bi:search_discovery_index_list",
        "Chat Assistant Workspace": "bi:bi_chat_workspace",
        "Discovery Hub": "bi:search_discovery_hub",
    },
    "10.16": {
        "Threshold & Anomaly Alerts": "bi:bi_alert_rule_list",
        "Report Subscriptions": "bi:report_subscription_list",
        "Distribution & Bursting": "bi:distribution_burst_run_list",
        "Notification Center": "bi:bi_notification_item_list",
        "Trigger-Based Workflows": "bi:bi_alert_rule_list",
        # Plural and workspace aliases
        "Alert Rules": "bi:bi_alert_rule_list",
        "Report & Dashboard Subscriptions": "bi:report_subscription_list",
        "Distribution Burst Runs": "bi:distribution_burst_run_list",
        "Notification Items": "bi:bi_notification_item_list",
        "Notification Inbox": "bi:notification_center",
        "Notification Workspace": "bi:notification_center",
    },
    "10.17": {
        "Embedded Analytics": "bi:embedded_analytics_config_list",
        "Mobile BI App": "bi:mobile_bi_config_list",
        "Developer APIs & SDKs": "bi:embed_api_token_list",
        "Portal, Kiosk & Wallboard": "bi:kiosk_wallboard_display_list",
        "SSO & Row-Level Context": "bi:embed_api_token_list",
        # Plural and convenience aliases
        "Embedded Analytics Configurations": "bi:embedded_analytics_config_list",
        "Mobile BI Configurations": "bi:mobile_bi_config_list",
        "TV Wallboards & Kiosks": "bi:kiosk_wallboard_display_list",
        "Embed API Tokens": "bi:embed_api_token_list",
    },
    "10.18": {
        "Data Stories & Presentations": "bi:bi_data_story_list",
        "Comments & Discussions": "bi:bi_visual_comment_list",
        "Shared Workspaces": "bi:bi_shared_workspace_list",
        "Annotations & Decision Logging": "bi:bi_decision_log_list",
        "Export & Embed to Office": "bi:bi_data_story_list",
        # Plural and convenience aliases
        "Data Stories": "bi:bi_data_story_list",
        "Discussions": "bi:bi_visual_comment_list",
        "Workspaces": "bi:bi_shared_workspace_list",
        "Decision Log": "bi:bi_decision_log_list",
    },
    "10.19": {
        "ERP & Application Connectors": "bi:integration_connector_list",
        "External BI & Warehouse Sync": "bi:warehouse_sync_endpoint_list",
        "Open APIs & Webhooks": "bi:bi_webhook_subscription_list",
        "Streaming & Message Queues": "bi:integration_connector_list",
        "Marketplace & Extensions": "bi:bi_extension_plugin_list",
        # Extra live leaves & aliases
        "Integration Connectors": "bi:integration_connector_list",
        "Warehouse Sync Endpoints": "bi:warehouse_sync_endpoint_list",
        "Webhook Subscriptions": "bi:bi_webhook_subscription_list",
        "Extension Plugins": "bi:bi_extension_plugin_list",
        "API & Integration Hub": "bi:integration_connector_list",
    },
    "11.1": {
        "Purchase Requisition & Approval": "assets:asset_requisition_list",
        "Vendor Selection & RFQ": "assets:asset_requisition_list",
        "Purchase Order & Receipt": "assets:asset_acquisition_receipt_list",
        "Asset Capitalization & Depreciation Setup": "assets:asset_capitalization_list",
        "Asset Tagging & Registration": "assets:asset_tag_list",
        # Plural and convenience aliases
        "Asset Requisitions": "assets:asset_requisition_list",
        "Acquisition Receipts": "assets:asset_acquisition_receipt_list",
        "Capitalizations": "assets:asset_capitalization_list",
        "Asset Tags": "assets:asset_tag_list",
        "Asset Procurement Hub": "assets:overview",
    },
    "11.2": {
        "Asset Register & Master Data": "assets:overview",
        "Physical Verification & Audits": "assets:asset_audit_list",
        "Location & Movement Tracking": "assets:asset_movement_log_list",
        "Check-in/Check-out Management": "assets:asset_custody_log_list",
        "Lost, Stolen & Missing Asset Handling": "assets:asset_incident_report_list",
        # Plural and convenience aliases
        "Asset Audits": "assets:asset_audit_list",
        "Movement Logs": "assets:asset_movement_log_list",
        "Asset Movement Logs": "assets:asset_movement_log_list",
        "Tool Crib & Custody": "assets:asset_custody_log_list",
        "Asset Custody Logs": "assets:asset_custody_log_list",
        "Incident & Loss Reports": "assets:asset_incident_report_list",
        "Asset Incident Reports": "assets:asset_incident_report_list",
    },
    "11.3": {
        "Asset Hierarchy & Taxonomy": "assets:asset_category_list",
        "Asset Type & Model Management": "assets:asset_model_list",
        "Criticality & Risk Classification": "assets:asset_criticality_assessment_list",
        "Asset Lifecycle Stage Tracking": "assets:asset_model_list",
        "Custom Attributes & Specifications": "assets:asset_specification_template_list",
        # Plural and convenience aliases
        "Asset Categories": "assets:asset_category_list",
        "Asset Models": "assets:asset_model_list",
        "Criticality Assessments": "assets:asset_criticality_assessment_list",
        "Specification Templates": "assets:asset_specification_template_list",
        "Taxonomy & Classification": "assets:asset_category_list",
    },
    "11.4": {
        "Depreciation Schedule & Methods": "assets:depreciation_schedule_list",
        "Asset Valuation & Revaluation": "assets:revaluation_list",
        "Asset Transfer & Cost Allocation": "assets:transfer_list",
        "Capital vs. Expense Determination": "assets:capitalization_policy_list",
        "Fixed Asset Reporting & Compliance": "assets:depreciation_schedule_list",
        # Plural and convenience aliases
        "Depreciation Schedules": "assets:depreciation_schedule_list",
        "Asset Revaluations": "assets:revaluation_list",
        "Asset Transfers": "assets:transfer_list",
        "Capitalization Policies": "assets:capitalization_policy_list",
        "Cost Allocations": "assets:transfer_list",
        "Asset Financial Management Hub": "assets:overview",
    },
    "11.5": {
        "Preventive Maintenance (PM) Scheduling": "assets:asset_maintenance_schedule_list",
        "Work Order Creation & Dispatch": "assets:asset_maintenance_request_list",
        "Spare Parts & Inventory Control": "assets:asset_maintenance_log_list",
        "Maintenance History & Logs": "assets:asset_maintenance_log_list",
        "Vendor & Contract Maintenance": "assets:asset_service_contract_list",
        # Plural and convenience aliases
        "PM Schedules": "assets:asset_maintenance_schedule_list",
        "Maintenance Requests": "assets:asset_maintenance_request_list",
        "Maintenance Logs": "assets:asset_maintenance_log_list",
        "Service Contracts": "assets:asset_service_contract_list",
        "Service Agreements": "assets:asset_service_contract_list",
        "Maintenance & Repair Management": "assets:asset_maintenance_request_list",
    },
    "11.6": {
        "Uptime & Downtime Tracking": "assets:asset_downtime_log_list",
        "OEE & Productivity Metrics": "assets:asset_oee_record_list",
        "Utilization Rate Monitoring": "assets:asset_performance_scorecard_list",
        "Energy Consumption Tracking": "assets:asset_energy_reading_list",
        "Performance Benchmarking & KPIs": "assets:asset_performance_scorecard_list",
        # Plural and convenience aliases
        "Downtime Logs": "assets:asset_downtime_log_list",
        "OEE Records": "assets:asset_oee_record_list",
        "Energy Readings": "assets:asset_energy_reading_list",
        "Performance Scorecards": "assets:asset_performance_scorecard_list",
        "Asset Performance & Utilization": "assets:asset_performance_scorecard_list",
    },
    "11.7": {
        "Condition Assessment & Inspections": "assets:asset_condition_assessment_list",
        "Predictive Maintenance & IoT Integration": "assets:asset_telemetry_reading_list",
        "Failure Mode Analysis (FMEA)": "assets:asset_failure_mode_list",
        "Lubrication & Calibration Management": "assets:asset_calibration_record_list",
        "Reliability-Centered Maintenance (RCM)": "assets:asset_failure_mode_list",
        # Plural and convenience aliases
        "Condition Assessments": "assets:asset_condition_assessment_list",
        "Asset Condition Assessments": "assets:asset_condition_assessment_list",
        "Telemetry Readings": "assets:asset_telemetry_reading_list",
        "Asset Telemetry Readings": "assets:asset_telemetry_reading_list",
        "Failure Modes (FMEA)": "assets:asset_failure_mode_list",
        "Asset Failure Modes": "assets:asset_failure_mode_list",
        "FMEA Registry": "assets:asset_failure_mode_list",
        "Calibration Records": "assets:asset_calibration_record_list",
        "Asset Calibration Records": "assets:asset_calibration_record_list",
        "RCM Strategy": "assets:asset_failure_mode_list",
        "Asset Reliability & Condition Monitoring": "assets:asset_condition_assessment_list",
    },
    "11.8": {
        "Warranty Registration & Tracking": "assets:asset_warranty_list",
        "Warranty Claim Processing": "assets:asset_warranty_claim_list",
        "Insurance Policy Management": "assets:asset_insurance_policy_list",
        "Claim Filing & Settlement": "assets:asset_insurance_claim_list",
        "Extended Warranty & Service Contracts": "assets:asset_warranty_list",
        # Plural and convenience aliases
        "Asset Warranties": "assets:asset_warranty_list",
        "Warranty Claims": "assets:asset_warranty_claim_list",
        "Insurance Policies": "assets:asset_insurance_policy_list",
        "Insurance Claims": "assets:asset_insurance_claim_list",
        "Warranty & Insurance Management": "assets:asset_warranty_list",
    },
    "11.9": {
        "Disposal Request & Approval": "assets:asset_disposal_request_list",
        "Asset Resale & Auction": "assets:asset_resale_listing_list",
        "Trade-in & Exchange Programs": "assets:asset_trade_in_list",
        "Scrap & Salvage Management": "assets:asset_scrap_salvage_list",
        "Disposal Documentation & Compliance": "assets:asset_scrap_salvage_list",
        # Plural and convenience aliases
        "Disposal Requests": "assets:asset_disposal_request_list",
        "Asset Disposal Requests": "assets:asset_disposal_request_list",
        "Resale & Auction": "assets:asset_resale_listing_list",
        "Asset Resale Listings": "assets:asset_resale_listing_list",
        "Trade-in & Exchange": "assets:asset_trade_in_list",
        "Asset Trade-Ins": "assets:asset_trade_in_list",
        "Scrap & Salvage": "assets:asset_scrap_salvage_list",
        "Asset Scrap & Salvage": "assets:asset_scrap_salvage_list",
        "Certificates of Destruction": "assets:asset_scrap_salvage_list",
        "Asset Disposal & Retirement": "assets:asset_disposal_request_list",
    },
    "11.10": {
        "Lease Contract Administration": "assets:asset_lease_contract_list",
        "Operating vs. Finance Lease Classification": "assets:asset_lease_contract_list",
        "Lease Payment & Amortization": "assets:asset_lease_schedule_list",
        "Lease Modification & Termination": "assets:asset_lease_modification_list",
        "Lease vs. Buy Analysis": "assets:asset_lease_buy_analysis_list",
        # Plural and convenience aliases
        "Lease Contracts": "assets:asset_lease_contract_list",
        "Asset Lease Contracts": "assets:asset_lease_contract_list",
        "Lease Schedules": "assets:asset_lease_schedule_list",
        "Payment Schedules": "assets:asset_lease_schedule_list",
        "Lease Modifications": "assets:asset_lease_modification_list",
        "Lease vs. Buy Analyses": "assets:asset_lease_buy_analysis_list",
        "Lease vs Buy Analysis": "assets:asset_lease_buy_analysis_list",
        "Lease & Rental Management": "assets:asset_lease_contract_list",
    },
    "11.11": {
        "Regulatory Standards Mapping": "assets:asset_compliance_framework_list",
        "Audit Preparation & Documentation": "assets:asset_compliance_audit_list",
        "Environmental & Safety Compliance": "assets:asset_compliance_incident_list",
        "License & Permit Tracking": "assets:asset_permit_license_list",
        "Penalty & Violation Management": "assets:asset_compliance_incident_list",
        # Plural and convenience aliases
        "Compliance Frameworks": "assets:asset_compliance_framework_list",
        "Regulatory Standards": "assets:asset_compliance_framework_list",
        "Compliance Audits": "assets:asset_compliance_audit_list",
        "Audit Preparation": "assets:asset_compliance_audit_list",
        "Operating Permits": "assets:asset_permit_license_list",
        "Permits & Licenses": "assets:asset_permit_license_list",
        "Compliance Incidents": "assets:asset_compliance_incident_list",
        "Notices of Violation": "assets:asset_compliance_incident_list",
        "Penalties & Violations": "assets:asset_compliance_incident_list",
        "Compliance & Regulatory Management": "assets:asset_compliance_framework_list",
    },
    "11.12": {
        "Risk Identification & Assessment": "assets:asset_risk_register_list",
        "Business Continuity Planning": "assets:asset_business_continuity_plan_list",
        "Cybersecurity for Connected Assets": "assets:asset_cybersecurity_profile_list",
        "Geopolitical & Supply Chain Risk": "assets:asset_risk_mitigation_action_list",
        "Risk Mitigation & Contingency": "assets:asset_risk_mitigation_action_list",
        # Plural and convenience aliases
        "Asset Risk Management": "assets:asset_risk_register_list",
        "Risk Registers": "assets:asset_risk_register_list",
        "Business Continuity Plans": "assets:asset_business_continuity_plan_list",
        "Continuity Plans": "assets:asset_business_continuity_plan_list",
        "Cybersecurity Profiles": "assets:asset_cybersecurity_profile_list",
        "Connected Asset Cybersecurity": "assets:asset_cybersecurity_profile_list",
        "Mitigation Actions": "assets:asset_risk_mitigation_action_list",
        "Risk Mitigations": "assets:asset_risk_mitigation_action_list",
    },
    "11.13": {
        "Mobile Inspection & Data Capture": "assets:mobile_asset_inspection_list",
        "Field Technician Work Orders": "assets:field_work_order_list",
        "Barcode/RFID Scanning": "assets:asset_scan_log_list",
        "GPS & Geofencing": "assets:asset_geofence_event_list",
        "Offline Synchronization": "assets:mobile_asset_inspection_list",
        # Plural and convenience aliases
        "Mobile Inspections": "assets:mobile_asset_inspection_list",
        "Field Work Orders": "assets:field_work_order_list",
        "Asset Scans": "assets:asset_scan_log_list",
        "Scan Logs": "assets:asset_scan_log_list",
        "Barcode Scanning": "assets:asset_scan_log_list",
        "RFID Scanning": "assets:asset_scan_log_list",
        "Geofence Alerts": "assets:asset_geofence_event_list",
        "GPS Geofencing": "assets:asset_geofence_event_list",
        "Mobile Asset Management": "assets:mobile_asset_inspection_list",
    },
    "11.14": {
        "Asset Lifecycle Cost Analysis (LCC)": "assets:asset_lifecycle_cost_analysis_list",
        "Replacement Planning & Forecasting": "assets:asset_replacement_plan_list",
        "Portfolio Performance Dashboards": "assets:portfolio_dashboard",
        "What-if Scenario Modeling": "assets:asset_portfolio_scenario_list",
        "Executive Reporting & KPIs": "assets:asset_executive_scorecard_list",
        "Scenario Comparison": "assets:scenario_compare",
    },
    "11.15": {
        "ERP Integration": "assets:asset_integration_connector_list?connector_category=erp_procurement",
        "IoT & SCADA Systems": "assets:asset_telemetry_stream_list",
        "CMMS/EAM Connectivity": "assets:asset_integration_connector_list?connector_category=cmms_eam",
        "Financial Systems & General Ledger": "assets:asset_gl_sync_batch_list",
        "GIS & Mapping Tools": "assets:asset_gis_mapping_list",
        # Extra live leaf for unfiltered connector hub
        "Integration Connectors": "assets:asset_integration_connector_list",
    },
    "11.16": {
        "Asset Documentation Repository": "assets:asset_document_list",
        "Version Control & Change Management": "assets:asset_document_change_list",
        "SOP & Procedure Management": "assets:asset_operating_procedure_list",
        "Training & Certification Records": "assets:asset_operator_certification_list",
        "Lessons Learned & Failure Analysis": "assets:asset_knowledge_article_list",
    },
    "11.17": {
        "Floor Plan & Space Mapping": "assets:asset_facility_space_list",
        "HVAC & Building Systems": "assets:asset_building_system_list",
        "Furniture & Fixture Tracking": "assets:asset_furniture_fixture_list",
        "Infrastructure Asset Management": "assets:asset_infrastructure_board",
        "Tenant & Occupancy Coordination": "assets:asset_space_chargeback_list",
    },
    "11.18": {
        "Hardware Lifecycle Management": "assets:it_hardware_asset_list",
        "Software License Management": "assets:software_license_list",
        "Cloud Asset & Subscription Tracking": "assets:cloud_asset_subscription_list",
        "Configuration Management Database (CMDB)": "assets:cmdb_relationship_list",
        "End-of-Life & Refresh Cycles": "assets:it_refresh_board",
        # Extra live leaf
        "CMDB Impact Analysis": "assets:cmdb_impact_analysis",
    },
    "11.19": {
        "Vehicle Registration & Compliance": "assets:fleet_vehicle_list",
        "Fuel & Mileage Tracking": "assets:vehicle_fuel_log_list",
        "Driver Assignment & Safety": "assets:vehicle_driver_assignment_list",
        "Maintenance & Service Scheduling": "assets:vehicle_service_schedule_list",
        "Telematics & GPS Monitoring": "assets:fleet_telematics_board",
    },
    "12.1": {
        "Document Creation & Authoring": "quality:controlled_document_list",
        "Review & Approval Workflows": "quality:electronic_signature_list",
        "Document Distribution & Obsolescence": "quality:document_acknowledgment_list",
        "Change Request & Revision Control": "quality:document_change_order_list",
        "Archive & Retrieval": "quality:document_archive_vault",
    },
    "12.2": {
        "Design Planning & Inputs": "quality:design_project_list",
        "Design Reviews & Verification": "quality:design_review_list",
        "Design Validation & Transfer": "quality:design_verification_list",
        "Design History File (DHF)": "quality:traceability_matrix",
        "Design Changes & Configuration Management": "quality:design_input_list",
    },
    "12.3": {
        "Hazard Identification & Analysis": "quality:risk_assessment_list",
        "Risk Evaluation & Scoring": "quality:fmea_matrix",
        "Risk Control & Mitigation": "quality:risk_control_measure_list",
        "Residual Risk Assessment": "quality:risk_traceability_matrix",
        "Risk Management File & Reporting": "quality:risk_management_plan_list",
    },
    "12.4": {
        "Issue Detection & Logging": "quality:capa_investigation_list",
        "Root Cause Analysis (RCA)": "quality:root_cause_analysis_list",
        "Action Plan Development": "quality:capa_action_list",
        "CAPA Tracking & Escalation": "quality:capa_tracking_board",
        "Effectiveness Verification & Closure": "quality:capa_effectiveness_review_list",
    },
    "12.5": {
        "NCR Initiation & Classification": "quality:non_conformance_report_list",
        "Containment & Segregation": "quality:quarantine_containment_list",
        "Disposition & Material Review": "quality:mrb_disposition_list",
        "Impact Assessment & Customer Notification": "quality:process_deviation_list",
        "Trending & Metrics": "quality:ncr_analytics_dashboard",
    },
    "12.6": {
        "Supplier Qualification & Audit": "quality:supplier_qualification_audit_list",
        "Incoming Inspection & Receiving": "quality:avl_directory",
        "Supplier Performance Monitoring": "quality:supplier_quality_scorecard_list",
        "Supplier CAPA & Development": "quality:supplier_corrective_action_list",
        "Supplier Change Notification (SCN)": "quality:supplier_change_notification_list",
    },
    "12.7": {
        "Inspection Planning & Sampling": "quality:incoming_inspection_plan_list",
        "Goods Receipt & Inspection Execution": "quality:incoming_inspection_lot_list",
        "Certificate of Analysis (CoA) Management": "quality:certificate_of_analysis_list",
        "Inspection Data Capture & SPC": "quality:iqc_spc_dashboard",
        "Reject & Return Material Authorization (RMA)": "quality:quality_return_authorization_list",
    },
    "12.8": {
        "Process Parameter Monitoring": "quality:process_parameter_log_list",
        "First Article Inspection (FAI)": "quality:first_article_inspection_list",
        "In-Line Inspection & Testing": "quality:in_process_inspection_list",
        "Work Instruction Adherence": "quality:spc_dashboard",
        "Process Audit & Layered Process Audits (LPA)": "quality:layered_process_audit_list",
    },
    "12.9": {
        "Final Inspection Protocols": "quality:final_inspection_lot_list",
        "Lot Sampling & Acceptance Testing": "quality:oqc_hold_board",
        "Certificate of Conformance (CoC)": "quality:certificate_of_conformance_list",
        "Packaging & Labeling Verification": "quality:packaging_label_verification_list",
        "Shipment Release & Traceability": "quality:quality_release_authorization_list",
    },
    "12.10": {
        "Calibration Schedule & Planning": "quality:calibration_gage_list",
        "Calibration Execution & Records": "quality:calibration_record_list",
        "Out-of-Tolerance (OOT) Handling": "quality:out_of_tolerance_investigation_list",
        "Measurement System Analysis (MSA / Gage R&R)": "quality:measurement_system_analysis_list",
        "Calibration Vendor Management": "quality:calibration_vendor_directory",
    },
    "12.11": {
        "Audit Program Planning": "quality:audit_program_list",
        "Audit Execution & Checklists": "quality:quality_audit_list",
        "Audit Findings & Reporting": "quality:audit_finding_list",
        "Corrective Action Tracking": "quality:audit_action_tracker",
        "Regulatory & Certification Audits": "quality:regulatory_inspection_host_list",
    },
    "12.12": {
        "Training Needs Analysis": "quality:competency_matrix_list",
        "Course Development & Delivery": "quality:training_course_list",
        "Training Scheduling & Enrollment": "quality:training_enrollment_list",
        "Competency Assessment & Certification": "quality:competency_certification_list",
        "Training Records & Compliance": "quality:training_compliance_dashboard",
    },
    "12.13": {
        "Complaint Intake & Triage": "quality:customer_complaint_list",
        "Investigation & Root Cause Analysis": "quality:complaint_investigation_list",
        "Regulatory Reporting & Vigilance": "quality:regulatory_report_list",
        "Field Action & Recall Management": "quality:field_action_list",
        "Complaint Trending & Closure": "quality:complaint_trending_dashboard",
    },
    "12.14": {
        "Management Review Scheduling": "quality:management_review_list",
        "Quality Objectives & KPIs": "quality:quality_objective_list",
        "Review Inputs & Data Compilation": "quality:management_review_input_list",
        "Management Review Outputs & Decisions": "quality:management_review_action_list",
        "Quality Planning & Continuous Improvement": "quality:quality_planning_dashboard",
    },
    "12.15": {
        "Process Validation Planning (IQ/OQ/PQ)": "quality:validation_protocol_list",
        "Process Capability Studies (Cp/Cpk)": "quality:process_capability_study_list",
        "Computer System Validation (CSV)": "quality:computer_system_validation_list",
        "Cleaning Validation": "quality:cleaning_validation_list",
        "Revalidation & Periodic Review": "quality:process_validation_dashboard",
    },
    "12.16": {
        "Hazardous Material Management": "quality:hazardous_material_list",
        "Workplace Safety Inspections": "quality:safety_incident_list",
        "Environmental Monitoring": "quality:environmental_monitoring_log_list",
        "Waste Management & Disposal": "quality:waste_disposal_manifest_list",
        "Occupational Health & Ergonomics": "quality:ehs_dashboard",
    },
    "12.17": {
        "Regulatory Intelligence & Tracking": "quality:regulatory_dashboard",
        "Submission Document Management": "quality:regulatory_submission_list",
        "Regulatory Correspondence & Commitments": "quality:regulatory_commitment_list",
        "Registration & Listing Management": "quality:product_registration_list",
        "Post-Market Surveillance (PMS)": "quality:post_market_surveillance_report_list",
    },
    "12.18": {
        "Batch & Lot Record Management": "quality:batch_record_list",
        "Unique Device Identification (UDI)": "quality:device_identifier_list",
        "Serialization & Aggregation": "quality:serialized_item_list",
        "Track & Trace / Supply Chain Integrity": "quality:traceability_dashboard",
        "Recall & Withdrawal Execution": "quality:product_recall_list",
    },
    "12.19": {
        "Sample Management & Chain of Custody": "quality:lab_sample_list",
        "Test Method & Specification Management": "quality:lab_specification_list",
        "Test Execution & Result Capture": "quality:lab_test_worksheet_list",
        "Out-of-Specification (OOS) Investigation": "quality:oos_investigation_list",
        "Laboratory Equipment & Reagent Management": "quality:lims_dashboard",
    },
    "12.20": {
        "Electronic Records & Signatures (ER/ES) — 21 CFR Part 11": "quality:electronic_record_policy_list",
        "Data Integrity (ALCOA+)": "quality:data_integrity_assessment_list",
        "System Validation & Change Control (CSV)": "quality:system_change_control_list",
    },
    # 13.1 Document Creation & Authoring
    "13.1": {
        "Template Library & Standardization": "documents:template_list",
        "Rich Text & Collaborative Editing": "documents:draft_list",
        "Version Zero & Draft Management": "documents:draft_list",
        "Embedded Media & Objects": "documents:template_section_list",
        "Offline Authoring & Sync": "documents:draft_list",
    },
    # 13.2 Version Control & Revision Management
    "13.2": {
        "Automatic Version Numbering": "documents:document_version_list",
        "Check-in / Check-out Mechanism": "documents:document_lock_list",
        "Version Comparison & Diff View": "documents:document_version_compare",
        "Branching & Parallel Versions": "documents:document_branch_list",
        "Version History & Rollback": "documents:document_version_list",
        "Documents": "documents:document_list",
    },
    # 13.3 Document Approval & Review Workflow
    "13.3": {
        "Visual Workflow Designer": "documents:workflow_list",
        "Electronic Signature Capture": "documents:signature_list",
        "Delegation & Escalation Rules": "documents:approval_request_list",
        "Review Comments & Annotation": "documents:review_comment_list",
        "Approval Dashboard & Status Tracking": "documents:approval_dashboard",
    },
    # 13.4 Document Storage & Repository
    "13.4": {
        "Folder Hierarchy & Taxonomy": "documents:folder_list",
        "Cloud & On-Premises Deployment": "documents:storage_volume_list",
        "Storage Tiering & Optimization": "documents:storage_volume_list?tier=hot",
        "Document Linking & Relationships": "documents:relationship_list",
        "Bulk Upload & Import": "documents:batch_import_list",
    },
    # 13.5 Metadata & Indexing
    "13.5": {
        "Custom Metadata Schema": "documents:metadata_schema_list",
        "Auto-Tagging & AI Classification": "documents:document_ocr_job_list",
        "Full-Text Indexing & OCR": "documents:document_ocr_job_list",
        "Controlled Vocabulary & Thesauri": "documents:taxonomy_term_list",
        "Metadata Inheritance & Propagation": "documents:metadata_value_list",
    },
    # 13.6 Search & Discovery
    "13.6": {
        "Advanced Search & Filters": "documents:search_hub",
        "Faceted Search Navigation": "documents:search_hub",
        "Saved Searches & Alerts": "documents:document_saved_search_list",
        "Natural Language Query & AI Search": "documents:search_hub",
        "Search Analytics & Query Optimization": "documents:document_search_analytics",
        # Extra live leaves:
        "Search Alerts": "documents:document_search_alert_list",
        "Search Synonyms": "documents:document_search_synonym_list",
        "Search Query Logs": "documents:document_search_query_log_list",
    },
    # 13.7 Document Security & Access Control
    "13.7": {
        "Document-Level Permissions": "documents:permission_list",
        "Dynamic Watermarking": "documents:watermark_list",
        "DRM & Document Protection": "documents:drm_policy_list",
        "Data Loss Prevention (DLP)": "documents:dlp_policy_list",
        # Extra live leaves:
        "DLP Incidents": "documents:dlp_incident_list",
        "Secure Web Viewer": "documents:secure_viewer",
    },
    # 13.8 Collaboration & Sharing
    "13.8": {
        "Internal & External Sharing": "documents:collaboration_hub",
        "Real-Time Co-Authoring": "documents:coauthor_session_list",
        "Commenting & Annotation": "documents:review_comment_list",
        "Task Assignment & Document Review": "documents:document_task_list",
        "Activity Feed & Notifications": "documents:document_activity_list",
        # Extra live leaves:
        "Document Shares": "documents:document_share_list",
    },
    # 13.9 Records Management & Compliance
    "13.9": {
        "Records Classification & Retention": "documents:retention_schedule_list",
        "Records Declaration & Filing": "documents:record_declaration_list",
        "Legal Hold & eDiscovery": "documents:legal_hold_list",
        "Disposition & Destruction": "documents:destruction_certificate_list",
        "Compliance Framework Mapping": "documents:retention_schedule_list",
        # Extra live leaves:
        "Disposition Review Board": "documents:disposition_review_board",
        "Vital Records Register": "documents:vital_records_list",
    },
    # 13.10 Audit Trail & Reporting
    "13.10": {
        "Immutable Activity Logs": "documents:audit_trail_list",
        "Audit Report Generation": "documents:audit_report_list",
        "User Behavior Analytics": "documents:security_alert_list",
        "Document Lifecycle Reporting": "documents:document_lifecycle_dashboard",
        "Regulatory Audit Support": "documents:custody_export_list",
        # Extra live leaves:
        "Chain of Custody Packages": "documents:custody_export_list",
        "Audit Command Center": "documents:audit_dashboard",
    },

    # 13.11 Workflow Automation & BPM
    "13.11": {
        "Business Process Modeling": "documents:process_definition_list",
        "Document Routing & Distribution": "documents:routing_rule_list",
        "Conditional Logic & Business Rules": "documents:routing_rule_simulator",
        "Integration Triggers & Webhooks": "documents:webhook_trigger_list",
        "Process Performance Analytics": "documents:process_analytics_dashboard",
        # Extra live leaves:
        "Process Execution Instances": "documents:process_instance_list",
    },
    # 13.12 Integration & API Ecosystem
    "13.12": {
        "ERP Integration": "documents:external_record_link_list?external_system=sap",
        "CRM Connectivity": "documents:external_record_link_list?external_system=salesforce",
        "Email & Calendar Systems": "documents:external_connector_list?connector_family=email_calendar",
        "Cloud Storage Connectors": "documents:document_sync_job_list",
        "Custom API & SDK": "documents:document_api_app_list",
        # Extra live leaves:
        "External Connectors": "documents:external_connector_list",
        "External Record Links": "documents:external_record_link_list",
        "API & GraphQL Explorer": "documents:document_api_explorer",
        "Integration Hub": "documents:integration_hub",
    },
    # 13.13 Mobile Document Access. Each bullet maps to the page that actually holds it:
    # devices carry the native-app enrolment and the secure-container controls
    # (encryption, biometrics, corporate/personal separation, remote wipe), capture jobs
    # hold the camera-scan + OCR pipeline, approval actions hold one-tap approvals and
    # mobile signatures, and notifications hold the push/alert feed.
    "13.13": {
        "Native Mobile Apps": "documents:mobile_device_list",
        "Mobile Capture & Scanning": "documents:mobile_capture_job_list",
        "Mobile Approval & Signing": "documents:mobile_approval_action_list",
        "Push Notifications & Alerts": "documents:mobile_notification_list",
        "Secure Mobile Container": "documents:mobile_device_list?managed_mode=corporate",
    },
    # 13.14 Document Archival & Long-Term Preservation. Five NavERP.md bullets mapped to five
    # distinct pages (plus two extra operational leaves). External cloud WORM APIs, binary PDF/A
    # converters, TSA/blockchain submission, and scheduled sweeps are recorded metadata only.
    "13.14": {
        "Archive Policies & Automation": "documents:archive_policy_list",
        "Format Migration & Normalization": "documents:format_migration_job_list",
        "Digital Preservation Standards": "documents:archival_package_list",
        "WORM Storage & Tamper-Proofing": "documents:archival_worm_vault",
        "Retrieval & Rehydration": "documents:archive_retrieval_request_list",
        # Extra live leaves:
        "Archived Document Search": "documents:archival_search",
        "Preservation Health Dashboard": "documents:archival_dashboard",
    },

    # 13.15 Electronic Forms & Data Capture — all links point to staff-reachable 200 views (L32).
    # Token-gated public/kiosk intake & resume links are opened from form detail, never the sidebar.
    # Binary PDF/DOCX rendering, Service Worker offline sync, outbound email/SMS dispatch, and
    # scheduled SLA escalation daemons are NOT active (honest text/config metadata only).
    "13.15": {
        "Form Builder & Designer": "documents:electronic_form_list",
        "Electronic Form Submission": "documents:electronic_form_submission_list",
        "Form-Driven Document Generation": "documents:form_document_rule_list",
        "Form Workflow & Approval": "documents:form_approval_inbox",
        "Form Analytics & Reporting": "documents:electronic_form_analytics",
        # Extra live leaf:
        "Workflow Step Blueprints": "documents:form_workflow_step_list",
    },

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








    # NO sidebar key for `SpendClassificationRule`, the classification workbench or
    # `SpendReportSnapshot`, and each omission has its own reason. The RULE REGISTER is
    # configuration behind an analysis page (the `ReceiptTolerancePolicy` / `KpiTarget` rule) and
    # is reached from Category Spend Analysis and from the workbench. The WORKBENCH is the queue
    # that feeds that register, linked from the spend dashboard and from the rules list — it is a
    # working surface for one bullet, not a bullet of its own. A SNAPSHOT is a child of the report
    # that owns it and is listed on that report's detail page. None of the three is a NavERP.md
    # feature bullet, and this dict maps bullets to pages.
    # NO sidebar key for `IntegrationMessage`, `WebhookDelivery` or the exceptions cockpit, and each
    # omission has its own reason rather than one blanket one. The two LOGS are reached from the page
    # that uses them — the endpoint detail page's recent-messages panel and the subscription detail
    # page's recent-attempts panel, which deep-links `webhookdelivery_list?subscription=<pk>` — the
    # `ClientRateCardLine` / `ReorderRule` / `ReturnReason` / `MeterReading` / `PortalActivity` rule.
    # `integration_exceptions` is a REPORT over those messages rather than a NavERP.md feature
    # bullet, and this dict maps bullets to pages; it is linked from the endpoint list and from every
    # failed message. A sidebar entry per log and per report would list plumbing, not features.
}

_MODULE_RE = re.compile(r"^##\s+(\d+)\.\s+(.+?)\s*$")
_SUB_RE = re.compile(r"^###\s+(\d+\.\d+)\s+(.+?)\s*$")
_FEATURE_RE = re.compile(r"^\s*-\s+\*\*(.+?)\*\*")


@lru_cache(maxsize=1)
def parse_catalog():
    """Parse NavERP.md into [{num, title, submodules:[{num, title, features:[name]}]}].

    Cached for the process lifetime (the catalog is static at runtime). Returns [] if the
    file is missing so the sidebar degrades to just the Dashboard link.
    """
    path = os.path.join(settings.BASE_DIR, "NavERP.md")
    modules, current_mod, current_sub = [], None, None
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                mod = _MODULE_RE.match(line)
                if mod:
                    current_mod = {"num": mod.group(1), "title": mod.group(2).strip(), "submodules": []}
                    modules.append(current_mod)
                    current_sub = None
                    continue
                if current_mod is None:
                    continue
                sub = _SUB_RE.match(line)
                if sub:
                    current_sub = {"num": sub.group(1), "title": sub.group(2).strip(), "features": []}
                    current_mod["submodules"].append(current_sub)
                    continue
                feat = _FEATURE_RE.match(line)
                if feat and current_sub is not None:
                    current_sub["features"].append(feat.group(1).strip())
    except OSError:
        return []
    return modules


def resolve_nav(request):
    """Build the render-ready sidebar tree (Dashboard + Module → Sub-module → Feature)."""
    match = getattr(request, "resolver_match", None)
    current = getattr(match, "view_name", None) if match is not None else None
    current_get = getattr(request, "GET", None)

    sections = [{
        "kind": "link",
        "label": "Dashboard",
        "icon": "layout-dashboard",
        "href": _safe_reverse("dashboard:home"),
        "is_active": _is_active("dashboard:home", current),
    }]

    for mod in parse_catalog():
        mod_node = {
            "kind": "module",
            "label": f'{mod["num"]}. {mod["title"]}',
            "icon": MODULE_ICONS.get(int(mod["num"]), "circle"),
            "submodules": [],
            "open": False,
        }
        for sub in mod["submodules"]:
            live_map = LIVE_LINKS.get(sub["num"], {})
            features, used = [], set()
            for name in sub["features"]:
                url = live_map.get(name)
                features.append(_feature_node(name, url))
                if url:
                    used.add(name)
            # Extra built pages not present as NavERP.md bullets.
            for name, url in live_map.items():
                if name not in used:
                    features.append(_feature_node(name, url))

            # "Most-specific match wins" within the sub-module: the bullet whose ?query best matches
            # the current request is highlighted (only it), so sibling bullets sharing one route but
            # differing by ?query no longer all light up together (e.g. 3.5's status filters, 2.15's
            # ?category= integrations). Ties on the same score (identical hrefs, or #fragment-only
            # differences the server can't see) still co-highlight — that's unavoidable, not a bug.
            _mark_active(features, current, current_get)

            sub_open = any(f["is_active"] for f in features)
            mod_node["submodules"].append({
                "label": f'{sub["num"]} {sub["title"]}',
                "features": features,
                "open": sub_open,
            })
            if sub_open:
                mod_node["open"] = True
        sections.append(mod_node)
    return sections


def _feature_node(name, url):
    href = _safe_reverse(url) if url else None
    # ``url`` (with its ?query/#fragment suffix) is kept for the active-scoring pass; ``is_active``
    # is filled in by ``_mark_active`` once all the sub-module's features are known.
    return {"label": name, "url": url, "href": href, "live": href is not None, "is_active": False}


def _mark_active(features, current, current_get):
    """Flag the active feature(s) in one sub-module by "most-specific match wins": score each
    feature against the current route + query string, then mark the highest scorers active. A
    route-only (or #fragment) bullet scores 0; a ``?query`` bullet whose params all match the
    request scores by the number of params (so it beats the bare route on its filtered page) and a
    bullet whose query conflicts with the request is disqualified."""
    scores = [_match_score(f["url"], current, current_get) for f in features]
    best = max((s for s in scores if s >= 0), default=-1)
    for feat, score in zip(features, scores):
        feat["is_active"] = best >= 0 and score == best


def _route_name(url_name):
    """Strip an optional ``?query`` / ``#fragment`` suffix, returning just the route name."""
    cut = len(url_name)
    for sep in ("?", "#"):
        i = url_name.find(sep)
        if i != -1:
            cut = min(cut, i)
    return url_name[:cut], url_name[cut:]


# A route-match strength larger than any namespaced base-name length, so an EXACT route match always
# outscores a sub-route (prefix) match — and so a longer (more specific) entity prefix outscores a
# shorter one without an action allowlist to maintain.
_EXACT_ROUTE = 1_000_000


def _route_score(url_name, current):
    """Route-match strength of a feature's route against the current view, ignoring ``?query``/
    ``#fragment``:

      * ``-1``            — no match.
      * ``len(base)``     — ``current`` is a CRUD/secondary sub-route of this list (e.g. ``..._detail``,
                            ``..._edit``, ``..._import``). Scored by base length so the **longest**
                            (most specific) prefix wins: on ``payment_term_detail`` the
                            ``payment_term_list`` bullet (longer base) beats the ``payment_list`` one.
      * ``_EXACT_ROUTE``  — an exact route match, which always beats any sub-route. So a page that has
                            its own bullet (``payment_schedule``, ``budget_variance``,
                            ``employee_document_list``) is never co-highlighted by a sibling list whose
                            name it merely shares a prefix with.
    """
    if not url_name or not current:
        return -1
    name, _ = _route_name(url_name)
    if current == name:
        return _EXACT_ROUTE
    base = name[:-5] if name.endswith("_list") else name
    if current.startswith(base + "_"):
        return len(base)
    return -1


def _is_active(url_name, current):
    """True if `current` is this route or a sub-route of it (ignoring any ``?query``/``#fragment``).
    Coarse route-gate used directly for the single Dashboard top-link; sub-module bullets get the
    finer ``_match_score`` / ``_mark_active`` precision (exact beats a prefix, longest prefix wins,
    and ``?query`` siblings are disambiguated against the request's query string)."""
    return _route_score(url_name, current) >= 0


def _match_score(url_name, current, current_get):
    """Score a feature's ``url`` against the current request for the "most-specific match wins" pass.

    ``-1`` when the route doesn't match OR a ``?query`` param the bullet pins conflicts with / is
    absent from ``request.GET`` (disqualified). Otherwise the route-match strength from
    ``_route_score`` (exact ≫ longest sub-route prefix) plus the number of ``?query`` params the
    bullet pins that the request satisfies — so a filter bullet beats the bare route on its own
    filtered page, an exact route beats a sub-route, and a longer entity prefix beats a shorter one.
    Route-only and ``#fragment`` bullets carry no query, so siblings differing only by fragment (the
    2.1 dashboard widgets) or by an identical href tie and co-highlight — unavoidable, not a bug."""
    base_score = _route_score(url_name, current)
    if base_score < 0:
        return -1
    _, suffix = _route_name(url_name)
    if not suffix.startswith("?"):
        return base_score  # route-only or #fragment — the baseline match
    params = parse_qsl(suffix[1:])
    if not params:
        return base_score
    if current_get is None:
        return -1  # the bullet pins a filter but we can't see the request's query → not the active one
    for key, value in params:
        if current_get.get(key) != value:
            return -1  # this filtered bullet doesn't describe the current page
    return base_score + len(params)


def _safe_reverse(url_name):
    """Reverse a ``namespace:name`` route. Supports an optional ``?query`` and/or ``#fragment``
    suffix so a feature can deep-link to a filtered view or a section of an already-built page
    (e.g. the dashboard widgets, or the integrations list scoped to one category)."""
    if not url_name:
        return None
    name, suffix = _route_name(url_name)
    try:
        href = reverse(name)
    except NoReverseMatch:
        return None
    return href + suffix
