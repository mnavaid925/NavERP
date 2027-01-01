import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.models import (
    BusinessRule,
    ConnectorDefinition,
    ConsentPurpose,
    ConsentRecord,
    NotificationRule,
    NotificationTemplate,
    OrgUnit,
    Party,
    Tenant,
    WorkflowDefinition,
)
from apps.documents.models import (
    AuditReportDefinition,
    ChainOfCustodyExport,
    CoauthorSession,
    DestructionCertificate,
    DlpIncident,
    DlpPolicy,
    Document,
    DocumentAccessPermission,
    DocumentActivity,
    DocumentApprovalRequest,
    DocumentApprovalWorkflow,
    DocumentAuditTrail,
    DocumentBatchImport,
    DocumentBranch,
    DocumentDraft,
    DocumentDrmPolicy,
    DocumentExternalConnector,
    DocumentFolder,
    DocumentLegalHold,
    DocumentLock,
    DocumentMetadataValue,
    DocumentOcrJob,
    DocumentProcessDefinition,
    DocumentProcessInstance,
    DocumentRelationship,
    DocumentReviewComment,
    DocumentRoutingRule,
    DocumentSavedSearch,
    DocumentSearchAlert,
    DocumentSearchQueryLog,
    DocumentSearchSynonym,
    DocumentSecurityAlert,
    DocumentShare,
    DocumentSignature,
    DocumentSyncJob,
    DocumentTask,
    DocumentTemplate,
    DocumentVersion,
    DocumentWebhookTrigger,
    DocumentApiApp,
    DraftCollaboration,
    ExternalRecordLink,
    MetadataSchema,
    MobileApprovalAction,
    MobileCaptureJob,
    MobileDevice,
    MobileNotification,
    ArchivePolicy,
    ArchivalPackage,
    ClmClause,
    ClmContract,
    ClmNegotiationRound,
    ClmObligation,
    ElectronicForm,
    ElectronicFormSubmission,
    FormatMigrationJob,
    FormDocumentRule,
    FormWorkflowStep,
    ArchiveRetrievalRequest,
    RecordDeclaration,
    RetentionSchedule,
    StorageVolume,
    TaxonomyTerm,
    TemplateSection,
    WatermarkPolicy,
)
from apps.documents.views._helpers import count_words


class Command(BaseCommand):
    help = "Seed demo data for the Document Management System (DMS) module"

    def add_arguments(self, parser):
        parser.add_argument(
            "--flush",
            action="store_true",
            help="Delete existing documents module data before seeding",
        )

    def handle(self, *args, **options):
        if options.get("flush"):
            self.stdout.write("Flushing documents module data...")
            ClmObligation.objects.all().delete()
            ClmNegotiationRound.objects.all().delete()
            ClmContract.objects.all().delete()
            ClmClause.objects.all().delete()
            FormWorkflowStep.objects.all().delete()
            FormDocumentRule.objects.all().delete()
            ElectronicFormSubmission.objects.all().delete()
            ElectronicForm.objects.all().delete()
            ArchiveRetrievalRequest.objects.all().delete()
            FormatMigrationJob.objects.all().delete()
            ArchivalPackage.objects.all().delete()
            ArchivePolicy.objects.all().delete()
            MobileNotification.objects.all().delete()
            MobileApprovalAction.objects.all().delete()
            MobileCaptureJob.objects.all().delete()
            MobileDevice.objects.all().delete()
            DocumentApiApp.objects.all().delete()
            DocumentSyncJob.objects.all().delete()
            ExternalRecordLink.objects.all().delete()
            DocumentExternalConnector.objects.all().delete()
            DocumentWebhookTrigger.objects.all().delete()
            DocumentProcessInstance.objects.all().delete()
            DocumentRoutingRule.objects.all().delete()
            DocumentProcessDefinition.objects.all().delete()
            ChainOfCustodyExport.objects.all().delete()
            DocumentSecurityAlert.objects.all().delete()
            AuditReportDefinition.objects.all().delete()
            DocumentAuditTrail.objects.all().delete()
            DestructionCertificate.objects.all().delete()
            DocumentLegalHold.objects.all().delete()
            RecordDeclaration.objects.all().delete()
            RetentionSchedule.objects.all().delete()
            DocumentActivity.objects.all().delete()
            DocumentTask.objects.all().delete()
            CoauthorSession.objects.all().delete()
            DocumentShare.objects.all().delete()
            DlpIncident.objects.all().delete()
            DlpPolicy.objects.all().delete()
            DocumentDrmPolicy.objects.all().delete()
            WatermarkPolicy.objects.all().delete()
            DocumentAccessPermission.objects.all().delete()
            DocumentSearchAlert.objects.all().delete()
            DocumentSavedSearch.objects.all().delete()
            DocumentSearchSynonym.objects.all().delete()
            DocumentSearchQueryLog.objects.all().delete()
            DocumentOcrJob.objects.all().delete()
            DocumentMetadataValue.objects.all().delete()
            TaxonomyTerm.objects.all().delete()
            MetadataSchema.objects.all().delete()
            DocumentRelationship.objects.all().delete()
            DocumentBatchImport.objects.all().delete()
            DocumentFolder.objects.all().delete()
            StorageVolume.objects.all().delete()
            DocumentReviewComment.objects.all().delete()
            DocumentSignature.objects.all().delete()
            DocumentApprovalRequest.objects.all().delete()
            DocumentApprovalWorkflow.objects.all().delete()
            DraftCollaboration.objects.all().delete()
            DocumentDraft.objects.all().delete()
            TemplateSection.objects.all().delete()
            DocumentTemplate.objects.all().delete()
            DocumentLock.objects.all().delete()
            DocumentBranch.objects.all().delete()
            DocumentVersion.objects.all().delete()
            Document.objects.all().delete()
            self.stdout.write(self.style.SUCCESS("Documents module data flushed successfully."))

        User = get_user_model()
        tenants = Tenant.objects.all()

        if not tenants.exists():
            self.stdout.write(self.style.WARNING("No tenants found in database. Run seed_core and seed_accounts first."))
            return

        for tenant in tenants:
            user = (
                User.objects.filter(tenant=tenant, username__icontains="admin").first()
                or User.objects.filter(tenant=tenant).first()
            )
            org_unit = OrgUnit.objects.filter(tenant=tenant).first()
            party = Party.objects.filter(tenant=tenant).first()

            if not user:
                self.stdout.write(self.style.WARNING(f"No user found for tenant '{tenant.slug}'. Skipping."))
                continue

            with transaction.atomic():
                # ---------------------------------------------------------
                # 13.1 Authoring Demo Data
                # ---------------------------------------------------------
                if not DocumentTemplate.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding Document Authoring records for tenant '{tenant.slug}'...")

                    sop_content = (
                        "# Standard Operating Procedure: {{sop_title}}\n\n"
                        "Organization: {{company_name}}\n"
                        "Author: {{author_name}}\n\n"
                        "## 1. Purpose & Scope\n"
                        "This SOP defines the standardized operational protocol for production execution.\n\n"
                        "## 2. Responsibilities\n"
                        "All authorized departmental staff must adhere to the steps outlined herein.\n"
                    )
                    sop_tmpl = DocumentTemplate.objects.create(
                        tenant=tenant,
                        name="Standard Operating Procedure (SOP) Master",
                        template_type="sop",
                        category="operations",
                        description="Standardized corporate procedure template with locked typography and mandatory sections.",
                        content=sop_content,
                        version="1.0",
                        is_active=True,
                        is_locked=True,
                        target_org_unit=org_unit,
                        owner=user,
                        available_tokens={
                            "company_name": "Official Legal Entity Name",
                            "sop_title": "Procedure Title Heading",
                            "author_name": "Primary Document Author",
                        },
                    )

                    nda_content = (
                        "# Mutual Non-Disclosure Agreement\n\n"
                        "Between: {{company_name}}\n"
                        "And: {{party_name}}\n\n"
                        "Effective Date: {{effective_date}}\n\n"
                        "1. Confidential Information\n"
                        "The parties agree that all proprietary documentation disclosed shall remain confidential for 5 years.\n"
                    )
                    nda_tmpl = DocumentTemplate.objects.create(
                        tenant=tenant,
                        name="Mutual Non-Disclosure Agreement (NDA)",
                        template_type="contract",
                        category="legal",
                        description="Standard legal confidentiality agreement with locked boilerplate clauses.",
                        content=nda_content,
                        version="2.0",
                        is_active=True,
                        is_locked=True,
                        target_org_unit=org_unit,
                        owner=user,
                        available_tokens={
                            "company_name": "Company Legal Name",
                            "party_name": "Counterparty Legal Name",
                            "effective_date": "Contract Effective Date",
                        },
                    )

                    memo_tmpl = DocumentTemplate.objects.create(
                        tenant=tenant,
                        name="Corporate Policy & Governance Memo",
                        template_type="memo",
                        category="hr",
                        description="Internal policy memo template for executive communications and HR circulars.",
                        content="MEMORANDUM\n\nTO: {{recipient_dept}}\nFROM: Executive Management\nDATE: {{memo_date}}\nSUBJECT: {{policy_subject}}\n\nPlease review the attached corporate guidelines.",
                        version="1.0",
                        is_active=True,
                        is_locked=False,
                        target_org_unit=org_unit,
                        owner=user,
                        available_tokens={
                            "recipient_dept": "Target Recipient Department",
                            "memo_date": "Date of Memorandum Issuance",
                            "policy_subject": "Policy Topic Title",
                        },
                    )

                    # Template Sections
                    TemplateSection.objects.create(
                        tenant=tenant,
                        template=sop_tmpl,
                        title="Section 1: Purpose, Scope and Applicable Standards",
                        section_type="body_section",
                        content="All operations conducted under this procedure must conform to ISO 9001 quality management guidelines.",
                        order=10,
                        is_locked=True,
                        is_mandatory=True,
                    )

                    TemplateSection.objects.create(
                        tenant=tenant,
                        template=sop_tmpl,
                        title="Section 2: Execution Protocol & Steps",
                        section_type="body_section",
                        content="1. Inspect equipment baseline calibration.\n2. Verify environmental temperature and humidity.\n3. Execute processing sequence.\n4. Log parameters in batch record.",
                        order=20,
                        is_locked=False,
                        is_mandatory=True,
                    )

                    TemplateSection.objects.create(
                        tenant=tenant,
                        template=nda_tmpl,
                        title="Clause 3: Non-Disclosure Obligations and Remedies",
                        section_type="boilerplate",
                        content="The Receiving Party shall protect the Disclosing Party's Confidential Information with at least the degree of care it uses for its own sensitive data, but no less than reasonable care.",
                        order=10,
                        is_locked=True,
                        is_mandatory=True,
                    )

                    TemplateSection.objects.create(
                        tenant=tenant,
                        template=None,
                        title="Standard Corporate Legal Disclaimer",
                        section_type="disclaimer",
                        content="This communication contains confidential and privileged information intended solely for the recipient.",
                        order=100,
                        is_locked=True,
                        is_mandatory=False,
                    )

                    # Document Drafts
                    draft1_text = (
                        "# Standard Operating Procedure: Incoming Raw Material Sampling\n\n"
                        f"Organization: {tenant.name}\n"
                        f"Author: {user.get_full_name() or user.username}\n\n"
                        "## 1. Purpose & Scope\n"
                        "This SOP governs incoming lot sampling across chemical, electronic, and packaging inventory streams.\n\n"
                        "## 2. Responsibilities\n"
                        "QC Technicians must verify Certificates of Analysis prior to unloading.\n"
                        "Samples must be drawn within 24 hours of warehouse arrival.\n"
                    )
                    draft1 = DocumentDraft.objects.create(
                        tenant=tenant,
                        template=sop_tmpl,
                        title="SOP: Incoming Raw Material Quality Sampling",
                        document_type="sop",
                        status="draft",
                        draft_version="0.1",
                        content=draft1_text,
                        content_format="markdown",
                        author=user,
                        department=org_unit,
                        word_count=count_words(draft1_text),
                        sync_status="synced",
                    )

                    draft2_text = (
                        "# Mutual Non-Disclosure Agreement\n\n"
                        f"Between: {tenant.name}\n"
                        f"And: {party.name if party else 'Acme Vendor Partner'}\n\n"
                        "Effective Date: 2026-11-22\n\n"
                        "1. Confidential Information\n"
                        "The parties agree that all proprietary documentation disclosed shall remain confidential for 5 years.\n"
                        "Notice period for breach notifications shall be within 30 calendar days.\n"
                    )
                    draft2 = DocumentDraft.objects.create(
                        tenant=tenant,
                        template=nda_tmpl,
                        title=f"NDA: {tenant.name} & Partner Alliance",
                        document_type="contract",
                        status="in_review",
                        draft_version="0.2",
                        content=draft2_text,
                        content_format="markdown",
                        author=user,
                        department=org_unit,
                        related_party=party,
                        word_count=count_words(draft2_text),
                        sync_status="synced",
                    )

                    draft3_text = (
                        "MEMORANDUM\n\n"
                        "TO: Information Technology & Operations\n"
                        "FROM: Security & Compliance Committee\n"
                        "DATE: 2026-11-22\n"
                        "SUBJECT: Multi-Factor Authentication & Remote Session Protocols\n\n"
                        "Please be advised that all hybrid and remote staff members must activate hardware tokens by month end.\n"
                    )
                    draft3 = DocumentDraft.objects.create(
                        tenant=tenant,
                        template=memo_tmpl,
                        title="Policy Memo: Information Security & Remote Access Standards",
                        document_type="memo",
                        status="ready_for_promotion",
                        draft_version="0.9",
                        content=draft3_text,
                        content_format="plain",
                        author=user,
                        department=org_unit,
                        word_count=count_words(draft3_text),
                        sync_status="synced",
                    )

                    # Draft Collaboration
                    DraftCollaboration.objects.create(
                        tenant=tenant,
                        draft=draft1,
                        entry_type="comment",
                        status="open",
                        author=user,
                        section_anchor="Section 2: Responsibilities",
                        comment_text="Ensure inspection sampling plan references ISO 2859-1 General Inspection Level II.",
                    )

                    DraftCollaboration.objects.create(
                        tenant=tenant,
                        draft=draft2,
                        entry_type="suggestion",
                        status="open",
                        author=user,
                        section_anchor="Clause 1: Confidential Information",
                        selected_text="within 30 calendar days",
                        replacement_text="within 10 business days",
                        comment_text="Align breach notification window with corporate legal SLA.",
                    )

                    DraftCollaboration.objects.create(
                        tenant=tenant,
                        draft=draft3,
                        entry_type="track_change",
                        status="accepted",
                        author=user,
                        section_anchor="Subject Paragraph",
                        selected_text="all remote employees",
                        replacement_text="all hybrid and remote staff members",
                        comment_text="Broaden scope to explicitly include hybrid workers.",
                        resolved_by=user,
                        resolved_at=timezone.now(),
                    )

                # ---------------------------------------------------------
                # 13.2 Version Control & Revision Management Demo Data
                # ---------------------------------------------------------
                if not Document.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding Version Control records for tenant '{tenant.slug}'...")

                    # Document 1: Enterprise SOP Master (Published, Semantic Scheme)
                    doc1 = Document.objects.create(
                        tenant=tenant,
                        title="Enterprise Standard Operating Procedure Master",
                        document_type="sop",
                        classification="internal",
                        status="published",
                        versioning_scheme="semantic",
                        current_version_label="1.2.0",
                        current_version_no=3,
                        owner=user,
                        department=org_unit,
                        description="Core quality assurance and standard operating protocol for manufacturing line calibration.",
                    )

                    v1_text = (
                        "Section 1: Operating Protocols & Safety Baseline\n"
                        "1.1 Technicians must calibrate pressure gauges daily.\n"
                        "1.2 Wear Level 2 PPE in high-voltage cleanrooms.\n\n"
                        "Section 2: Maintenance Schedules\n"
                        "2.1 Monthly filter change-outs."
                    )
                    ver1 = DocumentVersion.objects.create(
                        tenant=tenant,
                        document=doc1,
                        version_label="1.0.0",
                        major_number=1,
                        minor_number=0,
                        patch_number=0,
                        version_type="major",
                        status="superseded",
                        is_official=False,
                        change_summary="Initial publication of enterprise SOP",
                        extracted_text=v1_text,
                        file_name="Enterprise_SOP_v1.0.0.pdf",
                        file_size=1048576,
                        mime_type="application/pdf",
                        author=user,
                    )

                    v2_text = (
                        "Section 1: Operating Protocols & Safety Baseline\n"
                        "1.1 Technicians must calibrate pressure gauges twice daily.\n"
                        "1.2 Wear Level 2 PPE in high-voltage cleanrooms.\n"
                        "1.3 Log temperature recordings hourly.\n\n"
                        "Section 2: Maintenance Schedules\n"
                        "2.1 Bi-weekly filter change-outs and sanitation."
                    )
                    ver2 = DocumentVersion.objects.create(
                        tenant=tenant,
                        document=doc1,
                        version_label="1.1.0",
                        major_number=1,
                        minor_number=1,
                        patch_number=0,
                        version_type="minor",
                        status="superseded",
                        is_official=False,
                        change_summary="Added hourly temperature recordings and increased filter cycle",
                        extracted_text=v2_text,
                        file_name="Enterprise_SOP_v1.1.0.pdf",
                        file_size=1153433,
                        mime_type="application/pdf",
                        author=user,
                    )

                    v3_text = (
                        "Section 1: Operating Protocols & Safety Baseline\n"
                        "1.1 Technicians must calibrate pressure gauges twice daily using digital telemetry.\n"
                        "1.2 Wear Level 3 PPE in high-voltage cleanrooms.\n"
                        "1.3 Log temperature recordings hourly via SCADA.\n\n"
                        "Section 2: Maintenance Schedules\n"
                        "2.1 Weekly filter change-outs and certified HEPA sanitation."
                    )
                    ver3 = DocumentVersion.objects.create(
                        tenant=tenant,
                        document=doc1,
                        version_label="1.2.0",
                        major_number=1,
                        minor_number=2,
                        patch_number=0,
                        version_type="minor",
                        status="approved",
                        is_official=True,
                        change_summary="Updated calibration telemetry and HEPA sanitation compliance",
                        extracted_text=v3_text,
                        file_name="Enterprise_SOP_v1.2.0.pdf",
                        file_size=1258291,
                        mime_type="application/pdf",
                        author=user,
                    )

                    # Resolved lock on Document 1
                    DocumentLock.objects.create(
                        tenant=tenant,
                        document=doc1,
                        base_version=ver2,
                        locked_by=user,
                        lock_type="exclusive",
                        status="checked_in",
                        checkout_note="Routine revision to include SCADA and telemetry guidelines",
                        unlocked_at=timezone.now(),
                        unlocked_by=user,
                    )

                    # Active Branch on Document 1
                    DocumentBranch.objects.create(
                        tenant=tenant,
                        document=doc1,
                        name="Quarantine-Spike-2027",
                        base_version=ver3,
                        branch_type="what_if",
                        status="active",
                        created_by=user,
                        description="Simulation branch evaluating automated robotic quarantine bypass protocol.",
                    )

                    # Document 2: Mutual NDA Master (Published, Major.Minor Scheme, Currently Checked Out)
                    doc2 = Document.objects.create(
                        tenant=tenant,
                        title="Mutual Non-Disclosure Agreement (NDA) Master",
                        document_type="contract",
                        classification="confidential",
                        status="published",
                        versioning_scheme="major_minor",
                        current_version_label="2.0",
                        current_version_no=2,
                        owner=user,
                        department=org_unit,
                        is_locked=True,
                        locked_by=user,
                        locked_at=timezone.now(),
                        description="Standard corporate reciprocal confidentiality and proprietary trade secret agreement.",
                    )

                    nda_v1_text = (
                        "Article 1: Confidentiality Obligations\n"
                        "Both parties agree to hold confidential information in strict confidence for three (3) years.\n\n"
                        "Article 2: Jurisdiction\n"
                        "Disputes shall be settled under the laws of the State of Delaware."
                    )
                    nda_ver1 = DocumentVersion.objects.create(
                        tenant=tenant,
                        document=doc2,
                        version_label="1.0",
                        major_number=1,
                        minor_number=0,
                        patch_number=0,
                        version_type="major",
                        status="superseded",
                        is_official=False,
                        change_summary="Original 3-year mutual NDA template",
                        extracted_text=nda_v1_text,
                        file_name="Mutual_NDA_v1.0.pdf",
                        file_size=524288,
                        mime_type="application/pdf",
                        author=user,
                    )

                    nda_v2_text = (
                        "Article 1: Confidentiality Obligations\n"
                        "Both parties agree to hold confidential information in strict confidence for five (5) years.\n"
                        "Article 1.1: GDPR & Data Privacy Safeguards apply to all shared personally identifiable data.\n\n"
                        "Article 2: Jurisdiction\n"
                        "Disputes shall be settled by binding arbitration under AAA rules."
                    )
                    nda_ver2 = DocumentVersion.objects.create(
                        tenant=tenant,
                        document=doc2,
                        version_label="2.0",
                        major_number=2,
                        minor_number=0,
                        patch_number=0,
                        version_type="major",
                        status="approved",
                        is_official=True,
                        change_summary="Extended term to 5 years, AAA arbitration, and GDPR clauses",
                        extracted_text=nda_v2_text,
                        file_name="Mutual_NDA_v2.0.pdf",
                        file_size=629145,
                        mime_type="application/pdf",
                        author=user,
                    )

                    # Active Lock on Document 2
                    DocumentLock.objects.create(
                        tenant=tenant,
                        document=doc2,
                        base_version=nda_ver2,
                        locked_by=user,
                        lock_type="exclusive",
                        status="active",
                        checkout_note="Drafting cross-border EU-US data privacy framework addendum",
                    )

                    # Document 3: Technical Architecture Specification (In Review, Semantic Scheme)
                    doc3 = Document.objects.create(
                        tenant=tenant,
                        title="Technical Architecture & Cloud Topology Specification",
                        document_type="specification",
                        classification="restricted",
                        status="in_review",
                        versioning_scheme="semantic",
                        current_version_label="0.9.1",
                        current_version_no=2,
                        owner=user,
                        department=org_unit,
                        description="Comprehensive microservice topology, queueing infrastructure, and network segmentation plan.",
                    )

                    spec_v1_text = (
                        "Architecture Overview:\n"
                        "- Primary Database: MariaDB Cluster\n"
                        "- In-memory Cache: Standalone Redis\n"
                        "- Asynchronous Worker: Single Celery worker instance"
                    )
                    spec_ver1 = DocumentVersion.objects.create(
                        tenant=tenant,
                        document=doc3,
                        version_label="0.9.0",
                        major_number=0,
                        minor_number=9,
                        patch_number=0,
                        version_type="minor",
                        status="superseded",
                        is_official=False,
                        change_summary="Initial infrastructure topology draft",
                        extracted_text=spec_v1_text,
                        file_name="Cloud_Architecture_v0.9.0.docx",
                        file_size=2097152,
                        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        author=user,
                    )

                    spec_v2_text = (
                        "Architecture Overview:\n"
                        "- Primary Database: MariaDB High-Availability Galera Cluster\n"
                        "- In-memory Cache: Redis Sentinel HA Trio\n"
                        "- Asynchronous Worker: Autoscaling Celery worker pools with Flower monitoring"
                    )
                    spec_ver2 = DocumentVersion.objects.create(
                        tenant=tenant,
                        document=doc3,
                        version_label="0.9.1",
                        major_number=0,
                        minor_number=9,
                        patch_number=1,
                        version_type="patch",
                        status="pending_review",
                        is_official=False,
                        change_summary="Upgraded cache and worker architecture to HA cluster specifications",
                        extracted_text=spec_v2_text,
                        file_name="Cloud_Architecture_v0.9.1.docx",
                        file_size=2306867,
                        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        author=user,
                    )

                    # Merged Branch on Document 3
                    DocumentBranch.objects.create(
                        tenant=tenant,
                        document=doc3,
                        name="Feature-Kubernetes-Orchestration",
                        base_version=spec_ver1,
                        branch_type="variant",
                        status="merged",
                        created_by=user,
                        merged_at=timezone.now(),
                        description="Evaluation of Helm charts and container orchestration topologies (merged into 0.9.1).",
                    )

                # ---------------------------------------------------------
                # 13.3 Approval & Review Workflow Demo Data
                # ---------------------------------------------------------
                if not DocumentApprovalWorkflow.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding Document Approval Workflow records for tenant '{tenant.slug}'...")

                    doc_target = Document.objects.filter(tenant=tenant).first()
                    doc_ver_target = DocumentVersion.objects.filter(tenant=tenant, document=doc_target).first() if doc_target else None

                    if doc_target:
                        # 1. In-Progress Sequential Approval Workflow
                        wf1 = DocumentApprovalWorkflow.objects.create(
                            tenant=tenant,
                            document=doc_target,
                            version=doc_ver_target,
                            title="Standard Operating Procedure (SOP) Regulatory Sign-Off",
                            workflow_type="sequential",
                            status="pending",
                            urgency="high",
                            current_stage=1,
                            total_stages=2,
                            target_turnaround_hours=48,
                            initiator=user,
                            department=org_unit,
                            due_date=timezone.now() + timezone.timedelta(days=2),
                            requires_all_comments_resolved=True,
                            allow_emergency_bypass=True,
                            definition_json='{"nodes":[{"id":"start","label":"Draft"},{"id":"stage1","label":"QA Review"},{"id":"stage2","label":"Executive Signoff"}]}',
                        )

                        req1 = DocumentApprovalRequest.objects.create(
                            tenant=tenant,
                            workflow=wf1,
                            stage_number=1,
                            stage_name="QA & Regulatory Compliance Audit",
                            stage_type="sequential",
                            order=1,
                            approver=user,
                            status="approved",
                            decided_at=timezone.now(),
                            decision_comments="Verified all procedural steps comply with ISO 9001:2015 and current GMP standards.",
                        )

                        req2 = DocumentApprovalRequest.objects.create(
                            tenant=tenant,
                            workflow=wf1,
                            stage_number=2,
                            stage_name="Executive Management Sign-Off",
                            stage_type="final_signoff",
                            order=1,
                            approver=user,
                            status="pending",
                            due_date=timezone.now() + timezone.timedelta(days=2),
                        )

                        # 2. Approved Parallel Workflow
                        wf2 = DocumentApprovalWorkflow.objects.create(
                            tenant=tenant,
                            document=doc_target,
                            version=doc_ver_target,
                            title="Vendor Master Services Agreement Executive Approval",
                            workflow_type="parallel",
                            status="approved",
                            urgency="medium",
                            current_stage=1,
                            total_stages=1,
                            target_turnaround_hours=72,
                            initiator=user,
                            department=org_unit,
                            completed_at=timezone.now(),
                            requires_all_comments_resolved=False,
                            allow_emergency_bypass=False,
                        )

                        req3 = DocumentApprovalRequest.objects.create(
                            tenant=tenant,
                            workflow=wf2,
                            stage_number=1,
                            stage_name="Legal & Corporate Risk Sign-Off",
                            stage_type="parallel_all",
                            order=1,
                            approver=user,
                            status="approved",
                            decided_at=timezone.now(),
                            decision_comments="Commercial terms and indemnity provisions accepted.",
                        )

                        # 3. Electronic Signatures
                        sig1 = DocumentSignature.objects.create(
                            tenant=tenant,
                            document=doc_target,
                            version=doc_ver_target,
                            approval_request=req1,
                            signer=user,
                            signer_name="Dr. Eleanor Vance",
                            signer_title="VP of Quality & Regulatory Affairs",
                            signer_email="eleanor.vance@example.com",
                            signature_type="digital_cert",
                            signature_meaning="approval",
                            document_checksum="d2c3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3",
                            certificate_serial="US-FDA-PKI-2026-994821",
                            is_valid=True,
                        )

                        sig2 = DocumentSignature.objects.create(
                            tenant=tenant,
                            document=doc_target,
                            version=doc_ver_target,
                            signer=user,
                            signer_name="Marcus Sterling",
                            signer_title="Chief Technology Officer",
                            signer_email="marcus.sterling@example.com",
                            signature_type="click_to_sign",
                            signature_meaning="authorship",
                            document_checksum="a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2",
                            is_valid=True,
                        )

                        # 4. Review Comments & Markup Annotations
                        comm1 = DocumentReviewComment.objects.create(
                            tenant=tenant,
                            document=doc_target,
                            version=doc_ver_target,
                            workflow=wf1,
                            author=user,
                            annotation_type="redline",
                            page_number=2,
                            coordinate_ref="150,220,400,60",
                            selected_text="Production batch release cycle turnaround target of 4 hours",
                            content="Please clarify whether emergency expedited protocols are covered by this release threshold.",
                            status="open",
                            is_blocking=True,
                        )

                        comm2 = DocumentReviewComment.objects.create(
                            tenant=tenant,
                            document=doc_target,
                            version=doc_ver_target,
                            workflow=wf1,
                            author=user,
                            annotation_type="highlight",
                            page_number=4,
                            coordinate_ref="100,500,300,40",
                            selected_text="Audit log and revision history retention floor: 7 years minimum",
                            content="Verified against corporate archival standard.",
                            status="resolved",
                            is_blocking=False,
                            resolved_by=user,
                            resolved_at=timezone.now(),
                            resolution_notes="Confirmed compliant with regulatory retention baseline.",
                        )

                        DocumentReviewComment.objects.create(
                            tenant=tenant,
                            document=doc_target,
                            version=doc_ver_target,
                            workflow=wf1,
                            author=user,
                            annotation_type="inline_comment",
                            page_number=2,
                            parent=comm1,
                            content="Agreed, we will explicitly detail the expedited batch protocol in Section 2.3.",
                            status="open",
                            is_blocking=False,
                        )

                # ---------------------------------------------------------
                # 13.4 Document Storage & Repository Demo Data
                # ---------------------------------------------------------
                if not StorageVolume.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding Document Storage & Repository records for tenant '{tenant.slug}'...")

                    # 1. Storage Volumes
                    vol1 = StorageVolume.objects.create(
                        tenant=tenant,
                        name="Primary NVMe High-Performance Store",
                        code="VOL-HOT-01",
                        backend_type="local_filesystem",
                        tier="hot",
                        base_path="/var/nav_erp/storage/hot_tier",
                        region="us-east-1",
                        max_capacity_bytes=107374182400,  # 100 GB
                        utilized_bytes=21474836480,       # 20 GB
                        warning_threshold_pct=85,
                        is_default=True,
                        is_active=True,
                        compression_type="none",
                        deduplication_enabled=True,
                        encryption_type="aes_256",
                        description="Primary low-latency local SSD volume for active document authoring, revisions, and approval workflows.",
                    )

                    vol2 = StorageVolume.objects.create(
                        tenant=tenant,
                        name="AWS S3 Standard Object Repository",
                        code="VOL-S3-01",
                        backend_type="s3_compatible",
                        tier="warm",
                        base_path="nav-erp-dms-standard",
                        region="us-east-1",
                        endpoint_url="https://s3.us-east-1.amazonaws.com",
                        max_capacity_bytes=536870912000,  # 500 GB
                        utilized_bytes=53687091200,       # 50 GB
                        warning_threshold_pct=85,
                        is_default=False,
                        is_active=True,
                        compression_type="zstandard",
                        deduplication_enabled=True,
                        encryption_type="kms_managed",
                        rollover_volume=vol1,
                        description="Warm cloud object repository for published documents, operational reports, and multi-year records.",
                    )

                    StorageVolume.objects.create(
                        tenant=tenant,
                        name="Deep Compliance Glacier Archive",
                        code="VOL-GLAC-01",
                        backend_type="air_gapped",
                        tier="glacier_archive",
                        base_path="/mnt/secure_vault/cold_archive",
                        region="us-east-1",
                        max_capacity_bytes=2147483648000,  # 2 TB
                        utilized_bytes=107374182400,       # 100 GB
                        warning_threshold_pct=90,
                        is_default=False,
                        is_active=True,
                        compression_type="gzip",
                        deduplication_enabled=True,
                        encryption_type="aes_256",
                        description="Air-gapped long-term compliance storage for superseded contracts, tax records, and regulatory archives.",
                    )

                    # 2. Folder Taxonomy & Hierarchy
                    fld_root = DocumentFolder.objects.create(
                        tenant=tenant,
                        name="Corporate Repository",
                        slug="corporate",
                        department=org_unit,
                        owner=user,
                        color_code="#2563EB",
                        icon_name="briefcase",
                        default_classification="internal",
                        default_document_type="general",
                        is_system=True,
                        is_active=True,
                        description="Master root directory for corporate organization, governance, and operating documentation.",
                    )

                    fld_legal = DocumentFolder.objects.create(
                        tenant=tenant,
                        parent=fld_root,
                        name="Legal & Corporate Agreements",
                        slug="legal-agreements",
                        department=org_unit,
                        owner=user,
                        color_code="#4F46E5",
                        icon_name="shield",
                        default_classification="confidential",
                        default_document_type="contract",
                        is_active=True,
                        description="Repository folder holding Master Services Agreements, NDAs, and corporate governance contracts.",
                    )

                    fld_sop = DocumentFolder.objects.create(
                        tenant=tenant,
                        parent=fld_root,
                        name="Standard Operating Procedures (SOP)",
                        slug="sop-library",
                        department=org_unit,
                        owner=user,
                        color_code="#059669",
                        icon_name="file-text",
                        default_classification="internal",
                        default_document_type="sop",
                        is_active=True,
                        description="Authorized procedures, work instructions, and quality management manuals.",
                    )

                    DocumentFolder.objects.create(
                        tenant=tenant,
                        parent=fld_root,
                        name="Engineering & Technical Specifications",
                        slug="engineering-specs",
                        department=org_unit,
                        owner=user,
                        color_code="#D97706",
                        icon_name="cpu",
                        default_classification="restricted",
                        default_document_type="technical",
                        is_active=True,
                        description="Product blueprints, technical specifications, and system architecture manuals.",
                    )

                    # Smart Virtual Folder
                    DocumentFolder.objects.create(
                        tenant=tenant,
                        name="Confidential Contracts Vault",
                        slug="confidential-contracts-vault",
                        department=org_unit,
                        owner=user,
                        color_code="#7C3AED",
                        icon_name="sparkles",
                        default_classification="confidential",
                        default_document_type="contract",
                        is_virtual=True,
                        virtual_criteria_json='{"classification": "confidential", "document_type": "contract"}',
                        is_active=True,
                        description="Smart Virtual Folder dynamically aggregating all confidential commercial contracts across departments.",
                    )

                    # 3. Document Relationships
                    tenant_docs = Document.objects.filter(tenant=tenant).order_by("created_at")
                    if tenant_docs.count() >= 2:
                        doc_a = tenant_docs[0]
                        doc_b = tenant_docs[1]

                        DocumentRelationship.objects.create(
                            tenant=tenant,
                            source_document=doc_a,
                            target_document=doc_b,
                            relationship_type="references",
                            dependency_level="contractual",
                            is_bidirectional=True,
                            description=f"{doc_a.title} cross-references terms and specifications in {doc_b.title}.",
                            created_by=user,
                        )

                        if tenant_docs.count() >= 3:
                            doc_c = tenant_docs[2]
                            DocumentRelationship.objects.create(
                                tenant=tenant,
                                source_document=doc_a,
                                target_document=doc_c,
                                relationship_type="contract_exhibit",
                                dependency_level="strict_blocking",
                                is_bidirectional=True,
                                description=f"{doc_c.title} serves as Exhibit Schedule A to {doc_a.title}.",
                                created_by=user,
                            )

                    # 4. Document Batch Imports
                    DocumentBatchImport.objects.create(
                        tenant=tenant,
                        batch_name="2026 Q1 Corporate Agreements Migration",
                        source_type="zip_archive",
                        target_folder=fld_legal,
                        storage_volume=vol1,
                        status="completed",
                        total_files_detected=12,
                        processed_files_count=12,
                        success_files_count=12,
                        failed_files_count=0,
                        total_bytes_processed=14680064,  # ~14 MB
                        log_summary=(
                            f"[{timezone.now().strftime('%Y-%m-%d %H:%M:%S')}] Ingestion job initialized.\n"
                            "Archive inspection: 12 valid documents identified in ZIP container.\n"
                            "Extraction completed into target folder '/corporate/legal-agreements/'.\n"
                            "Integrity check: 100% SHA-256 checksums verified."
                        ),
                        created_by=user,
                        started_at=timezone.now(),
                        completed_at=timezone.now(),
                    )

                    DocumentBatchImport.objects.create(
                        tenant=tenant,
                        batch_name="Legacy Standard Operating Procedures Archive",
                        source_type="legacy_migration",
                        target_folder=fld_sop,
                        storage_volume=vol2,
                        status="queued",
                        total_files_detected=8,
                        processed_files_count=0,
                        success_files_count=0,
                        failed_files_count=0,
                        total_bytes_processed=0,
                        log_summary="Ingestion job registered in queue. Waiting for extraction trigger.",
                        created_by=user,
                    )

                # ---------------------------------------------------------
                # 13.5 Metadata & Indexing Demo Data
                # ---------------------------------------------------------
                if not MetadataSchema.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding Metadata & Indexing records for tenant '{tenant.slug}'...")

                    nda_fields = [
                        {"key": "counterparty", "label": "Counterparty Name", "data_type": "text", "required": True},
                        {"key": "effective_date", "label": "Effective Date", "data_type": "date", "required": True},
                        {"key": "expiration_date", "label": "Expiration Date", "data_type": "date", "required": False},
                        {"key": "contract_value", "label": "Contract Value", "data_type": "decimal", "required": False},
                        {"key": "governing_law", "label": "Governing Jurisdiction", "data_type": "dropdown", "choices": ["Delaware", "California", "New York", "England & Wales"]},
                        {"key": "confidentiality_years", "label": "Confidentiality Term (Years)", "data_type": "integer", "default": 5},
                    ]
                    schema_nda = MetadataSchema.objects.create(
                        tenant=tenant,
                        name="Corporate NDA & Confidentiality Schema",
                        code="NDA_SCHEMA",
                        description="Standardized legal metadata properties for non-disclosure agreements and confidentiality riders.",
                        target_type="contract",
                        inheritance_mode="folder_default",
                        fields_definition_json=json.dumps(nda_fields, indent=2),
                        is_required=True,
                        allow_custom_fields=True,
                        created_by=user,
                    )

                    sop_fields = [
                        {"key": "sop_code", "label": "SOP Identifier", "data_type": "text", "required": True},
                        {"key": "iso_clause", "label": "ISO Standard Clause", "data_type": "text", "required": False},
                        {"key": "review_cycle_months", "label": "Review Cycle (Months)", "data_type": "integer", "default": 12},
                        {"key": "safety_critical", "label": "Safety Critical Procedure", "data_type": "boolean", "default": False},
                    ]
                    schema_sop = MetadataSchema.objects.create(
                        tenant=tenant,
                        name="Standard Operating Procedure (SOP) Metadata",
                        code="SOP_SCHEMA",
                        description="Operational and quality compliance metadata for SOPs and work instructions.",
                        target_type="sop",
                        inheritance_mode="folder_strict",
                        fields_definition_json=json.dumps(sop_fields, indent=2),
                        is_required=False,
                        allow_custom_fields=True,
                        created_by=user,
                    )

                    # 2. Controlled Vocabularies & Thesauri
                    tax_legal = TaxonomyTerm.objects.create(
                        tenant=tenant,
                        name="Legal & Corporate Governance Thesaurus",
                        term_code="TAX_LEGAL",
                        category="legal",
                        description="Controlled vocabulary covering contract types, covenants, and legal jurisdiction.",
                        synonyms_json=json.dumps(["Legal", "Law", "Corporate Counsel", "Jurisprudence"]),
                        external_code="LEGAL-THES-2026",
                        is_governed=True,
                        created_by=user,
                    )

                    tax_nda = TaxonomyTerm.objects.create(
                        tenant=tenant,
                        name="Non-Disclosure & Confidentiality",
                        term_code="TAX_NDA",
                        category="legal",
                        parent=tax_legal,
                        description="Bilateral and unilateral secrecy and non-disclosure instruments.",
                        synonyms_json=json.dumps(["NDA", "Confidentiality Agreement", "Proprietary Info Agreement", "MNDA"]),
                        external_code="ISO 27001:A.13.2.4",
                        is_governed=True,
                        created_by=user,
                    )

                    tax_msa = TaxonomyTerm.objects.create(
                        tenant=tenant,
                        name="Master Services Agreements",
                        term_code="TAX_MSA",
                        category="legal",
                        parent=tax_legal,
                        description="Umbrella commercial contracts governing client and vendor service engagements.",
                        synonyms_json=json.dumps(["MSA", "Framework Agreement", "Service Contract"]),
                        is_governed=True,
                        created_by=user,
                    )

                    tax_compliance = TaxonomyTerm.objects.create(
                        tenant=tenant,
                        name="Quality & Regulatory Compliance",
                        term_code="TAX_COMPLIANCE",
                        category="compliance",
                        description="Standard terms relating to ISO, OSHA, FDA, and enterprise audits.",
                        synonyms_json=json.dumps(["Compliance", "Audit", "Regulatory", "Quality Assurance"]),
                        external_code="ISO 9001:2015",
                        is_governed=True,
                        created_by=user,
                    )

                    tax_sop = TaxonomyTerm.objects.create(
                        tenant=tenant,
                        name="Standard Operating Procedures",
                        term_code="TAX_SOP",
                        category="compliance",
                        parent=tax_compliance,
                        description="Formal documentation of operational methods and work instructions.",
                        synonyms_json=json.dumps(["SOP", "Work Instruction", "Operating Procedure"]),
                        is_governed=True,
                        created_by=user,
                    )

                    # 3. Document Metadata Values
                    docs = Document.objects.filter(tenant=tenant).order_by("pk")
                    doc1 = docs.first()
                    doc2 = docs.last()

                    if doc1:
                        DocumentMetadataValue.objects.create(
                            tenant=tenant,
                            document=doc1,
                            schema=schema_nda,
                            field_name="counterparty",
                            field_label="Counterparty Name",
                            data_type="text",
                            value_text="Acme International Holdings LLC",
                            source="manual_entry",
                            validation_status="valid",
                            last_validated_at=timezone.now(),
                            updated_by=user,
                        )
                        DocumentMetadataValue.objects.create(
                            tenant=tenant,
                            document=doc1,
                            schema=schema_nda,
                            field_name="contract_value",
                            field_label="Contract Value",
                            data_type="decimal",
                            value_number=250000.0000,
                            source="manual_entry",
                            validation_status="valid",
                            last_validated_at=timezone.now(),
                            updated_by=user,
                        )
                        DocumentMetadataValue.objects.create(
                            tenant=tenant,
                            document=doc1,
                            schema=schema_nda,
                            field_name="effective_date",
                            field_label="Effective Date",
                            data_type="date",
                            value_date=timezone.now().date(),
                            source="folder_inherited",
                            validation_status="valid",
                            last_validated_at=timezone.now(),
                            updated_by=user,
                        )

                    if doc2 and doc2 != doc1:
                        DocumentMetadataValue.objects.create(
                            tenant=tenant,
                            document=doc2,
                            schema=schema_sop,
                            field_name="sop_code",
                            field_label="SOP Identifier",
                            data_type="text",
                            value_text="SOP-PROD-2026-001",
                            source="template_inherited",
                            validation_status="valid",
                            last_validated_at=timezone.now(),
                            updated_by=user,
                        )
                        DocumentMetadataValue.objects.create(
                            tenant=tenant,
                            document=doc2,
                            schema=schema_sop,
                            field_name="safety_critical",
                            field_label="Safety Critical Procedure",
                            data_type="boolean",
                            value_boolean=True,
                            source="manual_entry",
                            validation_status="valid",
                            last_validated_at=timezone.now(),
                            updated_by=user,
                        )

                    # 4. Document OCR Jobs
                    if doc1:
                        ocr_text_doc1 = (
                            f"CONFIDENTIAL NON-DISCLOSURE AGREEMENT\n"
                            f"DOCUMENT IDENTIFIER: {doc1.number}\n"
                            f"BETWEEN: {tenant.name} AND Acme International Holdings LLC\n"
                            f"EFFECTIVE DATE: {timezone.now().strftime('%Y-%m-%d')}\n\n"
                            "1. DEFINITION OF CONFIDENTIAL INFORMATION.\n"
                            "All trade secrets, algorithms, customer lists, and financial forecasts.\n"
                            "2. TERM AND TERMINATION.\n"
                            "The confidentiality obligations shall endure for a duration of five (5) years.\n"
                        )
                        DocumentOcrJob.objects.create(
                            tenant=tenant,
                            document=doc1,
                            version=doc1.versions.first() if hasattr(doc1, "versions") else None,
                            status="completed",
                            ocr_engine="azure_document_intelligence",
                            extracted_full_text=ocr_text_doc1,
                            confidence_score=98.20,
                            page_count=3,
                            suggested_category="Legal Contracts & Agreements",
                            suggested_tags_json=json.dumps(["NDA", "Confidential", "Legal", "Acme"]),
                            extracted_entities_json=json.dumps({
                                "counterparty": "Acme International Holdings LLC",
                                "term_duration": "5 years",
                                "effective_date": timezone.now().strftime("%Y-%m-%d"),
                                "jurisdiction": "Delaware"
                            }, indent=2),
                            has_handwriting=False,
                            has_barcode=True,
                            processing_duration_ms=1450,
                            applied_to_document=True,
                            created_by=user,
                        )

                    if doc2 and doc2 != doc1:
                        DocumentOcrJob.objects.create(
                            tenant=tenant,
                            document=doc2,
                            version=doc2.versions.first() if hasattr(doc2, "versions") else None,
                            status="queued",
                            ocr_engine="tesseract_ocr",
                            page_count=2,
                            confidence_score=0.00,
                            created_by=user,
                        )

                # --- 13.6 Search & Discovery Seeding ---
                if not DocumentSavedSearch.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding Search & Discovery for '{tenant.slug}'...")
                    svd1 = DocumentSavedSearch.objects.create(
                        tenant=tenant,
                        name="Active Confidential Contracts",
                        description="Monitors all active confidential contracts in legal and procurement",
                        owner=user,
                        visibility="public",
                        query_text="agreement contract liability",
                        filters_json=json.dumps({"document_type": "contract", "classification": "confidential", "status": "approved"}),
                        facet_filters_json=json.dumps({"status": ["approved"]}),
                        sort_by="relevance",
                        sort_order="desc",
                        is_pinned=True,
                        is_favorite=True,
                        is_active=True,
                        run_count=18,
                        total_results_last_run=4,
                        last_run_at=timezone.now(),
                    )
                    svd2 = DocumentSavedSearch.objects.create(
                        tenant=tenant,
                        name="Technical SOPs & Engineering Guides",
                        description="Standard operating procedures for IT, security, and quality",
                        owner=user,
                        visibility="shared_department",
                        query_text="sop procedure specification",
                        filters_json=json.dumps({"document_type": "sop", "status": "approved"}),
                        facet_filters_json=json.dumps({}),
                        sort_by="updated_at_desc",
                        sort_order="desc",
                        is_pinned=True,
                        is_favorite=False,
                        is_active=True,
                        run_count=9,
                        total_results_last_run=6,
                        last_run_at=timezone.now(),
                    )
                    svd3 = DocumentSavedSearch.objects.create(
                        tenant=tenant,
                        name="Draft Policies Pending Approval",
                        description="Corporate policies currently in draft review state",
                        owner=user,
                        visibility="private",
                        query_text="",
                        filters_json=json.dumps({"document_type": "policy", "status": "draft"}),
                        facet_filters_json=json.dumps({"status": ["draft"]}),
                        sort_by="created_at_desc",
                        sort_order="desc",
                        is_pinned=False,
                        is_favorite=False,
                        is_active=True,
                        run_count=3,
                        total_results_last_run=2,
                        last_run_at=timezone.now(),
                    )

                    DocumentSearchAlert.objects.create(
                        tenant=tenant,
                        saved_search=svd1,
                        subscriber=user,
                        frequency="daily",
                        delivery_channel="in_app",
                        is_active=True,
                        status="active",
                        notes="Daily digest of newly uploaded or revised confidential agreements",
                        new_matches_count=1,
                        last_notified_at=timezone.now(),
                        last_checked_at=timezone.now(),
                    )
                    DocumentSearchAlert.objects.create(
                        tenant=tenant,
                        saved_search=svd2,
                        subscriber=user,
                        frequency="weekly",
                        delivery_channel="email",
                        is_active=True,
                        status="active",
                        notes="Weekly summary of newly ratified engineering SOPs",
                        new_matches_count=0,
                        last_checked_at=timezone.now(),
                    )

                    synonyms_data = [
                        ("SOP", "standard operating procedure, procedure, work instruction, guidelines", "acronym", True),
                        ("NDA", "non-disclosure agreement, confidentiality agreement, secrecy agreement", "acronym", True),
                        ("PO", "purchase order, procurement order, vendor requisition", "acronym", True),
                        ("MSA", "master services agreement, master contract, framework agreement", "acronym", True),
                        ("Policy", "governance, regulation, standard, compliance rule", "domain", True),
                        ("Specs", "specifications, technical requirements, blueprint", "general", True),
                    ]
                    for term, syns, cat, bidir in synonyms_data:
                        DocumentSearchSynonym.objects.create(
                            tenant=tenant,
                            term=term,
                            synonyms=syns,
                            category=cat,
                            is_bidirectional=bidir,
                            language="en",
                            is_active=True,
                            created_by=user,
                            hit_count=5,
                        )

                    log_data = [
                        ("confidential vendor agreement", 4, 12, False, "search_hub"),
                        ("engineering sop calibration", 3, 18, False, "search_hub"),
                        ("q3 financial statements", 0, 8, True, "search_hub"),
                        ("cloud security posture policy", 2, 14, False, "quick_search"),
                        ("unknown supplier certificate xyz", 0, 6, True, "search_hub"),
                        ("iso 9001 quality audit procedure", 5, 22, False, "saved_search"),
                    ]
                    for qtext, count, ms, is_zero, source in log_data:
                        DocumentSearchQueryLog.objects.create(
                            tenant=tenant,
                            query_text=qtext,
                            user=user,
                            results_count=count,
                            is_zero_result=is_zero,
                            execution_time_ms=ms,
                            search_source=source,
                            filters_applied_json="{}",
                            session_key=f"demo_sess_{tenant.slug}",
                        )

                # --- 13.7 Document Security & Access Control Seeding ---
                if not DocumentAccessPermission.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding Document Security & Access Control for '{tenant.slug}'...")

                    doc_target = Document.objects.filter(tenant=tenant).first()
                    fld_target = DocumentFolder.objects.filter(tenant=tenant).first()
                    org_target = OrgUnit.objects.filter(tenant=tenant).first()

                    # 1. Access Permissions
                    if doc_target:
                        DocumentAccessPermission.objects.create(
                            tenant=tenant,
                            document=doc_target,
                            grantee_type="user",
                            user=user,
                            permission_level="owner",
                            can_read=True,
                            can_write=True,
                            can_delete=True,
                            can_download=True,
                            can_print=True,
                            can_share=True,
                            is_active=True,
                            access_count=12,
                            last_accessed_at=timezone.now(),
                            notes="Primary document owner administrative grant",
                            created_by=user,
                        )
                        DocumentAccessPermission.objects.create(
                            tenant=tenant,
                            document=doc_target,
                            grantee_type="tenant_wide",
                            permission_level="viewer",
                            can_read=True,
                            can_write=False,
                            can_delete=False,
                            can_download=True,
                            can_print=True,
                            can_share=False,
                            is_active=True,
                            access_count=45,
                            last_accessed_at=timezone.now(),
                            notes="All-staff read access",
                            created_by=user,
                        )

                    if fld_target:
                        DocumentAccessPermission.objects.create(
                            tenant=tenant,
                            folder=fld_target,
                            grantee_type="org_unit" if org_target else "tenant_wide",
                            org_unit=org_target,
                            permission_level="editor",
                            can_read=True,
                            can_write=True,
                            can_delete=False,
                            can_download=True,
                            can_print=True,
                            can_share=False,
                            is_active=True,
                            access_count=8,
                            last_accessed_at=timezone.now(),
                            notes="Departmental collaboration folder grant",
                            created_by=user,
                        )

                    # 2. Watermark Policies
                    wtr1 = WatermarkPolicy.objects.create(
                        tenant=tenant,
                        name="Confidential Records Watermark",
                        description="Enforces diagonal user and timestamp watermark across all confidential documents",
                        classification="confidential",
                        document_type="all",
                        apply_to_all=False,
                        watermark_text="{{classification}} | {{user_name}} | {{timestamp}}",
                        secondary_text="Unauthorized Copying Prohibited — Trade Secret",
                        position="diagonal_center",
                        opacity_percent=25,
                        font_size=32,
                        font_color="#94a3b8",
                        rotation_angle=-45,
                        show_classification_banner=True,
                        banner_position="top",
                        enforce_on_view=True,
                        enforce_on_download=True,
                        enforce_on_print=True,
                        priority=10,
                        is_active=True,
                        created_by=user,
                    )
                    wtr2 = WatermarkPolicy.objects.create(
                        tenant=tenant,
                        name="Strictly Restricted Executive Watermark",
                        description="High-contrast forensic watermark for strictly restricted board documents",
                        classification="restricted",
                        document_type="all",
                        apply_to_all=False,
                        watermark_text="RESTRICTED | {{user_email}} | IP: {{ip_address}}",
                        secondary_text="Strictly Confidential — Personal Copy",
                        position="diagonal_center",
                        opacity_percent=40,
                        font_size=36,
                        font_color="#dc2626",
                        rotation_angle=-45,
                        show_classification_banner=True,
                        banner_position="both",
                        enforce_on_view=True,
                        enforce_on_download=True,
                        enforce_on_print=True,
                        priority=5,
                        is_active=True,
                        created_by=user,
                    )

                    # 3. DRM Policies
                    drm1 = DocumentDrmPolicy.objects.create(
                        tenant=tenant,
                        name="Confidential Contracts Anti-Exfiltration DRM",
                        description="Prohibits raw binary download and clipboard copy for confidential contracts",
                        classification="confidential",
                        document_type="contract",
                        target_document=doc_target,
                        allow_download=False,
                        allow_print=False,
                        allow_copy_paste=False,
                        screen_shield_enabled=True,
                        secure_viewer_required=True,
                        require_watermark=True,
                        max_offline_hours=0,
                        expiry_days=30,
                        ip_allowlist="10.0.0.0/8, 192.168.1.0/24",
                        geo_fencing_countries="US, CA, GB",
                        encryption_standard="AES_256_GCM",
                        is_active=True,
                        created_by=user,
                    )

                    # 4. DLP Policies
                    dlp1 = DlpPolicy.objects.create(
                        tenant=tenant,
                        name="Payment Card (PCI-DSS) Exfiltration Guard",
                        description="Detects credit card numbers in document uploads and blocks saving",
                        rule_type="built_in_pattern",
                        built_in_pattern="credit_card_pci",
                        match_threshold=1,
                        action="block_save",
                        severity="critical",
                        notify_security_officer=True,
                        notification_email="security@company.com",
                        apply_to_all_types=True,
                        incident_count=3,
                        last_triggered_at=timezone.now(),
                        is_active=True,
                        created_by=user,
                    )
                    dlp2 = DlpPolicy.objects.create(
                        tenant=tenant,
                        name="Confidential M&A Keywords Monitor",
                        description="Warns authors when saving documents containing sensitive M&A trade secret terms",
                        rule_type="sensitive_keywords",
                        sensitive_keywords=["Acquisition", "Project Titan", "Merger Agreement", "Target Valuation"],
                        match_threshold=1,
                        action="warn_author",
                        severity="high",
                        notify_security_officer=True,
                        notification_email="compliance@company.com",
                        apply_to_all_types=True,
                        incident_count=1,
                        last_triggered_at=timezone.now(),
                        is_active=True,
                        created_by=user,
                    )
                    dlp3 = DlpPolicy.objects.create(
                        tenant=tenant,
                        name="US SSN & Identity Protection Rule",
                        description="Quarantines documents containing unmasked social security numbers",
                        rule_type="built_in_pattern",
                        built_in_pattern="us_ssn",
                        match_threshold=1,
                        action="quarantine",
                        severity="high",
                        notify_security_officer=True,
                        apply_to_all_types=True,
                        incident_count=1,
                        last_triggered_at=timezone.now(),
                        is_active=True,
                        created_by=user,
                    )

                    # 5. DLP Incidents
                    if doc_target:
                        DlpIncident.objects.create(
                            tenant=tenant,
                            policy=dlp1,
                            document=doc_target,
                            triggered_by=user,
                            severity="critical",
                            action_taken="blocked",
                            matches_detected_count=2,
                            snippet_redacted="Payment card sequence detected: 4111-****-****-1111",
                            resolution_status="open",
                        )
                        DlpIncident.objects.create(
                            tenant=tenant,
                            policy=dlp2,
                            document=doc_target,
                            triggered_by=user,
                            severity="high",
                            action_taken="warned",
                            matches_detected_count=1,
                            snippet_redacted="Detected keyword 'Project Titan' in clause 3.2",
                            resolution_status="resolved_justified",
                            resolved_by=user,
                            resolution_notes="Authorized M&A corporate development team review.",
                        )

                # 6. Sub-module 13.8: Collaboration & Sharing Demo Seeding
                if not DocumentShare.objects.filter(tenant=tenant).exists():
                    doc_collab = Document.objects.filter(tenant=tenant).order_by("created_at").first()
                    version_collab = DocumentVersion.objects.filter(tenant=tenant, document=doc_collab).first() if doc_collab else None
                    review_comment_target = DocumentReviewComment.objects.filter(tenant=tenant, document=doc_collab).first() if doc_collab else None
                    org_unit_target = OrgUnit.objects.filter(tenant=tenant).first()

                    if doc_collab and user:
                        # 1. Document Shares
                        share1 = DocumentShare(
                            tenant=tenant,
                            document=doc_collab,
                            version=version_collab,
                            share_type="public_link",
                            access_level="view_only",
                            allow_download=True,
                            allow_print=True,
                            include_annotations=True,
                            expires_at=timezone.now() + timezone.timedelta(days=30),
                            max_uses=100,
                            access_count=14,
                            last_accessed_at=timezone.now() - timezone.timedelta(hours=2),
                            shared_by=user,
                            share_message="Please review the published terms for Q4 operations.",
                            is_active=True,
                        )
                        share1.save()

                        share2 = DocumentShare(
                            tenant=tenant,
                            document=doc_collab,
                            version=version_collab,
                            share_type="external_email",
                            access_level="comment",
                            shared_with_email="counsel@externaladvisors.com",
                            allow_download=False,
                            allow_print=True,
                            include_annotations=True,
                            expires_at=timezone.now() + timezone.timedelta(days=14),
                            max_uses=20,
                            access_count=3,
                            last_accessed_at=timezone.now() - timezone.timedelta(days=1),
                            shared_by=user,
                            share_message="External counsel review copy with comment permissions enabled.",
                            is_active=True,
                        )
                        share2.set_password("AcmeLegal2026!")
                        share2.save()

                        share3 = DocumentShare(
                            tenant=tenant,
                            document=doc_collab,
                            share_type="internal_dept",
                            access_level="edit",
                            shared_with_org_unit=org_unit_target,
                            allow_download=True,
                            allow_print=True,
                            shared_by=user,
                            is_active=True,
                        )
                        share3.save()

                        # 2. Co-Authoring Sessions
                        CoauthorSession.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            version=version_collab,
                            user=user,
                            color_code="#3B82F6",
                            status="active",
                            is_editing=True,
                            current_section="Section 3: Deliverables & Specifications",
                            client_ip="127.0.0.1",
                            cursor_position='{"page": 2, "paragraph": 4, "offset": 120}',
                        )
                        CoauthorSession.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            version=version_collab,
                            guest_name="Sarah Miller (External Auditor)",
                            color_code="#10B981",
                            status="active",
                            is_editing=False,
                            current_section="Section 1: Executive Summary",
                            client_ip="192.168.1.45",
                            cursor_position='{"page": 1, "paragraph": 2, "offset": 45}',
                        )
                        CoauthorSession.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            user=user,
                            color_code="#F59E0B",
                            status="idle",
                            is_editing=False,
                            current_section="Section 5: Pricing",
                            client_ip="10.0.0.21",
                        )

                        # 3. Document Tasks
                        task1 = DocumentTask.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            version=version_collab,
                            review_comment=review_comment_target,
                            title="Verify compliance with regulatory guidelines",
                            description="Cross-check statutory clauses against the revised ISO 27001 Annex A controls.",
                            task_type="review",
                            priority="high",
                            status="in_progress",
                            assigned_to=user,
                            assigned_by=user,
                            due_date=timezone.now().date() + timezone.timedelta(days=7),
                            reminder_date=timezone.now().date() + timezone.timedelta(days=5),
                        )
                        task2 = DocumentTask.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            version=version_collab,
                            title="Sign-off on technical architecture exhibits",
                            description="Formal technical review of API payload specifications and schemas.",
                            task_type="approval_signoff",
                            priority="urgent",
                            status="pending",
                            assigned_to=user,
                            assigned_by=user,
                            due_date=timezone.now().date() + timezone.timedelta(days=3),
                            reminder_date=timezone.now().date() + timezone.timedelta(days=2),
                        )
                        task3 = DocumentTask.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            title="Update SLA schedule penalty clauses",
                            description="Historical revision task resolved following committee consensus.",
                            task_type="revision_requested",
                            priority="medium",
                            status="completed",
                            assigned_to=user,
                            assigned_by=user,
                            due_date=timezone.now().date() - timezone.timedelta(days=2),
                            completed_at=timezone.now() - timezone.timedelta(days=1),
                            completed_by=user,
                            completion_notes="Revised wording aligned with procurement legal templates.",
                        )
                        task4 = DocumentTask.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            title="Overdue statutory data retention review",
                            description="Mandatory 30-day compliance milestone check.",
                            task_type="fact_check",
                            priority="urgent",
                            status="pending",
                            assigned_to=user,
                            assigned_by=user,
                            due_date=timezone.now().date() - timezone.timedelta(days=1),
                        )

                        # 4. Document Activities
                        DocumentActivity.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            actor=user,
                            target_user=user,
                            action_type="document_shared",
                            summary=f"Created public share link {share1.number} for '{doc_collab.title}'",
                            notification_channel="in_app",
                            is_read=True,
                            read_at=timezone.now(),
                        )
                        DocumentActivity.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            actor=user,
                            target_user=user,
                            action_type="task_assigned",
                            summary=f"Assigned task '{task1.title}' to {user.get_full_name() or user.username}",
                            notification_channel="in_app",
                            is_read=False,
                        )
                        DocumentActivity.objects.create(
                            tenant=tenant,
                            document=doc_collab,
                            guest_name="Sarah Miller (External Auditor)",
                            action_type="coauthor_joined",
                            summary=f"External collaborator joined coauthoring session on '{doc_collab.title}'",
                            notification_channel="in_app",
                            is_read=False,
                        )

                # 7. Sub-module 13.9: Records Management & Compliance
                if not RetentionSchedule.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"  Seeding 13.9 Records Management & Compliance for '{tenant.slug}'...")

                    dept_fin = OrgUnit.objects.filter(tenant=tenant, name__icontains="Finance").first()
                    dept_legal = OrgUnit.objects.filter(tenant=tenant, name__icontains="Legal").first()

                    sched_tax = RetentionSchedule.objects.create(
                        tenant=tenant,
                        code="FIN-TAX-01",
                        name="Corporate Tax Returns & Financial Ledgers",
                        description="Comprehensive tax returns, workpapers, general ledger extracts, and supporting receipts.",
                        retention_period_years=7,
                        retention_period_months=0,
                        is_permanent=False,
                        trigger_type="creation_date",
                        cutoff_rule="fiscal_year_end",
                        disposition_action="destroy",
                        compliance_framework="irs_tax",
                        retention_mode="regulatory_worm",
                        legal_citation="26 U.S. Code § 6501(a) / IRS Publication 583",
                        department=dept_fin,
                        is_active=True,
                    )

                    sched_gdpr = RetentionSchedule.objects.create(
                        tenant=tenant,
                        code="PRIV-GDPR-01",
                        name="Customer Data Processing & Privacy Agreements",
                        description="Customer PII data processing records, opt-in consent agreements, and GDPR Article 30 registers.",
                        retention_period_years=3,
                        retention_period_months=0,
                        is_permanent=False,
                        trigger_type="event_based",
                        cutoff_rule="immediate",
                        disposition_action="destroy",
                        compliance_framework="gdpr",
                        retention_mode="modifiable",
                        legal_citation="GDPR Art. 5(1)(e) Storage Limitation",
                        department=dept_legal,
                        is_active=True,
                    )

                    sched_corp = RetentionSchedule.objects.create(
                        tenant=tenant,
                        code="LEGAL-CORP-01",
                        name="Articles of Incorporation & Board Charters",
                        description="Permanent foundational corporate charters, shareholder resolutions, and board meeting minutes.",
                        retention_period_years=0,
                        retention_period_months=0,
                        is_permanent=True,
                        trigger_type="declaration_date",
                        cutoff_rule="event_completion",
                        disposition_action="archive",
                        compliance_framework="general",
                        retention_mode="regulatory_worm",
                        legal_citation="Delaware General Corporation Law § 220",
                        department=dept_legal,
                        is_active=True,
                    )

                    sched_iso = RetentionSchedule.objects.create(
                        tenant=tenant,
                        code="QMS-ISO-01",
                        name="Quality Audit Reports & Inspection Certifications",
                        description="ISO 9001 and ISO 15489 certified quality system internal audits, inspection logs, and calibration records.",
                        retention_period_years=5,
                        retention_period_months=0,
                        is_permanent=False,
                        trigger_type="creation_date",
                        cutoff_rule="calendar_year_end",
                        disposition_action="review",
                        compliance_framework="iso_15489",
                        retention_mode="modifiable",
                        legal_citation="ISO 15489-1:2016 Records Retention Standard",
                        is_active=True,
                    )

                    docs = list(Document.objects.filter(tenant=tenant).order_by("created_at"))
                    if docs:
                        doc_rec1 = docs[0]
                        doc_rec2 = docs[1] if len(docs) > 1 else docs[0]
                        doc_rec3 = docs[2] if len(docs) > 2 else docs[0]

                        rec1 = RecordDeclaration.objects.create(
                            tenant=tenant,
                            document=doc_rec1,
                            version=doc_rec1.current_version if hasattr(doc_rec1, "current_version") else None,
                            retention_schedule=sched_tax,
                            declared_by=user,
                            declaration_mode="manual",
                            record_status="active",
                            is_vital_record=True,
                            vital_review_frequency_months=12,
                            is_locked=True,
                            notes="Officially declared annual financial filing workpaper.",
                        )

                        past_cutoff = timezone.now().date() - timezone.timedelta(days=1200)
                        past_due = timezone.now().date() - timezone.timedelta(days=60)
                        rec2 = RecordDeclaration.objects.create(
                            tenant=tenant,
                            document=doc_rec2,
                            version=doc_rec2.current_version if hasattr(doc_rec2, "current_version") else None,
                            retention_schedule=sched_gdpr,
                            declared_by=user,
                            declaration_mode="automatic_rule",
                            record_status="pending_disposition",
                            is_vital_record=False,
                            is_locked=True,
                            cutoff_date=past_cutoff,
                            cutoff_triggered_at=timezone.now() - timezone.timedelta(days=1200),
                            disposition_due_date=past_due,
                            notes="Customer consent agreement past 3-year GDPR storage limit.",
                        )

                        rec3 = RecordDeclaration.objects.create(
                            tenant=tenant,
                            document=doc_rec3,
                            version=doc_rec3.current_version if hasattr(doc_rec3, "current_version") else None,
                            retention_schedule=sched_corp,
                            declared_by=user,
                            declaration_mode="workflow_trigger",
                            record_status="active",
                            is_vital_record=True,
                            vital_review_frequency_months=24,
                            is_locked=True,
                            notes="Permanent corporate governance founding charter.",
                        )

                        # Place an active legal hold on doc_rec1
                        hold1 = DocumentLegalHold.objects.create(
                            tenant=tenant,
                            matter_name="SEC Financial & Corporate Tax Inquiries",
                            matter_number="SEC-2026-9042",
                            hold_reason="regulatory_audit",
                            description="Preserve all financial ledgers, tax filings, and calculation workpapers pending audit completion.",
                            document=doc_rec1,
                            placed_by=user,
                            custodian=user,
                            custodian_notified=True,
                            custodian_acknowledged_at=timezone.now() - timezone.timedelta(days=5),
                            is_active=True,
                        )

                        # Draft a destruction certificate for rec2
                        cert1 = DestructionCertificate.objects.create(
                            tenant=tenant,
                            record_declaration=rec2,
                            document_title_snapshot=doc_rec2.title,
                            document_number_snapshot=doc_rec2.number,
                            schedule_name_snapshot=f"{sched_gdpr.code} - {sched_gdpr.name}",
                            disposition_type="destruction",
                            destruction_method="database_purge",
                            status="pending_approval",
                            content_verification_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                            legal_hold_verified_clear=True,
                            hold_verification_date=timezone.now(),
                            certificate_notes="Scheduled disposition following GDPR storage duration expiration.",
                        )

                # ==========================================
                # 13.10 Audit Trail & Reporting
                # ==========================================
                if not DocumentAuditTrail.objects.filter(tenant=tenant).exists():
                    self.stdout.write("  Seeding 13.10 Audit Trail & Reporting demo records...")

                    doc_audit = Document.objects.filter(tenant=tenant).first()
                    doc_ver = doc_audit.versions.first() if doc_audit and hasattr(doc_audit, "versions") else None

                    # Seed sequential immutable audit entries with SHA-256 hash chaining
                    prev_hash = "GENESIS_BLOCK_000000000000000000000000000000000000000000000000000000"

                    e1 = DocumentAuditTrail(
                        tenant=tenant,
                        document=doc_audit,
                        version=doc_ver,
                        actor=user,
                        action_type="created",
                        is_success=True,
                        ip_address="192.168.1.105",
                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/128.0.0.0",
                        details_json={"template": "Standard Policy", "category": "Governance"},
                        prev_hash=prev_hash,
                    )
                    e1.save()
                    prev_hash = e1.chain_hash

                    e2 = DocumentAuditTrail(
                        tenant=tenant,
                        document=doc_audit,
                        version=doc_ver,
                        actor=user,
                        action_type="edited",
                        is_success=True,
                        ip_address="192.168.1.105",
                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/128.0.0.0",
                        details_json={"sections_modified": ["Scope", "Enforcement"]},
                        prev_hash=prev_hash,
                    )
                    e2.save()
                    prev_hash = e2.chain_hash

                    e3 = DocumentAuditTrail(
                        tenant=tenant,
                        document=doc_audit,
                        version=doc_ver,
                        actor=user,
                        action_type="workflow_approved",
                        is_success=True,
                        ip_address="192.168.1.105",
                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/128.0.0.0",
                        details_json={"workflow_stage": "Legal Sign-off", "decision": "approved"},
                        prev_hash=prev_hash,
                    )
                    e3.save()
                    prev_hash = e3.chain_hash

                    e4 = DocumentAuditTrail(
                        tenant=tenant,
                        document=doc_audit,
                        version=doc_ver,
                        actor=user,
                        action_type="downloaded",
                        is_success=True,
                        ip_address="10.0.4.52",
                        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15",
                        details_json={"format": "PDF", "watermarked": True},
                        prev_hash=prev_hash,
                    )
                    e4.save()
                    prev_hash = e4.chain_hash

                    e5 = DocumentAuditTrail(
                        tenant=tenant,
                        document=doc_audit,
                        version=doc_ver,
                        actor=user,
                        action_type="dlp_violation",
                        is_success=False,
                        failure_reason="Restricted PII data pattern detected by DLP Policy #DLP-0001",
                        ip_address="198.51.100.44",
                        user_agent="curl/7.88.1",
                        details_json={"dlp_rule": "Credit Card Masking", "blocked_action": "external_share"},
                        prev_hash=prev_hash,
                    )
                    e5.save()

                    # Seed Audit Report Definitions (system compliance presets)
                    rpt_preset1 = AuditReportDefinition.objects.create(
                        tenant=tenant,
                        name="ISO/IEC 27001 Access & Privilege Audit",
                        description="Mandatory quarterly ISO 27001 review of privileged document access, permission changes, and external links.",
                        report_type="permission_audit",
                        is_system_preset=True,
                        date_range_preset="last_90_days",
                        output_format="table_view",
                        status="active",
                        created_by=user,
                        total_runs=3,
                        last_run_at=timezone.now() - timezone.timedelta(days=2),
                        last_run_by=user,
                    )

                    rpt_preset2 = AuditReportDefinition.objects.create(
                        tenant=tenant,
                        name="FDA 21 CFR Part 11 Electronic Records Audit",
                        description="Forensic review of electronic signatures, record approvals, and append-only version transitions.",
                        report_type="document_history",
                        is_system_preset=True,
                        date_range_preset="last_30_days",
                        output_format="table_view",
                        status="active",
                        created_by=user,
                        total_runs=1,
                        last_run_at=timezone.now() - timezone.timedelta(days=7),
                        last_run_by=user,
                    )

                    rpt_custom = AuditReportDefinition.objects.create(
                        tenant=tenant,
                        name="Confidential Executive Document Views",
                        description="Targeted monitoring of confidential board minutes and executive financial disclosures.",
                        report_type="confidential_access",
                        is_system_preset=False,
                        date_range_preset="last_30_days",
                        output_format="csv",
                        status="active",
                        created_by=user,
                        total_runs=5,
                        last_run_at=timezone.now() - timezone.timedelta(hours=6),
                        last_run_by=user,
                    )

                    # Seed Document Security Alerts (UBA anomalies)
                    alert1 = DocumentSecurityAlert.objects.create(
                        tenant=tenant,
                        alert_type="mass_download",
                        severity="critical",
                        risk_score=94,
                        title="Exfiltration burst: 35 sensitive files downloaded in 12 minutes",
                        description="User account initiated rapid consecutive bulk downloads of restricted technical specifications and supplier contracts.",
                        target_user=user,
                        target_document=doc_audit,
                        source_ip="198.51.100.18",
                        event_count=35,
                        status="investigating",
                        action_taken="downloads_blocked",
                        assigned_to=user,
                        triage_notes="Restricted external downloads pending confirmation from line manager.",
                    )

                    alert2 = DocumentSecurityAlert.objects.create(
                        tenant=tenant,
                        alert_type="off_hours_access",
                        severity="medium",
                        risk_score=58,
                        title="Unusual off-hours access during holiday weekend",
                        description="Bulk folder reading operations detected at 03:42 AM Sunday from an anomalous IP range.",
                        target_user=user,
                        source_ip="203.0.113.89",
                        event_count=8,
                        status="new",
                        action_taken="logged_only",
                    )

                    # Seed Chain of Custody Evidence Package & External Auditor Pass
                    custody_pkg = ChainOfCustodyExport(
                        tenant=tenant,
                        title="2026 Annual SOC 2 Type II Confidentiality Evidence Package",
                        regulatory_framework="soc2_type2",
                        scope="single_document",
                        document=doc_audit,
                        auditor_name="Sarah Jenkins, CPA, CISA",
                        auditor_email="sjenkins@independent-auditors.org",
                        auditor_organization="Ernst & Young LLP",
                        is_portal_active=True,
                        expires_at=timezone.now() + timezone.timedelta(days=21),
                        created_by=user,
                    )
                    custody_pkg.set_passcode("Audit2026!")
                    custody_pkg.save()

                # ---------------------------------------------------------
                # 13.11 Workflow Automation & BPM Demo Data
                # ---------------------------------------------------------
                if not DocumentProcessDefinition.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding Workflow Automation & BPM records for tenant '{tenant.slug}'...")
                    now = timezone.now()
                    docs_list = list(Document.objects.filter(tenant=tenant).order_by("pk")[:4])
                    folders_list = list(DocumentFolder.objects.filter(tenant=tenant).order_by("pk")[:3])
                    org_units_list = list(OrgUnit.objects.filter(tenant=tenant).order_by("pk")[:2])
                    roles_list = list(Role.objects.filter(tenant=tenant).order_by("pk")[:2])
                    core_wf = WorkflowDefinition.objects.filter(tenant=tenant).order_by("pk").first()
                    core_rule = BusinessRule.objects.filter(tenant=tenant).order_by("pk").first()
                    core_conn = ConnectorDefinition.objects.filter(tenant=tenant).order_by("pk").first()
                    existing_approval_wf = (
                        DocumentApprovalWorkflow.objects.filter(tenant=tenant).order_by("pk").first()
                    )

                    folder_0 = folders_list[0] if folders_list else None
                    folder_1 = folders_list[1] if len(folders_list) > 1 else folder_0
                    ou_0 = org_units_list[0] if org_units_list else org_unit
                    ou_1 = org_units_list[1] if len(org_units_list) > 1 else ou_0
                    role_0 = roles_list[0] if roles_list else None

                    proc_contract = DocumentProcessDefinition.objects.create(
                        tenant=tenant,
                        name="Enterprise Contract Intake & Dual-Signoff",
                        code="DBPM-CONTRACT-INTAKE",
                        description="End-to-end BPMN intake, OCR metadata extraction, value threshold gateway, and dual legal/executive approval flow.",
                        process_category="contract_review",
                        trigger_event="document_created",
                        target_document_type="contract",
                        target_folder=folder_0,
                        department=ou_0,
                        owner=user,
                        core_workflow_ref=core_wf,
                        version_number=1,
                        status="published",
                        is_active=True,
                        sla_target_hours=48,
                        published_at=now - timezone.timedelta(days=14),
                        swimlanes_json=[
                            {"id": "lane_intake", "name": "Intake & Triage", "role": "DMS Coordinator"},
                            {"id": "lane_legal", "name": "Legal & Compliance", "role": "Legal Counsel"},
                            {"id": "lane_exec", "name": "Executive Signoff", "role": "Finance Director"},
                        ],
                        nodes_json=[
                            {"id": "n_start", "type": "start_event", "label": "Contract Received", "lane_id": "lane_intake"},
                            {"id": "n_ocr", "type": "service_task", "label": "OCR & Clause Extraction", "lane_id": "lane_intake"},
                            {"id": "n_gw", "type": "exclusive_gateway", "label": "High Risk / Confidential?", "lane_id": "lane_legal"},
                            {"id": "n_legal", "type": "approval_subprocess", "label": "Legal & CFO Approval", "lane_id": "lane_exec"},
                            {"id": "n_std", "type": "user_task", "label": "Standard Desk Verification", "lane_id": "lane_legal"},
                            {"id": "n_whk", "type": "webhook_task", "label": "Notify ERP Downstream", "lane_id": "lane_exec"},
                            {"id": "n_end", "type": "end_event", "label": "Contract Executed & Archived", "lane_id": "lane_exec"},
                        ],
                        transitions_json=[
                            {"from_node": "n_start", "to_node": "n_ocr", "label": "Auto-extract"},
                            {"from_node": "n_ocr", "to_node": "n_gw", "label": "Evaluate risk"},
                            {
                                "from_node": "n_gw",
                                "to_node": "n_legal",
                                "label": "Confidential / High Value",
                                "condition": {
                                    "source": "document",
                                    "field": "classification",
                                    "op": "in",
                                    "value": ["confidential", "restricted"],
                                },
                            },
                            {"from_node": "n_gw", "to_node": "n_std", "label": "Standard", "is_default": True},
                            {"from_node": "n_legal", "to_node": "n_whk", "label": "Approved"},
                            {"from_node": "n_std", "to_node": "n_whk", "label": "Verified"},
                            {"from_node": "n_whk", "to_node": "n_end", "label": "Dispatched"},
                        ],
                    )
                    if not proc_contract.validate_graph()["is_valid"]:
                        raise ValueError(f"Seeded proc_contract failed BPMN validation: {proc_contract.validate_graph()}")

                    proc_policy = DocumentProcessDefinition.objects.create(
                        tenant=tenant,
                        name="Regulatory Policy Lifecycle & Attestation",
                        code="DBPM-POLICY-LIFECYCLE",
                        description="Controlled policy revision review, compliance officer verification, and publication archive lifecycle.",
                        process_category="compliance_routing",
                        trigger_event="status_changed",
                        target_document_type="policy",
                        target_folder=folder_1,
                        department=ou_1,
                        owner=user,
                        version_number=1,
                        status="published",
                        is_active=True,
                        sla_target_hours=72,
                        published_at=now - timezone.timedelta(days=20),
                        swimlanes_json=[
                            {"id": "lane_comp", "name": "Compliance Governance", "role": "Compliance Lead"},
                            {"id": "lane_rec", "name": "Records Control", "role": "Records Officer"},
                        ],
                        nodes_json=[
                            {"id": "p_start", "type": "start_event", "label": "Policy Draft Submitted", "lane_id": "lane_comp"},
                            {"id": "p_rev", "type": "user_task", "label": "Compliance Clause Review", "lane_id": "lane_comp"},
                            {"id": "p_app", "type": "approval_subprocess", "label": "Board Policy Ratification", "lane_id": "lane_comp"},
                            {"id": "p_end", "type": "end_event", "label": "Published & Effective", "lane_id": "lane_rec"},
                        ],
                        transitions_json=[
                            {"from_node": "p_start", "to_node": "p_rev", "label": "Submit"},
                            {"from_node": "p_rev", "to_node": "p_app", "label": "Checked"},
                            {"from_node": "p_app", "to_node": "p_end", "label": "Ratified"},
                        ],
                    )
                    if not proc_policy.validate_graph()["is_valid"]:
                        raise ValueError(f"Seeded proc_policy failed BPMN validation: {proc_policy.validate_graph()}")

                    proc_ocr = DocumentProcessDefinition.objects.create(
                        tenant=tenant,
                        name="OCR Auto-Classification & Quarantine Triage",
                        code="DBPM-OCR-TRIAGE",
                        description="Draft pipeline with automated OCR tagging, confidence hold timer, and fallback manual queue.",
                        process_category="ocr_classification",
                        trigger_event="ocr_completed",
                        target_document_type="all",
                        department=ou_0,
                        owner=user,
                        version_number=2,
                        status="draft",
                        is_active=True,
                        sla_target_hours=24,
                        swimlanes_json=[
                            {"id": "lane_ops", "name": "Capture Operations", "role": "OCR Operator"},
                        ],
                        nodes_json=[
                            {"id": "o_start", "type": "start_event", "label": "OCR Job Finished", "lane_id": "lane_ops"},
                            {"id": "o_cls", "type": "service_task", "label": "Apply Auto-Taxonomy", "lane_id": "lane_ops"},
                            {"id": "o_tmr", "type": "timer_event", "label": "4h Spot-Check Window", "lane_id": "lane_ops"},
                            {"id": "o_end", "type": "end_event", "label": "Indexed in Repository", "lane_id": "lane_ops"},
                        ],
                        transitions_json=[
                            {"from_node": "o_start", "to_node": "o_cls", "label": "Classify"},
                            {"from_node": "o_cls", "to_node": "o_tmr", "label": "Hold"},
                            {"from_node": "o_tmr", "to_node": "o_end", "label": "Release"},
                        ],
                    )

                    rule_contract = DocumentRoutingRule.objects.create(
                        tenant=tenant,
                        name="Contract Intake -> Launch BPM Pipeline",
                        description="Automatically files newly uploaded contracts, stamps intake tags, and starts the Contract Intake BPM process.",
                        process_definition=proc_contract,
                        core_rule_ref=core_rule,
                        rule_type="routing_distribution",
                        trigger_event="on_upload",
                        priority=10,
                        target_document_type="contract",
                        condition_logic_mode="all_and",
                        conditions_json=[
                            {"source": "document", "field": "document_type", "op": "eq", "value": "contract"},
                        ],
                        auto_populate_json={
                            "document_fields": {"tags": "contract-intake, bpm-automated"},
                            "metadata_fields": {"bpm_route_tier": "Executive Legal Review"},
                        },
                        route_action="trigger_process",
                        destination_folder=folder_0,
                        route_to_org_unit=ou_0,
                        route_to_user=user,
                        is_active=True,
                        owner=user,
                        execution_count=14,
                        match_count=11,
                        last_evaluated_at=now - timezone.timedelta(hours=3),
                    )

                    rule_validation = DocumentRoutingRule.objects.create(
                        tenant=tenant,
                        name="Confidential Classification Metadata Gate",
                        description="Validates confidential documents before compliance signoff and falls back to role queue when unmatched.",
                        process_definition=proc_policy,
                        rule_type="data_validation",
                        trigger_event="on_metadata_change",
                        priority=20,
                        target_classification="confidential",
                        condition_logic_mode="all_and",
                        conditions_json=[
                            {"source": "document", "field": "classification", "op": "eq", "value": "confidential"},
                        ],
                        validation_rules_json=[
                            {
                                "check": "required_metadata",
                                "field": "retention_code",
                                "message": "Confidential documents require a retention_code metadata value.",
                            }
                        ],
                        auto_populate_json={
                            "metadata_fields": {"compliance_gate": "Verified"},
                        },
                        else_branch_enabled=True,
                        else_action_json={
                            "route_action": "assign_role",
                            "metadata_fields": {"review_queue": "Standard Triage"},
                        },
                        route_action="populate_metadata",
                        route_to_role=role_0,
                        is_active=True,
                        owner=user,
                        execution_count=9,
                        match_count=7,
                        last_evaluated_at=now - timezone.timedelta(days=1),
                    )

                    DocumentRoutingRule.objects.create(
                        tenant=tenant,
                        name="High-Confidence OCR Folder Distribution",
                        description="Routes OCR-processed reports above 80.0% confidence into repository folders and assigns custodian.",
                        rule_type="conditional_branch",
                        trigger_event="on_ocr_complete",
                        priority=30,
                        target_document_type="report",
                        condition_logic_mode="all_and",
                        conditions_json=[
                            {"source": "ocr", "field": "confidence_score", "op": "gte", "value": "80.0"},
                        ],
                        route_action="move_to_folder",
                        destination_folder=folder_1,
                        route_to_user=user,
                        is_active=True,
                        owner=user,
                        execution_count=22,
                        match_count=19,
                        last_evaluated_at=now - timezone.timedelta(hours=1),
                    )

                    wh_contract = DocumentWebhookTrigger(
                        tenant=tenant,
                        name="ERP Contract Execution Event Stream",
                        description="Emits CloudEvents 1.0 HMAC-SHA256 signed envelopes whenever a contract BPM process completes.",
                        direction="outbound_webhook",
                        trigger_event="process.completed",
                        process_definition=proc_contract,
                        connector_ref=core_conn,
                        target_url="https://hooks.partner-erp.example/v1/dms/contract-completed",
                        http_method="post",
                        payload_format="cloudevents_json",
                        custom_headers={"X-NavERP-Channel": "dms-bpm"},
                        payload_template_json={"system": "NavERP-DMS", "module": "13.11"},
                        filter_document_type="contract",
                        retry_policy_max=5,
                        is_active=True,
                        owner=user,
                        last_status="simulated",
                        last_fired_at=now - timezone.timedelta(hours=2),
                        fire_count=6,
                        failure_count=0,
                        delivery_history_json=[
                            {
                                "event": "process.completed",
                                "timestamp": (now - timezone.timedelta(hours=2)).isoformat(),
                                "status": "simulated",
                                "signature_header": "sha256=demo_seeded_digest",
                                "payload": {"specversion": "1.0", "type": "com.naverp.documents.process.completed"},
                            }
                        ],
                    )
                    wh_contract.generate_signing_secret()
                    wh_contract.save()

                    wh_policy = DocumentWebhookTrigger(
                        tenant=tenant,
                        name="Compliance Policy Status Callback",
                        description="Middleware callback subscription monitoring regulatory policy lifecycle state changes.",
                        direction="middleware_callback",
                        trigger_event="document.status_changed",
                        process_definition=proc_policy,
                        target_url="https://middleware.partner-erp.example/callbacks/policy-status",
                        http_method="put",
                        payload_format="json",
                        custom_headers={"X-Compliance-Feed": "policy-audit"},
                        retry_policy_max=3,
                        is_active=True,
                        owner=user,
                        last_status="never_fired",
                    )
                    wh_policy.generate_signing_secret()
                    wh_policy.save()

                    wh_inbound = DocumentWebhookTrigger(
                        tenant=tenant,
                        name="External Capture Inbound Webhook",
                        description="Inbound endpoint trigger accepting signed partner capture events to initiate OCR triage.",
                        direction="inbound_webhook",
                        trigger_event="inbound.trigger",
                        process_definition=proc_ocr,
                        http_method="post",
                        payload_format="json",
                        retry_policy_max=3,
                        is_active=True,
                        owner=user,
                        last_status="simulated",
                        last_fired_at=now - timezone.timedelta(days=1),
                        fire_count=3,
                    )
                    wh_inbound.generate_signing_secret()
                    wh_inbound.save()

                    if docs_list:
                        doc0 = docs_list[0]
                        doc1 = docs_list[1] if len(docs_list) > 1 else doc0
                        doc2 = docs_list[2] if len(docs_list) > 2 else doc0
                        doc3 = docs_list[3] if len(docs_list) > 3 else doc1

                        DocumentProcessInstance.objects.create(
                            tenant=tenant,
                            process_definition=proc_contract,
                            document=doc0,
                            triggered_by_rule=rule_contract,
                            approval_workflow=existing_approval_wf,
                            department=ou_0,
                            initiated_by=user,
                            current_assignee=user,
                            status="completed",
                            current_node_id="n_end",
                            current_node_label="Contract Executed & Archived",
                            started_at=now - timezone.timedelta(hours=30),
                            due_at=now + timezone.timedelta(hours=18),
                            completed_at=now - timezone.timedelta(hours=12),
                            cycle_time_minutes=1080,
                            rework_count=0,
                            is_sla_breached=False,
                            is_conformant=True,
                            variant_signature="n_start -> n_ocr -> n_gw -> n_legal -> n_whk -> n_end",
                            step_trace_json=[
                                {"node_id": "n_start", "node_type": "start_event", "label": "Contract Received", "lane": "lane_intake", "entered_at": (now - timezone.timedelta(hours=30)).isoformat(), "exited_at": (now - timezone.timedelta(hours=30)).isoformat(), "duration_minutes": 0, "outcome": "started", "actor": user.username},
                                {"node_id": "n_ocr", "node_type": "service_task", "label": "OCR & Clause Extraction", "lane": "lane_intake", "entered_at": (now - timezone.timedelta(hours=30)).isoformat(), "exited_at": (now - timezone.timedelta(hours=29)).isoformat(), "duration_minutes": 60, "outcome": "completed", "actor": "system"},
                                {"node_id": "n_gw", "node_type": "exclusive_gateway", "label": "High Risk / Confidential?", "lane": "lane_legal", "entered_at": (now - timezone.timedelta(hours=29)).isoformat(), "exited_at": (now - timezone.timedelta(hours=28)).isoformat(), "duration_minutes": 60, "outcome": "high_risk", "actor": user.username},
                                {"node_id": "n_legal", "node_type": "approval_subprocess", "label": "Legal & CFO Approval", "lane": "lane_exec", "entered_at": (now - timezone.timedelta(hours=28)).isoformat(), "exited_at": (now - timezone.timedelta(hours=13)).isoformat(), "duration_minutes": 900, "outcome": "approved", "actor": user.username},
                                {"node_id": "n_whk", "node_type": "webhook_task", "label": "Notify ERP Downstream", "lane": "lane_exec", "entered_at": (now - timezone.timedelta(hours=13)).isoformat(), "exited_at": (now - timezone.timedelta(hours=12)).isoformat(), "duration_minutes": 60, "outcome": "simulated", "actor": "system"},
                                {"node_id": "n_end", "node_type": "end_event", "label": "Contract Executed & Archived", "lane": "lane_exec", "entered_at": (now - timezone.timedelta(hours=12)).isoformat(), "exited_at": (now - timezone.timedelta(hours=12)).isoformat(), "duration_minutes": 0, "outcome": "completed", "actor": user.username},
                            ],
                            context_variables_json={"contract_tier": "Tier-1", "auto_routed": True},
                        )

                        DocumentProcessInstance.objects.create(
                            tenant=tenant,
                            process_definition=proc_contract,
                            document=doc1,
                            triggered_by_rule=rule_contract,
                            department=ou_0,
                            initiated_by=user,
                            current_assignee=user,
                            status="completed",
                            current_node_id="n_end",
                            current_node_label="Contract Executed & Archived",
                            started_at=now - timezone.timedelta(hours=90),
                            due_at=now - timezone.timedelta(hours=42),
                            completed_at=now - timezone.timedelta(hours=20),
                            cycle_time_minutes=4200,
                            rework_count=2,
                            is_sla_breached=True,
                            is_conformant=False,
                            variant_signature="n_start -> n_ocr -> n_gw -> n_legal -> n_gw -> n_legal -> n_end",
                            step_trace_json=[
                                {"node_id": "n_start", "node_type": "start_event", "label": "Contract Received", "lane": "lane_intake", "entered_at": (now - timezone.timedelta(hours=90)).isoformat(), "exited_at": (now - timezone.timedelta(hours=90)).isoformat(), "duration_minutes": 0, "outcome": "started", "actor": user.username},
                                {"node_id": "n_legal", "node_type": "approval_subprocess", "label": "Legal & CFO Approval", "lane": "lane_exec", "entered_at": (now - timezone.timedelta(hours=88)).isoformat(), "exited_at": (now - timezone.timedelta(hours=20)).isoformat(), "duration_minutes": 4080, "outcome": "returned_then_approved", "actor": user.username},
                                {"node_id": "n_end", "node_type": "end_event", "label": "Contract Executed & Archived", "lane": "lane_exec", "entered_at": (now - timezone.timedelta(hours=20)).isoformat(), "exited_at": (now - timezone.timedelta(hours=20)).isoformat(), "duration_minutes": 0, "outcome": "completed", "actor": user.username},
                            ],
                            context_variables_json={"rework_reason": "Updated indemnity clause"},
                        )

                        DocumentProcessInstance.objects.create(
                            tenant=tenant,
                            process_definition=proc_contract,
                            document=doc2,
                            triggered_by_rule=rule_contract,
                            department=ou_0,
                            initiated_by=user,
                            current_assignee=user,
                            status="waiting_approval",
                            current_node_id="n_legal",
                            current_node_label="Legal & CFO Approval",
                            started_at=now - timezone.timedelta(hours=10),
                            due_at=now + timezone.timedelta(hours=38),
                            variant_signature="n_start -> n_ocr -> n_gw -> n_legal",
                            step_trace_json=[
                                {"node_id": "n_start", "node_type": "start_event", "label": "Contract Received", "lane": "lane_intake", "entered_at": (now - timezone.timedelta(hours=10)).isoformat(), "exited_at": (now - timezone.timedelta(hours=10)).isoformat(), "duration_minutes": 0, "outcome": "started", "actor": user.username},
                                {"node_id": "n_ocr", "node_type": "service_task", "label": "OCR & Clause Extraction", "lane": "lane_intake", "entered_at": (now - timezone.timedelta(hours=10)).isoformat(), "exited_at": (now - timezone.timedelta(hours=9)).isoformat(), "duration_minutes": 45, "outcome": "completed", "actor": "system"},
                                {"node_id": "n_legal", "node_type": "approval_subprocess", "label": "Legal & CFO Approval", "lane": "lane_exec", "entered_at": (now - timezone.timedelta(hours=9)).isoformat(), "exited_at": None, "duration_minutes": 540, "outcome": "pending", "actor": user.username},
                            ],
                        )

                        DocumentProcessInstance.objects.create(
                            tenant=tenant,
                            process_definition=proc_policy,
                            document=doc3,
                            triggered_by_rule=rule_validation,
                            department=ou_1,
                            initiated_by=user,
                            current_assignee=user,
                            status="running",
                            current_node_id="p_rev",
                            current_node_label="Compliance Clause Review",
                            started_at=now - timezone.timedelta(hours=4),
                            due_at=now + timezone.timedelta(hours=68),
                            variant_signature="p_start -> p_rev",
                            step_trace_json=[
                                {"node_id": "p_start", "node_type": "start_event", "label": "Policy Draft Submitted", "lane": "lane_comp", "entered_at": (now - timezone.timedelta(hours=4)).isoformat(), "exited_at": (now - timezone.timedelta(hours=4)).isoformat(), "duration_minutes": 0, "outcome": "started", "actor": user.username},
                                {"node_id": "p_rev", "node_type": "user_task", "label": "Compliance Clause Review", "lane": "lane_comp", "entered_at": (now - timezone.timedelta(hours=4)).isoformat(), "exited_at": None, "duration_minutes": 240, "outcome": "pending", "actor": user.username},
                            ],
                        )

                        DocumentProcessDefinition.objects.filter(pk=proc_contract.pk).update(instance_count=3)
                        DocumentProcessDefinition.objects.filter(pk=proc_policy.pk).update(instance_count=1)

                # ---------------------------------------------------------
                # 13.12 Integration & API Ecosystem Demo Data
                # ---------------------------------------------------------
                if not DocumentExternalConnector.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding 13.12 Integration & API Ecosystem records for '{tenant.slug}'...")
                    tenant_docs = list(Document.objects.filter(tenant=tenant).order_by("created_at")[:3])
                    first_folder = DocumentFolder.objects.filter(tenant=tenant).first()
                    first_schema = MetadataSchema.objects.filter(tenant=tenant).first()
                    first_party = Party.objects.filter(tenant=tenant).first()
                    first_webhook = DocumentWebhookTrigger.objects.filter(tenant=tenant).first()

                    conn_sap = DocumentExternalConnector.objects.create(
                        tenant=tenant,
                        name="SAP S/4HANA Procurement Sync",
                        connector_family="erp",
                        provider="sap",
                        auth_mode="oauth2",
                        sync_direction="bidirectional",
                        status="connected",
                        base_url="https://sap-api.example.com/odata/v4",
                        conflict_policy="dms_wins",
                        is_sandbox=True,
                        default_folder=first_folder,
                        default_schema=first_schema,
                        owner=user,
                        last_sync_at=timezone.now(),
                        last_sync_status="simulated_ok",
                    )
                    conn_sap.generate_auth_secret()
                    conn_sap.save(update_fields=["auth_secret", "auth_secret_prefix"])

                    conn_sfdc = DocumentExternalConnector.objects.create(
                        tenant=tenant,
                        name="Salesforce Enterprise CRM",
                        connector_family="crm",
                        provider="salesforce",
                        auth_mode="oauth2",
                        sync_direction="bidirectional",
                        status="connected",
                        base_url="https://login.salesforce.example.com/services/data/v59.0",
                        conflict_policy="keep_newest",
                        is_sandbox=True,
                        default_folder=first_folder,
                        owner=user,
                    )

                    conn_email = DocumentExternalConnector.objects.create(
                        tenant=tenant,
                        name="Microsoft 365 Legal & AP Intake",
                        connector_family="email_calendar",
                        provider="outlook_365",
                        auth_mode="oauth2",
                        sync_direction="inbound",
                        status="connected",
                        inbound_email_alias=f"intake@{tenant.slug}.naverp.example.com",
                        auto_ocr_on_capture=True,
                        deduplicate_by_hash=True,
                        is_sandbox=True,
                        default_folder=first_folder,
                        owner=user,
                    )

                    conn_gdrive = DocumentExternalConnector.objects.create(
                        tenant=tenant,
                        name="Google Shared Drives Archive",
                        connector_family="cloud_storage",
                        provider="google_drive",
                        auth_mode="service_account",
                        sync_direction="bidirectional",
                        status="connected",
                        remote_root_path="/Shared Drives/Corporate DMS",
                        include_shared_drives=True,
                        conflict_policy="create_branch",
                        is_sandbox=True,
                        default_folder=first_folder,
                        owner=user,
                    )

                    if tenant_docs:
                        ExternalRecordLink.objects.create(
                            tenant=tenant,
                            connector=conn_sap,
                            document=tenant_docs[0],
                            party=first_party,
                            external_system="sap",
                            external_object_type="purchase_order",
                            external_record_id="PO-4500019283",
                            external_record_label="Q4 Enterprise Software PO",
                            external_url="https://sap-api.example.com/po/4500019283",
                            sync_direction="bidirectional",
                            sync_status="synced",
                            last_synced_at=timezone.now(),
                            linked_by=user,
                        )
                    if len(tenant_docs) > 1:
                        ExternalRecordLink.objects.create(
                            tenant=tenant,
                            connector=conn_sfdc,
                            document=tenant_docs[1],
                            party=first_party,
                            external_system="salesforce",
                            external_object_type="crm_opportunity",
                            external_record_id="SFDC-OPP-90412",
                            external_record_label="Global MSA Renewal",
                            external_url="https://crm.example.com/opp/90412",
                            sync_direction="bidirectional",
                            sync_status="linked",
                            linked_by=user,
                        )

                    DocumentSyncJob.objects.create(
                        tenant=tenant,
                        connector=conn_gdrive,
                        target_folder=first_folder,
                        job_type="delta_sync",
                        direction="bidirectional",
                        status="completed",
                        started_at=timezone.now() - timezone.timedelta(minutes=12),
                        completed_at=timezone.now() - timezone.timedelta(minutes=10),
                        items_scanned=24,
                        items_created=6,
                        items_updated=4,
                        items_skipped=14,
                        conflicts_detected=0,
                        cursor_before="cur_init",
                        cursor_after="cur_20261127_01",
                        triggered_by=user,
                    )
                    DocumentSyncJob.objects.create(
                        tenant=tenant,
                        connector=conn_email,
                        target_folder=first_folder,
                        job_type="email_ingest",
                        direction="inbound",
                        status="completed",
                        started_at=timezone.now() - timezone.timedelta(minutes=5),
                        completed_at=timezone.now() - timezone.timedelta(minutes=4),
                        items_scanned=8,
                        items_created=3,
                        items_updated=0,
                        items_skipped=5,
                        triggered_by=user,
                    )

                    DocumentApiApp.objects.create(
                        tenant=tenant,
                        name="ERP Portal Embedded Picker & REST App",
                        description="REST v1 and embedded UI widget integration for external portals.",
                        app_type="rest_client",
                        environment="sandbox",
                        api_protocol="rest_v1",
                        allowed_scopes="documents.read documents.write search.query",
                        cors_origins_json=["https://portal.example.com"],
                        sandbox_test_mode=True,
                        sandbox_watermark_enabled=True,
                        sdk_language="python",
                        status="sandbox_active",
                        request_count_30d=1420,
                        webhook_trigger=first_webhook,
                        owner=user,
                    )
                    DocumentApiApp.objects.create(
                        tenant=tenant,
                        name="Analytics GraphQL Query Service",
                        description="GraphQL metadata and document discovery client.",
                        app_type="graphql_client",
                        environment="staging",
                        api_protocol="graphql",
                        allowed_scopes="documents.read search.query",
                        graphql_introspection_enabled=True,
                        sandbox_test_mode=True,
                        sdk_language="typescript",
                        status="review",
                        request_count_30d=380,
                        owner=user,
                    )

                # ---------------------------------------------------------
                # 13.13 Mobile Document Access Demo Data
                # ---------------------------------------------------------
                if not MobileDevice.objects.filter(tenant=tenant).exists():
                    self.stdout.write(f"Seeding 13.13 Mobile Document Access records for '{tenant.slug}'...")
                    mobile_docs = list(Document.objects.filter(tenant=tenant).order_by("created_at")[:4])
                    mobile_approval_request = DocumentApprovalRequest.objects.filter(tenant=tenant).first()
                    now = timezone.now()

                    device_iphone = MobileDevice.objects.create(
                        tenant=tenant,
                        device_name="iPhone 15 Pro - Legal Counsel",
                        platform="ios",
                        os_version="iOS 18.2",
                        app_version="3.0.0",
                        managed_mode="corporate",
                        status="active",
                        owner=user,
                        push_enabled=True,
                        biometric_enabled=True,
                        offline_access_enabled=True,
                        container_encrypted=True,
                        corporate_data_separation=True,
                        last_seen_at=now - timezone.timedelta(minutes=12),
                    )
                    device_pixel = MobileDevice.objects.create(
                        tenant=tenant,
                        device_name="Pixel 9 - Procurement Lead",
                        platform="android",
                        os_version="Android 15",
                        app_version="3.0.0",
                        managed_mode="byod",
                        status="active",
                        owner=user,
                        push_enabled=True,
                        biometric_enabled=True,
                        offline_access_enabled=True,
                        container_encrypted=True,
                        corporate_data_separation=True,
                        last_seen_at=now - timezone.timedelta(hours=3),
                    )
                    device_ipad = MobileDevice.objects.create(
                        tenant=tenant,
                        device_name="iPad Air - Records Room Kiosk",
                        platform="ios",
                        os_version="iPadOS 18.1",
                        app_version="2.9.4",
                        managed_mode="shared",
                        status="suspended",
                        owner=user,
                        push_enabled=False,
                        biometric_enabled=False,
                        offline_access_enabled=False,
                        container_encrypted=True,
                        corporate_data_separation=True,
                        last_seen_at=now - timezone.timedelta(days=6),
                    )
                    MobileDevice.objects.create(
                        tenant=tenant,
                        device_name="Galaxy Tab - Field Auditor",
                        platform="android",
                        os_version="Android 14",
                        app_version="3.0.0",
                        managed_mode="corporate",
                        status="pending",
                        owner=user,
                        push_enabled=True,
                        biometric_enabled=True,
                        offline_access_enabled=True,
                        container_encrypted=True,
                        corporate_data_separation=True,
                    )

                    capture1 = MobileCaptureJob.objects.create(
                        tenant=tenant,
                        title="Vendor NDA intake scan",
                        source="camera_scan",
                        pages_captured=6,
                        auto_crop=True,
                        perspective_correction=True,
                        ocr_enabled=True,
                        ocr_status="completed",
                        ocr_text="MUTUAL NON-DISCLOSURE AGREEMENT\nEffective Date: 2026-11-02\nVendor: Northwind Components Ltd.",
                        status="completed",
                        device=device_iphone,
                        document=mobile_docs[0] if mobile_docs else None,
                        captured_by=user,
                        captured_at=now - timezone.timedelta(hours=5),
                    )
                    capture2 = MobileCaptureJob.objects.create(
                        tenant=tenant,
                        title="Signed lease amendment - page 2",
                        source="photo_library",
                        pages_captured=2,
                        auto_crop=True,
                        perspective_correction=True,
                        ocr_enabled=True,
                        ocr_status="processing",
                        status="processing",
                        device=device_pixel,
                        document=mobile_docs[1] if len(mobile_docs) > 1 else None,
                        captured_by=user,
                        captured_at=now - timezone.timedelta(minutes=40),
                    )
                    MobileCaptureJob.objects.create(
                        tenant=tenant,
                        title="ISO certificate whiteboard photo",
                        source="camera_scan",
                        pages_captured=1,
                        auto_crop=False,
                        perspective_correction=True,
                        ocr_enabled=True,
                        ocr_status="failed",
                        status="failed",
                        device=device_ipad,
                        captured_by=user,
                        captured_at=now - timezone.timedelta(days=2),
                        notes="Glare on the certificate seal - retake required.",
                    )
                    MobileCaptureJob.objects.create(
                        tenant=tenant,
                        title="Supplier insurance certificate batch",
                        source="file_import",
                        pages_captured=12,
                        auto_crop=False,
                        perspective_correction=False,
                        ocr_enabled=False,
                        ocr_status="skipped",
                        status="review",
                        device=device_pixel,
                        captured_by=user,
                        captured_at=now - timezone.timedelta(hours=1),
                    )

                    if mobile_approval_request is not None:
                        MobileApprovalAction.objects.create(
                            tenant=tenant,
                            approval_request=mobile_approval_request,
                            device=device_iphone,
                            action="approve",
                            status="completed",
                            biometric_verified=True,
                            decision_note="Reviewed on mobile - approved.",
                            acted_by=user,
                            acted_at=now - timezone.timedelta(hours=2),
                        )
                        MobileApprovalAction.objects.create(
                            tenant=tenant,
                            approval_request=mobile_approval_request,
                            device=device_pixel,
                            action="sign",
                            status="completed",
                            biometric_verified=True,
                            signature_captured=True,
                            decision_note="Signed from the Pixel during the vendor call.",
                            acted_by=user,
                            acted_at=now - timezone.timedelta(hours=1),
                        )
                        MobileApprovalAction.objects.create(
                            tenant=tenant,
                            approval_request=mobile_approval_request,
                            device=device_ipad,
                            action="request_changes",
                            status="pending",
                            biometric_verified=False,
                            decision_note="Clause 4 needs legal redline before signing.",
                            acted_by=user,
                        )

                    MobileNotification.objects.create(
                        tenant=tenant,
                        title="NDA assigned for review",
                        message="Vendor NDA intake scan is ready for your review.",
                        category="document_assigned",
                        priority="high",
                        status="read",
                        device=device_iphone,
                        recipient=user,
                        document=mobile_docs[0] if mobile_docs else None,
                        sent_at=now - timezone.timedelta(hours=4, minutes=50),
                        read_at=now - timezone.timedelta(hours=4, minutes=20),
                    )
                    MobileNotification.objects.create(
                        tenant=tenant,
                        title="Approval requested: lease amendment",
                        message="One-tap approval requested for the lease amendment.",
                        category="approval_requested",
                        priority="critical",
                        status="delivered",
                        device=device_pixel,
                        recipient=user,
                        document=mobile_docs[1] if len(mobile_docs) > 1 else None,
                        due_at=now + timezone.timedelta(hours=20),
                        sent_at=now - timezone.timedelta(minutes=35),
                    )
                    MobileNotification.objects.create(
                        tenant=tenant,
                        title="Retention deadline approaching",
                        message="A controlled record hits its retention cutoff in 3 days.",
                        category="deadline_reminder",
                        priority="normal",
                        status="queued",
                        device=device_iphone,
                        recipient=user,
                        due_at=now + timezone.timedelta(days=3),
                    )
                    MobileNotification.objects.create(
                        tenant=tenant,
                        title="Device suspended: kiosk offline",
                        message="iPad Air kiosk has not synced for 6 days - container suspended.",
                        category="security_alert",
                        priority="high",
                        status="sent",
                        device=device_ipad,
                        recipient=user,
                        sent_at=now - timezone.timedelta(days=1),
                    )

                # ---------------------------------------------------------
                # 13.14 Document Archival & Long-Term Preservation Demo Data
                # ---------------------------------------------------------
                if not ArchivePolicy.objects.filter(tenant=tenant).exists():
                    from decimal import Decimal
                    import secrets as _secrets

                    self.stdout.write(f"Seeding 13.14 Archival & Preservation records for tenant '{tenant.slug}'...")
                    now = timezone.now()
                    arch_docs = list(Document.objects.filter(tenant=tenant).order_by("pk")[:4])
                    arch_vols = list(StorageVolume.objects.filter(tenant=tenant).order_by("pk"))
                    cold_vol = next((v for v in arch_vols if v.tier in ("cold", "glacier_archive")), arch_vols[0] if arch_vols else None)
                    hot_vol = next((v for v in arch_vols if v.tier in ("hot", "warm")), arch_vols[0] if arch_vols else None)
                    arch_folder = DocumentFolder.objects.filter(tenant=tenant).order_by("pk").first()
                    arch_retention = RetentionSchedule.objects.filter(tenant=tenant).order_by("pk").first()
                    arch_decl = RecordDeclaration.objects.filter(tenant=tenant).order_by("pk").first()
                    arch_proc = DocumentProcessDefinition.objects.filter(tenant=tenant).order_by("pk").first()

                    pol_fin = ArchivePolicy(
                        tenant=tenant,
                        name="Financial Records 7-Year Cold Archive",
                        code="ARCH-FIN-7Y",
                        description="Archives financial and contract records modified over 365 days ago into PDF/A-2b BagIt compliance vaults.",
                        trigger_type="age_modified",
                        age_threshold_days=365,
                        target_folder=arch_folder,
                        target_document_type="all",
                        min_classification="internal",
                        retention_schedule=arch_retention,
                        target_volume=cold_vol,
                        workflow_definition=arch_proc,
                        department=org_unit,
                        default_target_format="pdf_a_2b",
                        default_package_format="bagit",
                        default_worm_mode="compliance",
                        default_worm_retention_years=7,
                        auto_normalize_on_archive=True,
                        auto_anchor_on_archive=True,
                        requires_approval=True,
                        default_rehydration_tier="standard",
                        cooldown_days=120,
                        fixity_check_interval_days=90,
                        is_active=True,
                        priority=10,
                        owner=user,
                    )
                    pol_fin.full_clean()
                    pol_fin.save()

                    pol_sop = ArchivePolicy(
                        tenant=tenant,
                        name="Published SOP Long-Term Preservation",
                        code="ARCH-SOP-5Y",
                        description="Preserves published SOPs older than 180 days with governance-mode WORM.",
                        trigger_type="age_published",
                        age_threshold_days=180,
                        target_document_type="sop",
                        min_classification="public",
                        target_volume=cold_vol,
                        default_target_format="pdf_a_2b",
                        default_package_format="mets_premis",
                        default_worm_mode="governance",
                        default_worm_retention_years=5,
                        auto_normalize_on_archive=True,
                        default_rehydration_tier="expedited",
                        cooldown_days=60,
                        fixity_check_interval_days=60,
                        is_active=True,
                        priority=20,
                        owner=user,
                    )
                    pol_sop.full_clean()
                    pol_sop.save()

                    pol_cutoff = ArchivePolicy(
                        tenant=tenant,
                        name="Retention Cutoff Event Trigger",
                        code="ARCH-CUTOFF",
                        description="Event-driven policy targeting records past retention cutoff.",
                        trigger_type="event_cutoff",
                        target_document_type="all",
                        min_classification="internal",
                        retention_schedule=arch_retention,
                        target_volume=cold_vol,
                        default_target_format="pdf_a_3b",
                        default_package_format="bagit",
                        default_worm_mode="compliance",
                        default_worm_retention_years=10,
                        is_active=True,
                        priority=30,
                        owner=user,
                    )
                    pol_cutoff.full_clean()
                    pol_cutoff.save()

                    pol_manual = ArchivePolicy(
                        tenant=tenant,
                        name="Ad-Hoc Contract Hold Archive (Inactive)",
                        code="ARCH-MANUAL",
                        description="Manual archival profile held inactive for exceptional legal deposits.",
                        trigger_type="manual",
                        target_document_type="contract",
                        min_classification="confidential",
                        default_target_format="original",
                        default_package_format="zip_manifest",
                        default_worm_mode="none",
                        default_worm_retention_years=0,
                        is_active=False,
                        priority=90,
                        owner=user,
                    )
                    pol_manual.full_clean()
                    pol_manual.save()

                    if arch_docs:
                        d0 = arch_docs[0]
                        d1 = arch_docs[1] if len(arch_docs) > 1 else d0
                        d2 = arch_docs[2] if len(arch_docs) > 2 else d0
                        d0_vers = list(DocumentVersion.objects.filter(tenant=tenant, document=d0).order_by("pk"))
                        d1_vers = list(DocumentVersion.objects.filter(tenant=tenant, document=d1).order_by("pk"))
                        d2_vers = list(DocumentVersion.objects.filter(tenant=tenant, document=d2).order_by("pk"))

                        pkg_aip = ArchivalPackage(
                            tenant=tenant,
                            title="Annual SOP Master AIP (Compliance Locked)",
                            document=d0,
                            version=d0_vers[-1] if d0_vers else None,
                            policy=pol_fin,
                            storage_volume=cold_vol,
                            original_folder=arch_folder,
                            record_declaration=arch_decl,
                            package_type="aip",
                            package_format="bagit",
                            oais_status="preserved_aip",
                            storage_location="glacier/2026/sop-master-aip",
                            archive_size_bytes=4194304,
                            detected_mime_type="application/pdf",
                            pronom_puid="fmt/477",
                            preservation_format="pdf_a_2b",
                            format_risk_level="low",
                            checksum_algorithm="sha256",
                            expected_checksum="a" * 64,
                            worm_mode="compliance",
                            worm_retain_until=now.date() + timezone.timedelta(days=2555),
                            vault_lock_state="unlocked",
                            anchor_method="internal_chain_hash",
                            anchor_status="anchored",
                            anchored_at=now - timezone.timedelta(days=5),
                            archived_by=user,
                            archived_at=now - timezone.timedelta(days=10),
                            premis_agents_json=[{"role": "ingester", "name": user.username}],
                            premis_rights_json={"basis": "statute", "retention_years": 7},
                            bag_manifest_json={"bag_version": "1.0", "payload_files": 1},
                        )
                        pkg_aip.append_premis_event("ingestion", "success", "Ingested BagIt AIP package.", actor_name=user.username)
                        pkg_aip.full_clean()
                        pkg_aip.save()
                        pkg_aip.anchor_merkle_root = pkg_aip.compute_merkle_root()
                        pkg_aip.anchor_proof_json = {"method": "internal_chain_hash", "merkle_root": pkg_aip.anchor_merkle_root, "external_submitted": False}
                        pkg_aip.save()
                        pkg_aip.advance_vault_lock(user)
                        pkg_aip.advance_vault_lock(user)

                        pkg_gov = ArchivalPackage(
                            tenant=tenant,
                            title="Executed NDA Governance AIP",
                            document=d1,
                            version=d1_vers[-1] if d1_vers else None,
                            policy=pol_sop,
                            storage_volume=cold_vol,
                            package_type="aip",
                            package_format="mets_premis",
                            oais_status="preserved_aip",
                            storage_location="cold/2026/nda-gov-aip",
                            archive_size_bytes=1572864,
                            detected_mime_type="application/pdf",
                            pronom_puid="fmt/354",
                            preservation_format="pdf_a_1b",
                            format_risk_level="moderate",
                            checksum_algorithm="sha256",
                            expected_checksum="b" * 64,
                            worm_mode="governance",
                            worm_retain_until=now.date() + timezone.timedelta(days=1825),
                            vault_lock_state="lock_in_progress",
                            anchor_method="rfc_3161_tsa",
                            anchor_status="pending_confirmation",
                            archived_by=user,
                            archived_at=now - timezone.timedelta(days=4),
                        )
                        pkg_gov.append_premis_event("ingestion", "success", "Created governance AIP.", actor_name=user.username)
                        pkg_gov.full_clean()
                        pkg_gov.save()

                        pkg_sip = ArchivalPackage(
                            tenant=tenant,
                            title="Incoming Technical Spec SIP (Pending Size)",
                            document=d2,
                            version=d2_vers[-1] if d2_vers else None,
                            policy=pol_cutoff,
                            storage_volume=cold_vol,
                            package_type="sip",
                            package_format="zip_manifest",
                            oais_status="ingesting_sip",
                            archive_size_bytes=None,
                            detected_mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                            pronom_puid="fmt/412",
                            preservation_format="original",
                            format_risk_level="high",
                            checksum_algorithm="sha256",
                            fixity_status="unverified",
                            worm_mode="none",
                            archived_by=user,
                        )
                        pkg_sip.full_clean()
                        pkg_sip.save()

                        pkg_quar = ArchivalPackage(
                            tenant=tenant,
                            title="Legacy Binary Export (Fixity Mismatch)",
                            document=d0,
                            version=d0_vers[0] if d0_vers else None,
                            policy=pol_sop,
                            storage_volume=cold_vol,
                            package_type="aip",
                            package_format="native_flat",
                            oais_status="quarantined",
                            archive_size_bytes=786432,
                            pronom_puid="fmt/40",
                            preservation_format="other",
                            format_risk_level="obsolete",
                            checksum_algorithm="md5_legacy",
                            expected_checksum="c" * 32,
                            last_computed_checksum="d" * 32,
                            fixity_status="mismatch",
                            last_fixity_check_at=now - timezone.timedelta(hours=6),
                            fixity_check_count=2,
                            worm_mode="governance",
                            archived_by=user,
                            archived_at=now - timezone.timedelta(days=20),
                            notes="Flagged for obsolescence migration to PDF/A-2b.",
                        )
                        pkg_quar.full_clean()
                        pkg_quar.save()

                        pkg_dip = ArchivalPackage(
                            tenant=tenant,
                            title="External Counsel Dissemination DIP",
                            document=d1,
                            version=d1_vers[0] if d1_vers else None,
                            storage_volume=hot_vol,
                            package_type="dip",
                            package_format="bagit",
                            oais_status="disseminated_dip",
                            archive_size_bytes=262144,
                            pronom_puid="fmt/477",
                            preservation_format="pdf_a_2b",
                            format_risk_level="low",
                            checksum_algorithm="sha256",
                            fixity_status="unverified",
                            worm_mode="none",
                            archived_by=user,
                        )
                        pkg_dip.full_clean()
                        pkg_dip.save()

                        if d0_vers:
                            mig1 = FormatMigrationJob(
                                tenant=tenant,
                                document=d0,
                                source_version=d0_vers[0],
                                target_version=d0_vers[-1] if len(d0_vers) > 1 else None,
                                archival_package=pkg_aip,
                                policy=pol_fin,
                                migration_type="pdf_a_conversion",
                                job_status="completed",
                                source_format="PDF 1.4",
                                source_pronom_puid="fmt/18",
                                target_format="pdf_a_2b",
                                target_pronom_puid="fmt/477",
                                keep_original_bitstream=True,
                                conversion_engine="libreoffice_headless",
                                engine_version="7.6",
                                validation_status="passed",
                                validation_profile="PDF/A-2b (ISO 19005-2)",
                                validation_report_json={"compliant": True, "errors": 0},
                                premis_event_recorded=True,
                                requested_by=user,
                                started_at=now - timezone.timedelta(days=9),
                                completed_at=now - timezone.timedelta(days=9) + timezone.timedelta(minutes=3),
                            )
                            mig1.full_clean()
                            mig1.save()

                            mig2 = FormatMigrationJob(
                                tenant=tenant,
                                document=d0,
                                source_version=d0_vers[0],
                                archival_package=pkg_quar,
                                policy=pol_sop,
                                migration_type="obsolescence_migration",
                                job_status="queued",
                                source_format="Legacy DOC",
                                source_pronom_puid="fmt/40",
                                target_format="pdf_a_2b",
                                target_pronom_puid="fmt/477",
                                keep_original_bitstream=True,
                                conversion_engine="manual_upload",
                                validation_status="not_validated",
                                requested_by=user,
                            )
                            mig2.full_clean()
                            mig2.save()

                        if d1_vers:
                            mig3 = FormatMigrationJob(
                                tenant=tenant,
                                document=d1,
                                source_version=d1_vers[0],
                                archival_package=pkg_gov,
                                policy=pol_sop,
                                migration_type="pdf_a_validation",
                                job_status="completed_with_warnings",
                                source_format="PDF/A-1b",
                                source_pronom_puid="fmt/354",
                                target_format="pdf_a_2b",
                                target_pronom_puid="fmt/477",
                                keep_original_bitstream=True,
                                conversion_engine="verapdf_validator",
                                engine_version="1.26",
                                validation_status="passed_with_warnings",
                                validation_profile="PDF/A-2b (ISO 19005-2)",
                                validation_report_json={"compliant": True, "warnings": 2},
                                requested_by=user,
                                started_at=now - timezone.timedelta(days=3),
                                completed_at=now - timezone.timedelta(days=3) + timezone.timedelta(minutes=1),
                            )
                            mig3.full_clean()
                            mig3.save()

                        if d2_vers:
                            mig4 = FormatMigrationJob(
                                tenant=tenant,
                                document=d2,
                                source_version=d2_vers[0],
                                archival_package=pkg_sip,
                                policy=pol_cutoff,
                                migration_type="normalization_ingest",
                                job_status="failed",
                                source_format="DOCX",
                                source_pronom_puid="fmt/412",
                                target_format="tiff_uncompressed",
                                keep_original_bitstream=True,
                                conversion_engine="ghostscript",
                                validation_status="failed",
                                validation_profile="TIFF Archival Baseline",
                                error_message="Font substitution error reported during manual validation intake.",
                                requested_by=user,
                                started_at=now - timezone.timedelta(days=1),
                                completed_at=now - timezone.timedelta(days=1),
                            )
                            mig4.full_clean()
                            mig4.save()

                        ret1 = ArchiveRetrievalRequest(
                            tenant=tenant,
                            title="Quarterly Internal Audit Rehydration",
                            archival_package=pkg_aip,
                            document=d0,
                            request_type="temporary_rehydration",
                            retrieval_tier="standard",
                            estimated_sla_hours=Decimal("12.00"),
                            status="requested",
                            target_volume=hot_vol,
                            business_justification="Quarterly statutory audit review requiring verified AIP inspection.",
                            access_duration_hours=72,
                            requested_by=user,
                            recipient_party=party,
                        )
                        ret1.full_clean()
                        ret1.save()

                        ret2 = ArchiveRetrievalRequest(
                            tenant=tenant,
                            title="Regulatory Inspection expedited pull",
                            archival_package=pkg_gov,
                            document=d1,
                            request_type="dip_export",
                            retrieval_tier="expedited",
                            estimated_sla_hours=None,
                            status="approved",
                            target_volume=hot_vol,
                            business_justification="External regulator requested NDA governance archive evidence.",
                            access_duration_hours=48,
                            requested_by=user,
                            approved_by=user,
                            approved_at=now - timezone.timedelta(hours=5),
                            legal_hold_checked=True,
                        )
                        ret2.full_clean()
                        ret2.save()

                        ret3 = ArchiveRetrievalRequest(
                            tenant=tenant,
                            title="External Counsel Read-Only Grant",
                            archival_package=pkg_dip,
                            document=d1,
                            request_type="external_access_grant",
                            retrieval_tier="high_priority",
                            estimated_sla_hours=Decimal("1.50"),
                            status="ready",
                            business_justification="Temporary read-only review grant for outside legal counsel.",
                            access_duration_hours=72,
                            requested_by=user,
                            approved_by=user,
                            approved_at=now - timezone.timedelta(hours=10),
                            legal_hold_checked=True,
                            recipient_party=party,
                            recipient_name="External Legal Counsel",
                            recipient_email="counsel@example.com",
                            max_downloads=5,
                            allow_download=False,
                        )
                        ret3.full_clean()
                        ret3.mark_ready(now=now - timezone.timedelta(hours=8))
                        ret3.issue_grant(_secrets.token_urlsafe(12), duration_hours=72, max_downloads=5, allow_download=False)

                        ret4 = ArchiveRetrievalRequest(
                            tenant=tenant,
                            title="Revoked Vendor Request",
                            archival_package=pkg_quar,
                            document=d0,
                            request_type="search_preview",
                            retrieval_tier="bulk",
                            estimated_sla_hours=Decimal("48.00"),
                            status="revoked",
                            business_justification="Vendor audit closed early; grant revoked.",
                            access_duration_hours=24,
                            requested_by=user,
                            approved_by=user,
                            approved_at=now - timezone.timedelta(days=4),
                            revoked_by=user,
                            revoked_at=now - timezone.timedelta(days=3),
                            is_grant_active=False,
                        )
                        ret4.full_clean()
                        ret4.save()

                # ===== 13.15 Electronic Forms & Data Capture =====
                if not ElectronicForm.objects.filter(tenant=tenant).exists():
                    from apps.documents.services.electronic_forms import (
                        run_document_rule,
                        validate_submission_payload,
                    )

                    ef_owner = (
                        User.objects.filter(tenant=tenant, is_tenant_admin=True).order_by("pk").first()
                        or User.objects.filter(tenant=tenant).order_by("pk").first()
                    )
                    ef_dept = OrgUnit.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_party = Party.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_role = Role.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_folder = DocumentFolder.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_schema = MetadataSchema.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_ret = RetentionSchedule.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_bpm = DocumentProcessDefinition.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_whk = DocumentWebhookTrigger.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_kiosk = (
                        MobileDevice.objects.filter(tenant=tenant, managed_mode="shared").order_by("pk").first()
                        or MobileDevice.objects.filter(tenant=tenant).order_by("pk").first()
                    )
                    ef_tpl = DocumentTemplate.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_sec = TemplateSection.objects.filter(tenant=tenant, template=ef_tpl).order_by("order", "pk").first() if ef_tpl else None
                    ef_purpose = ConsentPurpose.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_ntmpl = NotificationTemplate.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_nrule = NotificationRule.objects.filter(tenant=tenant).order_by("pk").first()
                    ef_now = timezone.now()

                    vendor_schema = [
                        {"key": "vendor_name", "label": "Vendor Legal Name", "type": "short_text", "page": 1, "order": 10, "required": True},
                        {"key": "contact_email", "label": "Contact Email", "type": "email", "page": 1, "order": 20, "required": True},
                        {"key": "annual_value", "label": "Estimated Annual Value", "type": "decimal", "page": 1, "order": 30, "required": True, "validation": {"min": 0}},
                        {"key": "tax_exempt", "label": "Tax Exempt Entity?", "type": "checkbox", "page": 1, "order": 40, "required": False},
                        {"key": "exemption_note", "label": "Exemption Basis", "type": "long_text", "page": 1, "order": 50, "required": False},
                        {"key": "buffer_estimate", "label": "10% Contingency", "type": "calculated", "page": 1, "order": 60, "formula": "round(annual_value * 0.1, 2)"},
                    ]
                    vendor_logic = [
                        {
                            "id": "show_exempt",
                            "logic": "all_and",
                            "conditions": [{"field": "tax_exempt", "operator": "eq", "value": True}],
                            "action": "show",
                            "target_field": "exemption_note",
                        }
                    ]

                    f_vendor = ElectronicForm(
                        tenant=tenant,
                        title="Vendor Onboarding Intake",
                        slug="vendor-onboarding-intake",
                        description="Multi-step supplier intake with conditional tax-exemption disclosure and document assembly.",
                        category="vendor",
                        status="published",
                        version_number=2,
                        published_at=ef_now - timezone.timedelta(days=14),
                        schema_json=vendor_schema,
                        logic_rules_json=vendor_logic,
                        theme_config_json={"layout_mode": "multi_step_wizard", "submit_button_label": "Submit Vendor Packet"},
                        accent_color="#2563EB",
                        allow_web_intake=True,
                        allow_mobile_intake=True,
                        allow_kiosk_mode=False,
                        allow_anonymous_public=True,
                        allow_save_and_resume=True,
                        consent_required=False,
                        rate_limit_per_hour=60,
                        default_folder=ef_folder,
                        metadata_schema=ef_schema,
                        retention_schedule=ef_ret,
                        process_definition=ef_bpm,
                        consent_purpose=ef_purpose,
                        notification_rule=ef_nrule,
                        department=ef_dept,
                        owner=ef_owner,
                        default_document_type="contract",
                        default_classification="confidential",
                        view_count=48,
                        start_count=26,
                    )
                    f_vendor.full_clean()
                    f_vendor.save()

                    f_kiosk = ElectronicForm(
                        tenant=tenant,
                        title="Lobby Visitor Sign-In Kiosk",
                        slug="lobby-visitor-kiosk",
                        description="Shared-tablet kiosk check-in with auto-reset timer and offline-cache metadata flag.",
                        category="intake",
                        status="published",
                        version_number=1,
                        published_at=ef_now - timezone.timedelta(days=7),
                        schema_json=[
                            {"key": "visitor_name", "label": "Full Name", "type": "short_text", "page": 1, "order": 10, "required": True},
                            {"key": "host_name", "label": "Visiting Host", "type": "short_text", "page": 1, "order": 20, "required": True},
                            {"key": "badge_type", "label": "Badge Type", "type": "select", "page": 1, "order": 30, "required": True, "options": ["Visitor", "Contractor", "Auditor"]},
                        ],
                        theme_config_json={"layout_mode": "single_page", "submit_button_label": "Check In"},
                        accent_color="#0F766E",
                        allow_web_intake=True,
                        allow_mobile_intake=True,
                        allow_kiosk_mode=True,
                        allow_anonymous_public=False,
                        allow_offline_cache=True,
                        kiosk_auto_reset_seconds=12,
                        kiosk_idle_timeout_seconds=90,
                        default_kiosk_device=ef_kiosk,
                        department=ef_dept,
                        owner=ef_owner,
                        view_count=22,
                        start_count=14,
                    )
                    f_kiosk.full_clean()
                    f_kiosk.save()

                    f_protected = ElectronicForm(
                        tenant=tenant,
                        title="Compliance Attestation (Passcode Gated)",
                        slug="compliance-attestation",
                        description="Anonymous-enabled external attestation protected by hashed passcode gate.",
                        category="compliance",
                        status="published",
                        version_number=1,
                        published_at=ef_now - timezone.timedelta(days=10),
                        schema_json=[
                            {"key": "signer_email", "label": "Work Email", "type": "email", "page": 1, "order": 10, "required": True},
                            {"key": "attested", "label": "I confirm policy review", "type": "consent_check", "page": 1, "order": 20, "required": True},
                        ],
                        theme_config_json={"layout_mode": "single_page"},
                        accent_color="#7C3AED",
                        allow_anonymous_public=True,
                        consent_required=True,
                        consent_purpose=ef_purpose,
                        department=ef_dept,
                        owner=ef_owner,
                        view_count=15,
                        start_count=10,
                    )
                    import secrets
                    from django.conf import settings as _dj_settings

                    if _dj_settings.DEBUG:
                        f_protected.set_passcode("demo2027")
                    else:
                        f_protected.set_passcode(secrets.token_urlsafe(18))
                    f_protected.full_clean()
                    f_protected.save()

                    f_draft = ElectronicForm(
                        tenant=tenant,
                        title="Incident Report (Draft v1)",
                        slug="incident-report-draft",
                        description="Unpublished incident intake under design.",
                        category="incident",
                        status="draft",
                        schema_json=[
                            {"key": "summary", "label": "Incident Summary", "type": "long_text", "page": 1, "order": 10, "required": True},
                        ],
                        accent_color="#DC2626",
                        department=ef_dept,
                        owner=ef_owner,
                    )
                    f_draft.full_clean()
                    f_draft.save()

                    f_paused = ElectronicForm(
                        tenant=tenant,
                        title="Quarterly Employee Pulse Survey",
                        slug="quarterly-pulse-survey",
                        description="Paused between quarterly survey windows.",
                        category="survey",
                        status="paused",
                        schema_json=[
                            {"key": "score", "label": "Satisfaction (1-5)", "type": "rating", "page": 1, "order": 10, "required": True, "validation": {"min": 1, "max": 5}},
                        ],
                        department=ef_dept,
                        owner=ef_owner,
                    )
                    f_paused.full_clean()
                    f_paused.save()

                    f_archived = ElectronicForm(
                        tenant=tenant,
                        title="Legacy Equipment Request (2025)",
                        slug="legacy-equipment-2025",
                        description="Retired intake form kept for historical submissions.",
                        category="request",
                        status="archived",
                        department=ef_dept,
                        owner=ef_owner,
                    )
                    f_archived.full_clean()
                    f_archived.save()

                    # Workflow step blueprints (4 rows)
                    wf1 = FormWorkflowStep(
                        tenant=tenant,
                        form=f_vendor,
                        step_order=10,
                        name="Procurement Triage Review",
                        step_type="review",
                        assignment_mode="specific_user" if ef_owner else "form_submitter_manager",
                        assignee_user=ef_owner,
                        on_approve_action="next_step",
                        on_reject_action="return_to_submitter",
                        sla_hours=24,
                        notification_template=ef_ntmpl,
                        notification_rule=ef_nrule,
                    )
                    wf1.full_clean()
                    wf1.save()

                    wf2 = FormWorkflowStep(
                        tenant=tenant,
                        form=f_vendor,
                        step_order=20,
                        name="Finance Approval Gate",
                        step_type="approval",
                        assignment_mode="role_pool" if ef_role else "form_submitter_manager",
                        assignee_role=ef_role,
                        on_approve_action="next_step",
                        on_reject_action="reject_final",
                        sla_hours=48,
                        escalation_user=ef_owner,
                    )
                    wf2.full_clean()
                    wf2.save()

                    wf3 = FormWorkflowStep(
                        tenant=tenant,
                        form=f_vendor,
                        step_order=30,
                        name="Generate Vendor Dossier",
                        step_type="generate_document",
                        assignment_mode="org_unit" if ef_dept else "form_submitter_manager",
                        assignee_org_unit=ef_dept,
                        on_approve_action="next_step",
                        on_reject_action="return_to_step",
                        on_reject_target_step=10,
                    )
                    wf3.full_clean()
                    wf3.save()

                    wf4 = FormWorkflowStep(
                        tenant=tenant,
                        form=f_vendor,
                        step_order=40,
                        name="Compliance Notification (Config)",
                        step_type="notify_only",
                        assignment_mode="field_email_value",
                        assignee_field_key="contact_email",
                        on_approve_action="complete",
                        on_reject_action="reject_final",
                        notify_submitter_on_complete=True,
                        is_required=False,
                    )
                    wf4.full_clean()
                    wf4.save()

                    # Document generation rules (3 rows)
                    dr1 = FormDocumentRule(
                        tenant=tenant,
                        form=f_vendor,
                        name="Vendor Summary Draft",
                        priority=10,
                        trigger_event="manual",
                        output_mode="create_draft",
                        output_format="html",
                        template=ef_tpl,
                        target_folder=ef_folder,
                        title_pattern="Vendor Onboarding: {{vendor_name}} ({{submission_number}})",
                        field_mapping_json={"vendor_upper": {"field_key": "vendor_name", "transform": "uppercase"}},
                        conditional_sections_json=(
                            [{"section_id": ef_sec.pk, "logic": "all_and", "conditions": [{"field": "tax_exempt", "operator": "eq", "value": True}]}]
                            if ef_sec
                            else []
                        ),
                        target_document_type="contract",
                        target_classification="confidential",
                    )
                    dr1.full_clean()
                    dr1.save()

                    dr2 = FormDocumentRule(
                        tenant=tenant,
                        form=f_vendor,
                        name="Vendor Repository Record",
                        priority=20,
                        trigger_event="on_approval_complete",
                        output_mode="create_document",
                        output_format="markdown",
                        template=ef_tpl,
                        target_folder=ef_folder,
                        metadata_schema=ef_schema,
                        metadata_mapping_json={"vendor_name": "vendor_name", "contact_email": "contact_email"},
                        auto_declare_record=bool(ef_ret),
                        retention_schedule=ef_ret,
                        auto_start_process=bool(ef_bpm),
                        process_definition=ef_bpm,
                        webhook_trigger=ef_whk,
                        target_document_type="contract",
                        target_classification="confidential",
                    )
                    dr2.full_clean()
                    dr2.save()

                    dr3 = FormDocumentRule(
                        tenant=tenant,
                        form=f_kiosk,
                        name="Visitor Log JSON Snapshot",
                        priority=30,
                        trigger_event="manual",
                        output_mode="create_document",
                        output_format="json_snapshot",
                        title_pattern="Visitor Sign-In: {{visitor_name}} ({{submission_number}})",
                        target_document_type="general",
                        target_classification="internal",
                    )
                    dr3.full_clean()
                    dr3.save()

                    # 18 submissions across channels/statuses (guarantees page 2 + NULL!=0 + skipped branch)
                    sub_specs = [
                        (f_vendor, "web", "approved", 195, False, "Acme Supply Co", "ap@acmesupply.example", 25000, "off-001"),
                        (f_vendor, "web", "pending_approval", 240, True, "Northwind Logistics", "tax@northwind.example", 48000, "off-002"),
                        (f_vendor, "mobile", "pending_approval", None, False, "Bluebird Freight", "ops@bluebird.example", 12000, ""),
                        (f_vendor, "internal_staff", "completed", 310, False, "Meridian Parts", "sales@meridian.example", 61500, ""),
                        (f_vendor, "web", "submitted", 120, False, "Summit Packaging", "hi@summit.example", 9500, ""),
                        (f_vendor, "api_import", "changes_requested", None, True, "Harbor Materials", "compliance@harbor.example", 88000, "api-006"),
                        (f_vendor, "web", "rejected", 410, False, "Cascade Tools", "info@cascade.example", 4200, ""),
                        (f_vendor, "web", "draft", None, False, "Draft Applicant A", "drafta@example.com", 1500, ""),
                        (f_vendor, "mobile", "draft", None, False, "Draft Applicant B", "draftb@example.com", 2100, ""),
                        (f_kiosk, "kiosk", "submitted", 42, False, "Visitor One", "v1@example.com", 0, ""),
                        (f_kiosk, "kiosk", "completed", 55, False, "Visitor Two", "v2@example.com", 0, ""),
                        (f_kiosk, "offline_synced", "submitted", 68, False, "Visitor Offline", "v3@example.com", 0, "kiosk-off-12"),
                        (f_kiosk, "kiosk", "submitted", 39, False, "Visitor Four", "v4@example.com", 0, ""),
                        (f_protected, "web", "completed", 95, False, "Attestor Alpha", "a@example.com", 0, ""),
                        (f_protected, "web", "submitted", 110, False, "Attestor Beta", "b@example.com", 0, ""),
                        (f_vendor, "web", "approved", 160, False, "Solaris Components", "sales@solaris.example", 34000, ""),
                        (f_vendor, "mobile", "submitted", 205, False, "Vertex Plastics", "orders@vertex.example", 19800, ""),
                        (f_vendor, "web", "withdrawn", None, False, "Withdrawn Vendor", "wd@example.com", 5000, ""),
                    ]
                    first_completed_sub = None
                    for idx, (frm, chn, sts, secs, exempt, name, email, val, off_id) in enumerate(sub_specs, start=1):
                        if frm.pk == f_vendor.pk:
                            payload = {
                                "vendor_name": name,
                                "contact_email": email,
                                "annual_value": val,
                                "tax_exempt": exempt,
                            }
                            if exempt:
                                payload["exemption_note"] = "Registered 501(c)(3) / exempt certificate on file."
                        elif frm.pk == f_kiosk.pk:
                            payload = {"visitor_name": name, "host_name": "Operations Lead", "badge_type": "Visitor"}
                        else:
                            payload = {"signer_email": email, "attested": True}

                        vr = validate_submission_payload(frm.field_list, frm.logic_rules_json or [], payload)
                        comp = dict(vr["computed_values"])
                        if vr["skipped_fields"]:
                            comp["skipped_fields"] = vr["skipped_fields"]

                        sub_ts = ef_now - timezone.timedelta(days=max(0, 18 - idx), hours=idx)
                        start_ts = sub_ts - timezone.timedelta(seconds=secs) if secs is not None else None
                        sub = ElectronicFormSubmission(
                            tenant=tenant,
                            form=frm,
                            submission_channel=chn,
                            form_version_snapshot=frm.version_number,
                            schema_snapshot_json=frm.field_list,
                            status=sts,
                            response_data_json=payload,
                            computed_values_json=comp,
                            validation_status=vr["validation_status"],
                            validation_errors_json=vr["errors"],
                            current_step_order=10 if sts in ("pending_approval", "changes_requested") else 0,
                            step_history_json=(
                                [{"step_order": 10, "step_name": wf1.name, "action": "entered", "entered_at": (ef_now - timezone.timedelta(hours=72)).isoformat()}]
                                if sts in ("pending_approval", "changes_requested")
                                else []
                            ),
                            started_at=start_ts,
                            submitted_at=None if sts == "draft" else sub_ts,
                            completed_at=sub_ts if sts in ("approved", "completed", "rejected", "withdrawn") else None,
                            completion_seconds=secs,
                            total_visible_fields=vr["total_visible_fields"],
                            answered_fields_count=vr["answered_fields_count"],
                            field_completion_pct=vr["field_completion_pct"],
                            last_field_interacted="annual_value" if sts == "draft" else "",
                            offline_client_id=off_id,
                            submitter_user=ef_owner if chn == "internal_staff" else None,
                            submitter_party=ef_party if idx in (1, 14) else None,
                            submitter_name=name,
                            submitter_email=email,
                            consent_captured=(frm.pk == f_protected.pk or idx == 1),
                            consent_timestamp=sub_ts if (frm.pk == f_protected.pk or idx == 1) else None,
                            kiosk_device=ef_kiosk if chn == "kiosk" else None,
                        )
                        if sts != "draft":
                            sub.submission_hash = sub.compute_submission_hash()
                        if sts == "draft" and frm.allow_save_and_resume:
                            sub.issue_resume_token()
                        sub.full_clean()
                        sub.save()

                        if idx == 14 and ef_purpose and ef_party:
                            crec = ConsentRecord.objects.create(
                                tenant=tenant,
                                party=ef_party,
                                purpose=ef_purpose,
                                action="granted",
                                source="web_form",
                                evidence=f"{frm.number}/{sub.number}",
                                recorded_by=ef_owner,
                                occurred_at=sub_ts,
                            )
                            sub.consent_record = crec
                            sub.save(update_fields=["consent_record", "updated_at"])

                        if idx == 1:
                            first_completed_sub = sub

                    from django.db.models import Count as _EfCount

                    sub_counts = {
                        row["form_id"]: row["c"]
                        for row in ElectronicFormSubmission.objects.filter(
                            tenant=tenant,
                            form__in=(f_vendor, f_kiosk, f_protected),
                        )
                        .exclude(status="draft")
                        .values("form_id")
                        .annotate(c=_EfCount("id"))
                    }
                    for frm in (f_vendor, f_kiosk, f_protected):
                        frm.submission_count = sub_counts.get(frm.pk, 0)
                        frm.save(update_fields=["submission_count", "updated_at"])

                    if first_completed_sub is not None:
                        run_document_rule(dr1, first_completed_sub, actor=ef_owner, request=None)
                        run_document_rule(dr2, first_completed_sub, actor=ef_owner, request=None)

                # ===== 13.16 Contract Lifecycle Management (CLM) =====
                from datetime import timedelta as _clm_td
                from decimal import Decimal as _clm_Dec
                from apps.accounting.models import Currency as _ClmCurrency, PaymentTerm as _ClmPaymentTerm
                from apps.documents.services.contract_lifecycle import recompute_contract_risk

                clm_owner = User.objects.filter(tenant=tenant, is_active=True).order_by("pk").first()
                clm_party = Party.objects.filter(tenant=tenant).order_by("pk").first()
                if clm_owner is not None and clm_party is not None:
                    clm_org = OrgUnit.objects.filter(tenant=tenant).order_by("pk").first()
                    clm_role = Role.objects.filter(tenant=tenant).order_by("pk").first()
                    clm_tpl_sec = TemplateSection.objects.filter(tenant=tenant).order_by("pk").first()
                    clm_tpl = DocumentTemplate.objects.filter(tenant=tenant).order_by("pk").first()
                    clm_draft = DocumentDraft.objects.filter(tenant=tenant).order_by("pk").first()
                    clm_doc = Document.objects.filter(tenant=tenant).order_by("pk").first()
                    clm_ver_qs = DocumentVersion.objects.filter(tenant=tenant, document=clm_doc).order_by("pk") if clm_doc else DocumentVersion.objects.none()
                    clm_vers = list(clm_ver_qs[:2])
                    clm_ver_1 = clm_vers[0] if clm_vers else None
                    clm_ver_2 = clm_vers[1] if len(clm_vers) > 1 else None
                    clm_wf = DocumentApprovalWorkflow.objects.filter(tenant=tenant, document=clm_doc).order_by("pk").first() if clm_doc else None
                    clm_rev = DocumentReviewComment.objects.filter(tenant=tenant, document=clm_doc).order_by("pk").first() if clm_doc else None
                    clm_share = DocumentShare.objects.filter(tenant=tenant, document=clm_doc).order_by("pk").first() if clm_doc else None
                    clm_task = DocumentTask.objects.filter(tenant=tenant).order_by("pk").first()
                    clm_intake = ElectronicFormSubmission.objects.filter(tenant=tenant).order_by("pk").first()
                    clm_usd = _ClmCurrency.objects.filter(code="USD").first() or _ClmCurrency.objects.filter(is_active=True).order_by("code").first()
                    clm_eur = _ClmCurrency.objects.filter(code="EUR").first() or clm_usd
                    clm_pterm = _ClmPaymentTerm.objects.filter(tenant=tenant).order_by("pk").first()
                    clm_today = timezone.localdate()
                    clm_now = timezone.now()

                    clm_esign_conn, _ = DocumentExternalConnector.objects.get_or_create(
                        tenant=tenant,
                        name="DocuSign eSignature (Sandbox)",
                        defaults={
                            "connector_family": "esignature",
                            "provider": "docusign",
                            "auth_mode": "oauth2",
                            "sync_direction": "bidirectional",
                            "status": "connected",
                            "base_url": "https://demo.docusign.example/restapi",
                            "is_sandbox": True,
                            "owner": clm_owner,
                        },
                    )

                    clause_specs = [
                        {
                            "code": "IND-MASTER",
                            "title": "Master Mutual Indemnification",
                            "category": "indemnification",
                            "jurisdiction": "US-DE",
                            "governing_law": "Delaware",
                            "applicable_contract_types": ["msa", "sow", "service_agreement"],
                            "preferred_text": "Each party shall indemnify the other against third-party IP infringement and gross negligence claims.",
                            "fallback_tier_1_text": "Mutual indemnity limited to direct damages capped at 2x annual fees.",
                            "fallback_tier_2_text": "Indemnity covers third-party IP claims only, subject to prompt notice.",
                            "walk_away_position": "Reject unlimited liability or uncapped consequential damages.",
                            "guidance_notes": "Escalate any unilateral indemnity request to General Counsel.",
                            "risk_level": "high",
                            "deviation_triggers": {
                                "forbidden_terms": ["unlimited liability", "waive all remedies"],
                                "required_jurisdictions": ["US-DE", "US-NY", "UK", "EU"],
                                "numeric_thresholds": [{"metric": "liability_cap_multiple", "operator": "gt", "value": 3, "label": "Cap > 3x fees"}],
                                "requires_escalation_on_deviation": True,
                            },
                            "version": "2.1",
                            "status": "approved",
                            "is_pre_approved": True,
                            "is_mandatory": True,
                            "is_locked": True,
                            "effective_from": clm_today - _clm_td(days=180),
                            "approved_by": clm_owner,
                            "template_section": clm_tpl_sec,
                            "escalation_role": clm_role,
                        },
                        {
                            "code": "IND-EU",
                            "title": "EU Localized Indemnification Variant",
                            "category": "indemnification",
                            "jurisdiction": "EU",
                            "governing_law": "Ireland",
                            "applicable_contract_types": ["msa", "dpa"],
                            "preferred_text": "Indemnification obligations operate subject to mandatory statutory rights under EU member state law.",
                            "fallback_tier_1_text": "Statutory carve-outs preserved for willful misconduct and bodily injury.",
                            "risk_level": "high",
                            "status": "approved",
                            "is_pre_approved": True,
                            "parent_code": "IND-MASTER",
                            "approved_by": clm_owner,
                        },
                        {
                            "code": "LOL-STD",
                            "title": "Standard Limitation of Liability",
                            "category": "limitation_of_liability",
                            "jurisdiction": "US-DE",
                            "governing_law": "Delaware",
                            "applicable_contract_types": ["msa", "saas_subscription", "sow"],
                            "preferred_text": "Aggregate liability of {{counterparty_name}} shall not exceed 12 months of fees paid.",
                            "fallback_tier_1_text": "Aggregate liability capped at 24 months of fees paid or payable.",
                            "fallback_tier_2_text": "Aggregate liability capped at USD 1,000,000 or 2x annual fees, whichever is greater.",
                            "risk_level": "medium",
                            "status": "approved",
                            "is_pre_approved": True,
                            "is_mandatory": True,
                            "approved_by": clm_owner,
                        },
                        {
                            "code": "CONF-MUT",
                            "title": "Mutual Confidentiality",
                            "category": "confidentiality",
                            "jurisdiction": "US-DE",
                            "preferred_text": "Confidential information shall be protected for five (5) years following termination.",
                            "fallback_tier_1_text": "Protection period reduced to three (3) years excluding trade secrets.",
                            "risk_level": "low",
                            "status": "approved",
                            "is_pre_approved": True,
                            "approved_by": clm_owner,
                        },
                        {
                            "code": "PAY-NET30",
                            "title": "Payment Terms Net 30",
                            "category": "payment_terms",
                            "preferred_text": "Undisputed invoices are payable within thirty (30) days of receipt.",
                            "fallback_tier_1_text": "Undisputed invoices are payable within forty-five (45) days of receipt.",
                            "risk_level": "low",
                            "status": "approved",
                            "is_pre_approved": True,
                            "approved_by": clm_owner,
                        },
                        {
                            "code": "TERM-CONV",
                            "title": "Termination for Convenience (60d)",
                            "category": "termination",
                            "preferred_text": "Either party may terminate for convenience on 60 days written notice.",
                            "risk_level": "medium",
                            "status": "pending_approval",
                        },
                        {
                            "code": "DATA-GDPR",
                            "title": "GDPR Data Processing Addendum Clause",
                            "category": "data_privacy",
                            "jurisdiction": "EU",
                            "preferred_text": "Processor shall implement appropriate technical measures under GDPR Article 32.",
                            "risk_level": "high",
                            "status": "approved",
                            "is_mandatory": True,
                            "approved_by": clm_owner,
                        },
                        {
                            "code": "SLA-UPTIME",
                            "title": "99.9% Monthly Uptime SLA",
                            "category": "sla_warranty",
                            "preferred_text": "Platform availability target is 99.9% measured monthly excluding scheduled maintenance.",
                            "risk_level": "medium",
                            "status": "draft",
                        },
                        {
                            "code": "FM-LEGACY",
                            "title": "Legacy Force Majeure Boilerplate",
                            "category": "force_majeure",
                            "preferred_text": "Performance excused for unforeseeable natural disasters beyond reasonable control.",
                            "risk_level": "low",
                            "status": "deprecated",
                            "superseded_at": clm_now - _clm_td(days=30),
                        },
                    ]
                    clauses_by_code = {}
                    for spec in clause_specs:
                        parent_code = spec.pop("parent_code", None)
                        defaults = dict(spec)
                        defaults["owner"] = clm_owner
                        if parent_code and parent_code in clauses_by_code:
                            defaults["parent_clause"] = clauses_by_code[parent_code]
                        c_obj, _ = ClmClause.objects.get_or_create(
                            tenant=tenant,
                            code=spec["code"],
                            defaults=defaults,
                        )
                        clauses_by_code[spec["code"]] = c_obj

                    contract_specs = [
                        {
                            "key": "msa",
                            "title": "MSA — Enterprise Cloud Platform",
                            "contract_type": "msa",
                            "direction": "buy_side",
                            "lifecycle_stage": "active",
                            "execution_method": "docusign",
                            "esign_connector": clm_esign_conn,
                            "external_envelope_id": f"ds-env-{tenant.slug}-001",
                            "external_envelope_status": "completed",
                            "external_signing_url": "https://demo.docusign.example/sign/env-001",
                            "governing_law": "Delaware",
                            "jurisdiction": "US-DE",
                            "total_contract_value": _clm_Dec("480000.00"),
                            "annual_contract_value": _clm_Dec("240000.00"),
                            "effective_date": clm_today - _clm_td(days=350),
                            "expiration_date": clm_today + _clm_td(days=15),
                            "term_type": "auto_renewing",
                            "auto_renew": True,
                            "renewal_term_months": 12,
                            "renewal_notice_days": 30,
                            "source_module": "scm",
                            "source_ref_number": "SC-00010",
                            "currency": clm_usd,
                            "payment_term": clm_pterm,
                            "document": clm_doc,
                            "active_version": clm_ver_1,
                            "template": clm_tpl,
                            "draft": clm_draft,
                            "approval_workflow": clm_wf,
                            "submitted_for_review_at": clm_now - _clm_td(days=370),
                            "negotiation_started_at": clm_now - _clm_td(days=366),
                            "approved_at": clm_now - _clm_td(days=360),
                            "sent_for_signature_at": clm_now - _clm_td(days=358),
                            "executed_at": clm_now - _clm_td(days=352),
                            "selected_clauses_json": [
                                {
                                    "clause_id": clauses_by_code["IND-MASTER"].pk,
                                    "number": clauses_by_code["IND-MASTER"].number,
                                    "code": "IND-MASTER",
                                    "title": clauses_by_code["IND-MASTER"].title,
                                    "version": "2.1",
                                    "tier": "preferred",
                                    "text_excerpt": clauses_by_code["IND-MASTER"].preferred_text[:120],
                                }
                            ],
                        },
                        {
                            "key": "sow",
                            "parent_key": "msa",
                            "title": "SOW-01 — Implementation Phase",
                            "contract_type": "sow",
                            "direction": "buy_side",
                            "lifecycle_stage": "active",
                            "execution_method": "docusign",
                            "esign_connector": clm_esign_conn,
                            "external_envelope_id": f"ds-env-{tenant.slug}-002",
                            "external_envelope_status": "completed",
                            "total_contract_value": _clm_Dec("120000.00"),
                            "annual_contract_value": _clm_Dec("120000.00"),
                            "effective_date": clm_today - _clm_td(days=120),
                            "expiration_date": clm_today + _clm_td(days=55),
                            "term_type": "fixed",
                            "currency": clm_usd,
                            "executed_at": clm_now - _clm_td(days=122),
                        },
                        {
                            "key": "amd",
                            "parent_key": "sow",
                            "title": "Amendment 01 — Liability Cap Update",
                            "contract_type": "amendment",
                            "direction": "buy_side",
                            "lifecycle_stage": "negotiation",
                            "execution_method": "adobe_sign",
                            "external_envelope_status": "draft",
                            "total_contract_value": _clm_Dec("15000.00"),
                            "annual_contract_value": _clm_Dec("15000.00"),
                            "effective_date": clm_today,
                            "expiration_date": clm_today + _clm_td(days=80),
                            "term_type": "fixed",
                            "currency": clm_usd,
                            "negotiation_started_at": clm_now - _clm_td(days=5),
                        },
                        {
                            "key": "evergreen",
                            "title": "Mutual NDA — Strategic Partner",
                            "contract_type": "nda",
                            "direction": "mutual",
                            "lifecycle_stage": "active",
                            "execution_method": "native_dms",
                            "term_type": "evergreen",
                            "effective_date": clm_today - _clm_td(days=200),
                            "expiration_date": None,
                            "currency": clm_usd,
                            "executed_at": clm_now - _clm_td(days=201),
                        },
                        {
                            "key": "intake",
                            "title": "SaaS Subscription — Analytics Suite",
                            "contract_type": "saas_subscription",
                            "direction": "buy_side",
                            "lifecycle_stage": "internal_review",
                            "execution_method": "docusign",
                            "esign_connector": clm_esign_conn,
                            "external_envelope_status": "not_sent",
                            "total_contract_value": _clm_Dec("96000.00"),
                            "annual_contract_value": _clm_Dec("48000.00"),
                            "effective_date": clm_today + _clm_td(days=10),
                            "expiration_date": clm_today + _clm_td(days=375),
                            "term_type": "auto_renewing",
                            "auto_renew": True,
                            "intake_submission": clm_intake,
                            "currency": clm_usd,
                            "submitted_for_review_at": clm_now - _clm_td(days=3),
                        },
                        {
                            "key": "null_draft",
                            "title": "Unpriced Draft MOU (NULL Metrics)",
                            "contract_type": "partnership",
                            "direction": "mutual",
                            "lifecycle_stage": "draft",
                            "execution_method": "native_dms",
                            "total_contract_value": None,
                            "annual_contract_value": None,
                            "effective_date": None,
                            "expiration_date": None,
                            "term_type": "fixed",
                        },
                        {
                            "key": "pending_approval",
                            "title": "Regional Logistics Service Agreement",
                            "contract_type": "service_agreement",
                            "direction": "buy_side",
                            "lifecycle_stage": "pending_approval",
                            "execution_method": "docusign",
                            "total_contract_value": _clm_Dec("210000.00"),
                            "annual_contract_value": _clm_Dec("70000.00"),
                            "effective_date": clm_today + _clm_td(days=14),
                            "expiration_date": clm_today + _clm_td(days=1095),
                            "term_type": "fixed",
                            "currency": clm_eur,
                            "submitted_for_review_at": clm_now - _clm_td(days=10),
                        },
                        {
                            "key": "pending_sign",
                            "title": "Enterprise Sales Order Form Q1",
                            "contract_type": "saas_subscription",
                            "direction": "sell_side",
                            "lifecycle_stage": "pending_signature",
                            "execution_method": "docusign",
                            "esign_connector": clm_esign_conn,
                            "external_envelope_id": f"ds-env-{tenant.slug}-008",
                            "external_envelope_status": "sent",
                            "external_signing_url": "https://demo.docusign.example/sign/env-008",
                            "total_contract_value": _clm_Dec("180000.00"),
                            "annual_contract_value": _clm_Dec("60000.00"),
                            "effective_date": clm_today + _clm_td(days=5),
                            "expiration_date": clm_today + _clm_td(days=370),
                            "term_type": "fixed",
                            "currency": clm_usd,
                            "submitted_for_review_at": clm_now - _clm_td(days=14),
                            "approved_at": clm_now - _clm_td(days=4),
                            "sent_for_signature_at": clm_now - _clm_td(days=2),
                        },
                        {
                            "key": "executed",
                            "title": "Data Processing Agreement — EMEA",
                            "contract_type": "dpa",
                            "direction": "sell_side",
                            "lifecycle_stage": "executed",
                            "execution_method": "adobe_sign",
                            "external_envelope_id": f"as-env-{tenant.slug}-009",
                            "external_envelope_status": "completed",
                            "jurisdiction": "EU",
                            "governing_law": "Ireland",
                            "total_contract_value": _clm_Dec("75000.00"),
                            "annual_contract_value": _clm_Dec("75000.00"),
                            "effective_date": clm_today - _clm_td(days=20),
                            "expiration_date": clm_today + _clm_td(days=345),
                            "term_type": "fixed",
                            "currency": clm_eur,
                            "sent_for_signature_at": clm_now - _clm_td(days=24),
                            "executed_at": clm_now - _clm_td(days=21),
                        },
                        {
                            "key": "expiring_soon",
                            "title": "Warehouse Equipment Lease",
                            "contract_type": "lease",
                            "direction": "buy_side",
                            "lifecycle_stage": "expiring_soon",
                            "execution_method": "wet_ink",
                            "total_contract_value": _clm_Dec("144000.00"),
                            "annual_contract_value": _clm_Dec("48000.00"),
                            "effective_date": clm_today - _clm_td(days=1070),
                            "expiration_date": clm_today + _clm_td(days=25),
                            "term_type": "fixed",
                            "renewal_notice_days": 30,
                            "currency": clm_usd,
                            "executed_at": clm_now - _clm_td(days=1075),
                        },
                        {
                            "key": "renewed",
                            "title": "Global SLA Support Agreement",
                            "contract_type": "sla",
                            "direction": "sell_side",
                            "lifecycle_stage": "renewed",
                            "execution_method": "docusign",
                            "external_envelope_status": "completed",
                            "total_contract_value": _clm_Dec("90000.00"),
                            "annual_contract_value": _clm_Dec("90000.00"),
                            "effective_date": clm_today - _clm_td(days=10),
                            "expiration_date": clm_today + _clm_td(days=355),
                            "term_type": "auto_renewing",
                            "auto_renew": True,
                            "currency": clm_usd,
                        },
                        {
                            "key": "terminated",
                            "title": "Legacy Courier Supply Agreement",
                            "contract_type": "procurement_supply",
                            "direction": "buy_side",
                            "lifecycle_stage": "terminated",
                            "execution_method": "wet_ink",
                            "termination_reason": "Consolidated into master carrier agreement.",
                            "terminated_at": clm_now - _clm_td(days=60),
                            "total_contract_value": _clm_Dec("50000.00"),
                            "currency": clm_usd,
                        },
                        {
                            "key": "expired",
                            "title": "FY2025 Audit Advisory Engagement",
                            "contract_type": "service_agreement",
                            "direction": "buy_side",
                            "lifecycle_stage": "expired",
                            "execution_method": "wet_ink",
                            "effective_date": clm_today - _clm_td(days=400),
                            "expiration_date": clm_today - _clm_td(days=35),
                            "currency": clm_usd,
                        },
                        {
                            "key": "archived",
                            "title": "Historical Office Fit-Out Contract",
                            "contract_type": "other",
                            "direction": "internal",
                            "lifecycle_stage": "archived",
                            "execution_method": "wet_ink",
                            "effective_date": clm_today - _clm_td(days=900),
                            "expiration_date": clm_today - _clm_td(days=540),
                            "currency": clm_usd,
                        },
                        {
                            "key": "sell_sla",
                            "title": "Enterprise Renewal Order — APAC",
                            "contract_type": "renewal",
                            "direction": "sell_side",
                            "lifecycle_stage": "active",
                            "execution_method": "adobe_sign",
                            "external_envelope_id": f"as-env-{tenant.slug}-015",
                            "external_envelope_status": "declined",
                            "total_contract_value": _clm_Dec("135000.00"),
                            "annual_contract_value": _clm_Dec("135000.00"),
                            "effective_date": clm_today - _clm_td(days=300),
                            "expiration_date": clm_today + _clm_td(days=45),
                            "term_type": "fixed",
                            "renewal_notice_days": 30,
                            "currency": clm_usd,
                        },
                        {
                            "key": "emp_ref",
                            "title": "Executive Agreement DMS Copy",
                            "contract_type": "employment",
                            "direction": "internal",
                            "lifecycle_stage": "active",
                            "execution_method": "native_dms",
                            "external_envelope_status": "voided",
                            "effective_date": clm_today - _clm_td(days=90),
                            "expiration_date": clm_today + _clm_td(days=85),
                            "source_module": "hrm",
                            "source_ref_number": "CTR-00001",
                            "currency": clm_usd,
                        },
                    ]
                    contracts_by_key = {}
                    for spec in contract_specs:
                        key = spec.pop("key")
                        parent_key = spec.pop("parent_key", None)
                        defaults = dict(spec)
                        defaults["counterparty"] = clm_party
                        defaults["owner"] = clm_owner
                        defaults["legal_counsel"] = clm_owner
                        defaults["org_unit"] = clm_org
                        if parent_key and parent_key in contracts_by_key:
                            defaults["parent_contract"] = contracts_by_key[parent_key]
                        ct_obj, _ = ClmContract.objects.get_or_create(
                            tenant=tenant,
                            title=spec["title"],
                            defaults=defaults,
                        )
                        contracts_by_key[key] = ct_obj

                    round_specs = [
                        {
                            "contract_key": "amd",
                            "round_number": 1,
                            "clause_code": "IND-MASTER",
                            "party_turn": "internal",
                            "title": "Counterparty requests uncapped indemnity",
                            "counterparty_contact_name": "Elena Vance",
                            "counterparty_contact_email": "evance@counterparty.example",
                            "playbook_position_used": "walk_away_breach",
                            "deviation_risk": "critical",
                            "baseline_text": "Mutual indemnity capped at 2x annual fees.",
                            "proposed_text": "Supplier provides unlimited liability for all claims.",
                            "change_rationale": "Counterparty legal pushed back on IP cap.",
                            "status": "open",
                            "opened_at": clm_now - _clm_td(hours=18),
                            "responded_at": None,
                        },
                        {
                            "contract_key": "amd",
                            "round_number": 2,
                            "clause_code": "LOL-STD",
                            "party_turn": "internal",
                            "title": "Propose Tier 1 24-month liability cap",
                            "playbook_position_used": "fallback_tier_1",
                            "deviation_risk": "medium",
                            "baseline_text": "Aggregate liability capped at 12 months of fees paid.",
                            "proposed_text": "Aggregate liability capped at 24 months of fees paid or payable.",
                            "status": "internal_review",
                            "opened_at": clm_now - _clm_td(hours=36),
                            "responded_at": clm_now - _clm_td(hours=24),
                        },
                        {
                            "contract_key": "msa",
                            "round_number": 1,
                            "clause_code": "IND-MASTER",
                            "party_turn": "counterparty",
                            "title": "Initial MSA redline sent externally",
                            "playbook_position_used": "standard",
                            "deviation_risk": "low",
                            "baseline_text": "Each party indemnifies for third-party IP claims.",
                            "proposed_text": "Each party indemnifies for third-party IP claims with 30-day notice.",
                            "status": "sent_to_counterparty",
                            "opened_at": clm_now - _clm_td(days=10),
                            "responded_at": clm_now - _clm_td(days=9),
                            "share": clm_share,
                            "approval_workflow": clm_wf,
                            "review_comment": clm_rev,
                            "base_version": clm_ver_1,
                            "revised_version": clm_ver_2,
                        },
                        {
                            "contract_key": "msa",
                            "round_number": 2,
                            "clause_code": "PAY-NET30",
                            "party_turn": "internal",
                            "title": "Vendor asks for Net 15 payment",
                            "playbook_position_used": "custom_deviation",
                            "deviation_risk": "high",
                            "baseline_text": "Payable within 30 days.",
                            "proposed_text": "Payable within 15 days.",
                            "status": "counterparty_response",
                            "opened_at": clm_now - _clm_td(hours=48),
                            "responded_at": clm_now - _clm_td(hours=12),
                        },
                        {
                            "contract_key": "msa",
                            "round_number": 3,
                            "clause_code": "CONF-MUT",
                            "party_turn": "internal",
                            "title": "Accept 5-year mutual confidentiality",
                            "playbook_position_used": "standard",
                            "deviation_risk": "low",
                            "status": "accepted",
                            "opened_at": clm_now - _clm_td(hours=72),
                            "responded_at": clm_now - _clm_td(hours=66),
                            "decided_by": clm_owner,
                        },
                        {
                            "contract_key": "sow",
                            "round_number": 1,
                            "clause_code": "LOL-STD",
                            "party_turn": "internal",
                            "title": "Reject waiver of consequential damages cap",
                            "playbook_position_used": "fallback_tier_2",
                            "deviation_risk": "high",
                            "status": "rejected",
                            "opened_at": clm_now - _clm_td(hours=50),
                            "responded_at": clm_now - _clm_td(hours=30),
                            "decided_by": clm_owner,
                        },
                        {
                            "contract_key": "pending_approval",
                            "round_number": 1,
                            "clause_code": "TERM-CONV",
                            "party_turn": "internal",
                            "title": "Superseded early draft redline",
                            "playbook_position_used": "standard",
                            "deviation_risk": "low",
                            "status": "superseded",
                            "opened_at": clm_now - _clm_td(hours=96),
                            "responded_at": clm_now - _clm_td(hours=70),
                        },
                    ]
                    for spec in round_specs:
                        c_obj = contracts_by_key[spec.pop("contract_key")]
                        cl_code = spec.pop("clause_code", None)
                        rnd_no = spec.pop("round_number")
                        defaults = dict(spec)
                        defaults["clause"] = clauses_by_code.get(cl_code) if cl_code else None
                        defaults["counterparty_party"] = clm_party
                        defaults["submitted_by"] = clm_owner
                        ClmNegotiationRound.objects.get_or_create(
                            tenant=tenant,
                            contract=c_obj,
                            round_number=rnd_no,
                            defaults=defaults,
                        )

                    obligation_specs = [
                        {
                            "contract_key": "msa",
                            "clause_code": "SLA-UPTIME",
                            "title": "Quarterly SLA Uptime Report",
                            "obligation_type": "sla_target",
                            "responsible_party": "counterparty",
                            "frequency": "quarterly",
                            "due_date": clm_today - _clm_td(days=10),
                            "notice_lead_days": 15,
                            "sla_metric_target": "99.9% monthly uptime",
                            "sla_actual_value": "99.72%",
                            "risk_level": "high",
                            "status": "in_progress",
                            "task": clm_task,
                        },
                        {
                            "contract_key": "msa",
                            "title": "Annual Auto-Renewal Opt-Out Deadline",
                            "obligation_type": "auto_renewal_opt_out",
                            "responsible_party": "internal",
                            "frequency": "annual",
                            "due_date": clm_today + _clm_td(days=12),
                            "notice_lead_days": 20,
                            "risk_level": "high",
                            "status": "pending",
                        },
                        {
                            "contract_key": "sow",
                            "title": "Phase 1 Milestone Delivery Sign-Off",
                            "obligation_type": "deliverable",
                            "responsible_party": "counterparty",
                            "frequency": "one_time",
                            "due_date": clm_today + _clm_td(days=10),
                            "notice_lead_days": 7,
                            "risk_level": "medium",
                            "status": "pending",
                            "evidence_document": clm_doc,
                        },
                        {
                            "contract_key": "sow",
                            "title": "Implementation Payment Milestone #2",
                            "obligation_type": "payment_milestone",
                            "responsible_party": "internal",
                            "frequency": "one_time",
                            "due_date": clm_today + _clm_td(days=20),
                            "notice_lead_days": 10,
                            "financial_exposure": _clm_Dec("40000.00"),
                            "currency": clm_usd,
                            "risk_level": "medium",
                            "status": "at_risk",
                        },
                        {
                            "contract_key": "msa",
                            "title": "Cyber Insurance Certificate Renewal",
                            "obligation_type": "insurance_cert",
                            "responsible_party": "counterparty",
                            "frequency": "annual",
                            "due_date": clm_today - _clm_td(days=25),
                            "notice_lead_days": 30,
                            "risk_level": "low",
                            "status": "completed",
                            "completed_at": clm_now - _clm_td(days=26),
                            "completed_by": clm_owner,
                        },
                        {
                            "contract_key": "expiring_soon",
                            "title": "Late Return Penalty Exposure",
                            "obligation_type": "penalty_liquidated_damages",
                            "responsible_party": "internal",
                            "frequency": "one_time",
                            "due_date": clm_today - _clm_td(days=5),
                            "notice_lead_days": 15,
                            "financial_exposure": _clm_Dec("25000.00"),
                            "currency": clm_usd,
                            "risk_level": "critical",
                            "status": "breached",
                        },
                        {
                            "contract_key": "executed",
                            "clause_code": "DATA-GDPR",
                            "title": "Sub-Processor Notification Audit",
                            "obligation_type": "regulatory_compliance",
                            "responsible_party": "mutual",
                            "frequency": "semi_annual",
                            "due_date": clm_today + _clm_td(days=45),
                            "notice_lead_days": 15,
                            "financial_exposure": _clm_Dec("12000.00"),
                            "currency": clm_eur,
                            "risk_level": "medium",
                            "status": "waived",
                        },
                        {
                            "contract_key": "msa",
                            "title": "Renewal Notice Review Reminder",
                            "obligation_type": "renewal_notice",
                            "responsible_party": "internal",
                            "frequency": "annual",
                            "due_date": clm_today + _clm_td(days=15),
                            "notice_lead_days": 30,
                            "risk_level": "medium",
                            "status": "pending",
                        },
                        {
                            "contract_key": "evergreen",
                            "clause_code": "CONF-MUT",
                            "title": "Return Confidential Data on Termination",
                            "obligation_type": "confidentiality_return",
                            "responsible_party": "mutual",
                            "frequency": "event_triggered",
                            "due_date": None,
                            "financial_exposure": None,
                            "risk_level": "low",
                            "status": "pending",
                        },
                    ]
                    for spec in obligation_specs:
                        c_obj = contracts_by_key[spec.pop("contract_key")]
                        cl_code = spec.pop("clause_code", None)
                        defaults = dict(spec)
                        defaults["clause"] = clauses_by_code.get(cl_code) if cl_code else None
                        defaults["owner"] = clm_owner
                        defaults["owner_role"] = clm_role
                        defaults["org_unit"] = clm_org
                        ClmObligation.objects.get_or_create(
                            tenant=tenant,
                            contract=c_obj,
                            title=spec["title"],
                            defaults=defaults,
                        )

                    for c_obj in contracts_by_key.values():
                        recompute_contract_risk(c_obj, save=True)

                self.stdout.write(self.style.SUCCESS(f"Successfully processed Document Management seeding for '{tenant.slug}'."))

        self.stdout.write(
            self.style.SUCCESS(
                "Document Management System seeding complete.\n"
                "Tenant credentials notice: Log in as a tenant user/admin (e.g. admin_acme / password) to access records. "
                "The superuser 'admin' has tenant=None by design and sees empty tenant-scoped lists."
            )
        )
