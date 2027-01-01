"""Shared fixtures for apps.documents test suite (Module 13: Document Management System)."""
import pytest

from apps.documents.models.DocumentAuthoring.DocumentDrafts import DocumentDraft
from apps.documents.models.DocumentAuthoring.DocumentTemplates import DocumentTemplate
from apps.documents.models.DocumentAuthoring.DraftCollaborations import DraftCollaboration
from apps.documents.models.DocumentAuthoring.TemplateSections import TemplateSection
from apps.documents.models.VersionControl.DocumentBranches import DocumentBranch
from apps.documents.models.VersionControl.DocumentLocks import DocumentLock
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
from apps.documents.models.ApprovalWorkflow.DocumentApprovalWorkflows import DocumentApprovalWorkflow
from apps.documents.models.ApprovalWorkflow.DocumentApprovalRequests import DocumentApprovalRequest
from apps.documents.models.ApprovalWorkflow.DocumentSignatures import DocumentSignature
from apps.documents.models.ApprovalWorkflow.DocumentReviewComments import DocumentReviewComment
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.models.StorageRepository.DocumentRelationships import DocumentRelationship
from apps.documents.models.StorageRepository.DocumentBatchImports import DocumentBatchImport
from apps.documents.models.MetadataIndexing.MetadataSchemas import MetadataSchema
from apps.documents.models.MetadataIndexing.DocumentMetadataValues import DocumentMetadataValue
from apps.documents.models.MetadataIndexing.TaxonomyTerms import TaxonomyTerm
from apps.documents.models.MetadataIndexing.DocumentOcrJobs import DocumentOcrJob
from apps.documents.models.SearchDiscovery.DocumentSavedSearches import DocumentSavedSearch
from apps.documents.models.SearchDiscovery.DocumentSearchAlerts import DocumentSearchAlert
from apps.documents.models.SearchDiscovery.DocumentSearchSynonyms import DocumentSearchSynonym
from apps.documents.models.SearchDiscovery.DocumentSearchQueryLogs import DocumentSearchQueryLog
from apps.documents.models.CollaborationSharing.DocumentShares import DocumentShare
from apps.documents.models.CollaborationSharing.CoauthorSessions import CoauthorSession
from apps.documents.models.CollaborationSharing.DocumentTasks import DocumentTask
from apps.documents.models.CollaborationSharing.DocumentActivities import DocumentActivity
from apps.documents.models.SecurityAccessControl.DocumentAccessPermissions import DocumentAccessPermission
from apps.documents.models.SecurityAccessControl.WatermarkPolicies import WatermarkPolicy
from apps.documents.models.SecurityAccessControl.DocumentDrmPolicies import DocumentDrmPolicy
from apps.documents.models.SecurityAccessControl.DlpPolicies import DlpPolicy
from apps.documents.models.SecurityAccessControl.DlpIncidents import DlpIncident
from apps.documents.models.RecordsManagement.RetentionSchedules import RetentionSchedule
from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration
from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold
from apps.documents.models.RecordsManagement.DestructionCertificates import DestructionCertificate
from apps.documents.models.AuditReporting.DocumentAuditTrails import DocumentAuditTrail
from apps.documents.models.AuditReporting.AuditReportDefinitions import AuditReportDefinition
from apps.documents.models.AuditReporting.DocumentSecurityAlerts import DocumentSecurityAlert
from apps.documents.models.AuditReporting.ChainOfCustodyExports import ChainOfCustodyExport
from apps.documents.models.WorkflowAutomation.DocumentProcessDefinitions import DocumentProcessDefinition
from apps.documents.models.WorkflowAutomation.DocumentRoutingRules import DocumentRoutingRule
from apps.documents.models.WorkflowAutomation.DocumentProcessInstances import DocumentProcessInstance
from apps.documents.models.WorkflowAutomation.DocumentWebhookTriggers import DocumentWebhookTrigger
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import DocumentExternalConnector
from apps.documents.models.IntegrationEcosystem.ExternalRecordLinks import ExternalRecordLink
from apps.documents.models.IntegrationEcosystem.DocumentSyncJobs import DocumentSyncJob
from apps.documents.models.IntegrationEcosystem.DocumentApiApps import DocumentApiApp
from apps.documents.models.MobileDocumentAccess.MobileDevices import MobileDevice
from apps.documents.models.MobileDocumentAccess.MobileCaptureJobs import MobileCaptureJob
from apps.documents.models.MobileDocumentAccess.MobileApprovalActions import MobileApprovalAction
from apps.documents.models.MobileDocumentAccess.MobileNotifications import MobileNotification
from apps.documents.models.ArchivalPreservation.ArchivePolicies import ArchivePolicy
from apps.documents.models.ArchivalPreservation.ArchivalPackages import ArchivalPackage
from apps.documents.models.ArchivalPreservation.FormatMigrationJobs import FormatMigrationJob
from apps.documents.models.ArchivalPreservation.ArchiveRetrievalRequests import ArchiveRetrievalRequest
from apps.core.models import OrgUnit



@pytest.fixture
def document_template(db, tenant_a, admin_user):
    """Fixture providing a baseline active DocumentTemplate in tenant_a."""
    return DocumentTemplate.objects.create(
        tenant=tenant_a,
        name="Standard Operating Procedure Template",
        template_type="sop",
        category="quality",
        content="<h2>Document Scope</h2><p>Standard quality process procedure.</p>",
        owner=admin_user,
        is_active=True,
        is_locked=False,
    )


@pytest.fixture
def template_section(db, tenant_a, document_template):
    """Fixture providing a TemplateSection belonging to document_template."""
    return TemplateSection.objects.create(
        tenant=tenant_a,
        template=document_template,
        title="Quality Assurance Clause",
        section_type="boilerplate",
        content="All actions must strictly comply with current Good Manufacturing Practices (cGMP).",
        order=10,
        is_locked=False,
        is_mandatory=True,
    )


@pytest.fixture
def document_draft(db, tenant_a, admin_user, document_template):
    """Fixture providing an active working DocumentDraft in tenant_a."""
    return DocumentDraft.objects.create(
        tenant=tenant_a,
        template=document_template,
        title="Lab Calibration Procedure",
        document_type="sop",
        draft_version="0.1",
        content="<h2>Scope</h2><p>Equipment calibration in testing suite.</p>",
        word_count=7,
        status="draft",
        author=admin_user,
        is_collaboration_locked=False,
    )


@pytest.fixture
def draft_collaboration(db, tenant_a, member_user, document_draft):
    """Fixture providing an open DraftCollaboration feedback note on document_draft."""
    return DraftCollaboration.objects.create(
        tenant=tenant_a,
        draft=document_draft,
        author=member_user,
        entry_type="suggestion",
        comment_text="Ensure to include environmental temperature tolerances.",
        selected_text="testing suite",
        replacement_text="temperature-controlled testing suite",
        status="open",
    )


@pytest.fixture
def document(db, tenant_a, admin_user):
    """Fixture providing a baseline active Document in tenant_a."""
    return Document.objects.create(
        tenant=tenant_a,
        title="Enterprise Standard Operating Procedure",
        document_type="sop",
        classification="internal",
        status="published",
        versioning_scheme="semantic",
        current_version_label="1.0.0",
        current_version_no=1,
        owner=admin_user,
        description="Core operational procedure standard.",
    )


@pytest.fixture
def document_version(db, tenant_a, admin_user, document):
    """Fixture providing an official baseline DocumentVersion for document."""
    return DocumentVersion.objects.create(
        tenant=tenant_a,
        document=document,
        version_label="1.0.0",
        major_number=1,
        minor_number=0,
        patch_number=0,
        version_type="major",
        status="approved",
        is_official=True,
        change_summary="Initial official release",
        extracted_text="Section 1: Operating protocols and safety checks baseline.",
        author=admin_user,
    )


@pytest.fixture
def document_lock(db, tenant_a, admin_user, document, document_version):
    """Fixture providing an active DocumentLock held on document."""
    doc_lock = DocumentLock.objects.create(
        tenant=tenant_a,
        document=document,
        base_version=document_version,
        locked_by=admin_user,
        lock_type="exclusive",
        status="active",
        checkout_note="Annual procedure review and updates",
    )
    document.is_locked = True
    document.locked_by = admin_user
    document.save(update_fields=["is_locked", "locked_by"])
    return doc_lock


@pytest.fixture
def document_branch(db, tenant_a, admin_user, document, document_version):
    """Fixture providing an active DocumentBranch for what-if scenarios."""
    return DocumentBranch.objects.create(
        tenant=tenant_a,
        document=document,
        name="Branch-Safety-Spike",
        base_version=document_version,
        branch_type="what_if",
        status="active",
        created_by=admin_user,
        description="Exploring high-voltage quarantine protocols.",
    )


@pytest.fixture
def approval_workflow(db, tenant_a, admin_user, document, document_version):
    """Fixture providing a pending DocumentApprovalWorkflow in tenant_a."""
    return DocumentApprovalWorkflow.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        title="Official Procedure Sign-Off Pipeline",
        workflow_type="parallel",
        status="pending",
        urgency="medium",
        initiator=admin_user,
        total_stages=2,
        current_stage=1,
        allow_emergency_bypass=True,
    )


@pytest.fixture
def approval_request(db, tenant_a, member_user, approval_workflow):
    """Fixture providing an active pending DocumentApprovalRequest."""
    return DocumentApprovalRequest.objects.create(
        tenant=tenant_a,
        workflow=approval_workflow,
        stage_number=1,
        stage_name="Department Review",
        stage_type="parallel_all",
        approver=member_user,
        status="pending",
    )


@pytest.fixture
def document_signature(db, tenant_a, member_user, document, document_version, approval_request):
    """Fixture providing a cryptographically valid DocumentSignature."""
    return DocumentSignature.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        approval_request=approval_request,
        signer=member_user,
        signer_name="Jane Doe",
        signer_title="Lead Quality Analyst",
        signer_email="jane@acme.com",
        signature_type="biometric",
        signature_meaning="approval",
        document_checksum="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        is_valid=True,
    )


@pytest.fixture
def review_comment(db, tenant_a, member_user, document, document_version, approval_workflow):
    """Fixture providing an open blocking DocumentReviewComment."""
    return DocumentReviewComment.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        workflow=approval_workflow,
        author=member_user,
        annotation_type="critique",
        page_number=2,
        coordinate_ref="120,450,200,80",
        selected_text="Verify all calibrations",
        content="Specify calibration tolerance standard ISO 17025.",
        status="open",
        is_blocking=True,
    )


@pytest.fixture
def document_folder(db, tenant_a, admin_user):
    """Fixture providing a root DocumentFolder in tenant_a."""
    return DocumentFolder.objects.create(
        tenant=tenant_a,
        name="Corporate Policies",
        slug="corporate-policies",
        default_classification="internal",
        description="Official enterprise governance policies.",
        color_code="#2563eb",
        icon_name="folder",
        owner=admin_user,
        is_active=True,
    )


@pytest.fixture
def child_document_folder(db, tenant_a, admin_user, document_folder):
    """Fixture providing a child DocumentFolder nested under document_folder."""
    return DocumentFolder.objects.create(
        tenant=tenant_a,
        name="HR Policies",
        slug="hr-policies",
        parent=document_folder,
        default_classification="internal",
        description="Human resource rules and operating guidelines.",
        color_code="#059669",
        icon_name="users",
        owner=admin_user,
        is_active=True,
    )


@pytest.fixture
def storage_volume(db, tenant_a):
    """Fixture providing a primary StorageVolume in tenant_a."""
    return StorageVolume.objects.create(
        tenant=tenant_a,
        name="Primary NVMe SSD Store",
        code="VOL-SSD-01",
        backend_type="local_filesystem",
        base_path="/var/storage/nav_docs",
        tier="hot",
        max_capacity_bytes=100 * 1024 * 1024 * 1024,  # 100 GB
        utilized_bytes=10 * 1024 * 1024 * 1024,      # 10 GB
        is_default=True,
        is_active=True,
    )


@pytest.fixture
def target_document(db, tenant_a, admin_user):
    """Fixture providing a second Document in tenant_a for relationship linking."""
    return Document.objects.create(
        tenant=tenant_a,
        title="Quality Manual Baseline",
        document_type="policy",
        classification="internal",
        status="published",
        versioning_scheme="semantic",
        current_version_label="1.0.0",
        current_version_no=1,
        owner=admin_user,
        description="Quality manual companion reference.",
    )


@pytest.fixture
def document_relationship(db, tenant_a, admin_user, document, target_document):
    """Fixture providing a DocumentRelationship between document and target_document."""
    return DocumentRelationship.objects.create(
        tenant=tenant_a,
        source_document=document,
        target_document=target_document,
        relationship_type="references",
        description="Procedure directly references the quality manual clause.",
        is_bidirectional=False,
        created_by=admin_user,
    )


@pytest.fixture
def document_batch_import(db, tenant_a, admin_user, storage_volume):
    """Fixture providing a DocumentBatchImport record in tenant_a."""
    return DocumentBatchImport.objects.create(
        tenant=tenant_a,
        batch_name="Q4 Historical Document Ingestion",
        source_type="zip_archive",
        storage_volume=storage_volume,
        status="queued",
        total_files_detected=5,
        processed_files_count=0,
        failed_files_count=0,
        total_bytes_processed=1024 * 1024,
        created_by=admin_user,
    )


@pytest.fixture
def metadata_schema(db, tenant_a, admin_user):
    """Fixture providing an active MetadataSchema in tenant_a."""
    return MetadataSchema.objects.create(
        tenant=tenant_a,
        name="Contract Metadata Schema",
        code="CONTRACT_V1",
        target_type="contract",
        fields_definition_json='[{"key": "effective_date", "label": "Effective Date", "data_type": "date", "required": true}, {"key": "contract_value", "label": "Contract Value", "data_type": "decimal", "required": false}]',
        is_active=True,
        created_by=admin_user,
    )


@pytest.fixture
def taxonomy_term(db, tenant_a, admin_user):
    """Fixture providing a baseline TaxonomyTerm in tenant_a."""
    return TaxonomyTerm.objects.create(
        tenant=tenant_a,
        name="Financial Services",
        term_code="FIN-SERV",
        category="industry",
        description="Banking, securities, insurance, and asset management institutions.",
        synonyms_json='["banking", "wealth management", "fintech"]',
        is_governed=True,
        is_active=True,
        created_by=admin_user,
    )


@pytest.fixture
def child_taxonomy_term(db, tenant_a, admin_user, taxonomy_term):
    """Fixture providing a child TaxonomyTerm in tenant_a."""
    return TaxonomyTerm.objects.create(
        tenant=tenant_a,
        name="Investment Banking",
        term_code="FIN-INV",
        category="industry",
        parent=taxonomy_term,
        description="Underwriting, mergers, acquisitions, and advisory services.",
        synonyms_json='["m&a", "capital markets"]',
        is_governed=False,
        is_active=True,
        created_by=admin_user,
    )


@pytest.fixture
def document_metadata_value(db, tenant_a, document, document_version, metadata_schema):
    """Fixture providing an active DocumentMetadataValue in tenant_a."""
    return DocumentMetadataValue.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        schema=metadata_schema,
        field_name="contract_value",
        field_label="Contract Total Value",
        data_type="decimal",
        value_number=150000.00,
        source="manual_entry",
        validation_status="valid",
    )


@pytest.fixture
def document_ocr_job(db, tenant_a, admin_user, document, document_version):
    """Fixture providing an OCR job in tenant_a."""
    return DocumentOcrJob.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        ocr_engine="tesseract_ocr",
        status="completed",
        confidence_score=94.50,
        page_count=3,
        extracted_full_text="Agreement made between party A and party B for delivery of consulting services.",
        suggested_tags_json='["consulting", "agreement", "q4"]',
        created_by=admin_user,
    )


@pytest.fixture
def document_saved_search(db, tenant_a, admin_user):
    """Fixture providing a baseline DocumentSavedSearch in tenant_a."""
    return DocumentSavedSearch.objects.create(
        tenant=tenant_a,
        name="All Active Policies",
        description="Filter for published policy documents",
        query_text="policy",
        filters_json={"document_type": "policy", "status": "published"},
        facet_filters_json={"classification": ["internal"]},
        sort_by="-updated_at",
        visibility="public",
        owner=admin_user,
        is_pinned=True,
        is_active=True,
    )


@pytest.fixture
def document_search_alert(db, tenant_a, admin_user, document_saved_search):
    """Fixture providing a baseline DocumentSearchAlert in tenant_a."""
    return DocumentSearchAlert.objects.create(
        tenant=tenant_a,
        saved_search=document_saved_search,
        subscriber=admin_user,
        delivery_channel="in_app",
        frequency="daily",
        is_active=True,
    )


@pytest.fixture
def document_search_synonym(db, tenant_a, admin_user):
    """Fixture providing a baseline DocumentSearchSynonym in tenant_a."""
    return DocumentSearchSynonym.objects.create(
        tenant=tenant_a,
        term="agreement",
        synonyms="contract, accord, deal",
        category="domain",
        language="en",
        is_bidirectional=True,
        is_active=True,
        created_by=admin_user,
    )


@pytest.fixture
def document_search_query_log(db, tenant_a, admin_user):
    """Fixture providing a baseline DocumentSearchQueryLog in tenant_a."""
    return DocumentSearchQueryLog.objects.create(
        tenant=tenant_a,
        query_text="safety procedures",
        search_source="search_hub",
        filters_applied_json={"status": "published"},
        results_count=5,
        execution_time_ms=45.2,
        user=admin_user,
    )


@pytest.fixture
def org_unit_a(db, tenant_a):
    """Fixture providing an OrgUnit in tenant_a."""
    return OrgUnit.objects.create(
        tenant=tenant_a,
        name="Engineering Dept",
        kind="department",
    )


@pytest.fixture
def document_share(db, tenant_a, admin_user, member_user, document, document_version):
    """Fixture providing an active internal DocumentShare in tenant_a."""
    return DocumentShare.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        share_type="internal_user",
        access_level="view",
        shared_by=admin_user,
        shared_with_user=member_user,
        is_active=True,
    )


@pytest.fixture
def public_document_share(db, tenant_a, admin_user, document, document_version):
    """Fixture providing a public link DocumentShare in tenant_a."""
    share = DocumentShare.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        share_type="public_link",
        access_level="download",
        shared_by=admin_user,
        is_active=True,
        require_password=True,
        allow_download=True,
    )
    share.set_password("Secret123!")
    share.save()
    return share


@pytest.fixture
def coauthor_session(db, tenant_a, admin_user, document, document_version):
    """Fixture providing an active CoauthorSession in tenant_a."""
    return CoauthorSession.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        user=admin_user,
        client_id="client-test-session-123",
        status="active",
        color_code="#3B82F6",
        cursor_position_json={"line": 1, "column": 5},
    )


@pytest.fixture
def document_task(db, tenant_a, admin_user, member_user, document, document_version):
    """Fixture providing an assigned DocumentTask in tenant_a."""
    return DocumentTask.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        title="Review Section 3 Technical Specs",
        description="Verify compliance with ISO standard.",
        task_type="review",
        priority="high",
        status="pending",
        assigned_by=admin_user,
        assigned_to=member_user,
    )


@pytest.fixture
def document_activity(db, tenant_a, admin_user, member_user, document):
    """Fixture providing a DocumentActivity notification in tenant_a."""
    return DocumentActivity.objects.create(
        tenant=tenant_a,
        document=document,
        actor=admin_user,
        target_user=member_user,
        action_type="task_assigned",
        title="New Task Assigned",
        description="Admin assigned task Review Section 3 to you.",
        is_read=False,
    )


# --- Sub-module 13.7: Security & Access Control Fixtures ---

@pytest.fixture
def document_permission(db, tenant_a, admin_user, member_user, document):
    """Fixture providing an active user DocumentAccessPermission in tenant_a."""
    return DocumentAccessPermission.objects.create(
        tenant=tenant_a,
        document=document,
        grantee_type="user",
        user=member_user,
        permission_level="editor",
        can_read=True,
        can_write=True,
        can_delete=False,
        can_download=True,
        can_print=True,
        can_share=False,
        is_active=True,
        created_by=admin_user,
    )


@pytest.fixture
def watermark_policy(db, tenant_a, admin_user):
    """Fixture providing an active WatermarkPolicy in tenant_a."""
    return WatermarkPolicy.objects.create(
        tenant=tenant_a,
        name="Confidential Overlay Policy",
        slug="confidential-overlay-policy",
        classification="confidential",
        document_type="all",
        watermark_text="{{classification}} | {{user_email}} | {{ip_address}}",
        secondary_text="PROPRIETARY & CONFIDENTIAL",
        position="diagonal_center",
        rotation_angle=-45,
        opacity_percent=25,
        font_size=32,
        font_color="#EF4444",
        priority=10,
        enforce_on_view=True,
        enforce_on_download=True,
        enforce_on_print=True,
        is_active=True,
        created_by=admin_user,
    )


@pytest.fixture
def drm_policy(db, tenant_a, admin_user, document):
    """Fixture providing an active DocumentDrmPolicy in tenant_a."""
    return DocumentDrmPolicy.objects.create(
        tenant=tenant_a,
        name="Executive NDA DRM Shield",
        slug="executive-nda-drm-shield",
        classification="restricted",
        target_document=document,
        allow_print=False,
        allow_copy_paste=False,
        screen_shield_enabled=True,
        secure_viewer_required=True,
        require_watermark=True,
        expiry_days=30,
        max_offline_hours=0,
        encryption_standard="AES_256_GCM",
        is_active=True,
        is_revoked=False,
        created_by=admin_user,
    )


@pytest.fixture
def dlp_policy(db, tenant_a, admin_user):
    """Fixture providing an active DlpPolicy with built-in pattern in tenant_a."""
    return DlpPolicy.objects.create(
        tenant=tenant_a,
        name="PCI-DSS Card Number Shield",
        slug="pci-dss-card-number-shield",
        rule_type="built_in_pattern",
        built_in_pattern="credit_card_pci",
        action="block_save",
        severity="critical",
        apply_to_all_types=True,
        notify_security_officer=True,
        notification_email="security@acme.com",
        is_active=True,
        created_by=admin_user,
    )


@pytest.fixture
def dlp_incident(db, tenant_a, member_user, document, dlp_policy):
    """Fixture providing an open DlpIncident in tenant_a."""
    return DlpIncident.objects.create(
        tenant=tenant_a,
        policy=dlp_policy,
        document=document,
        triggered_by=member_user,
        action_taken="blocked",
        severity="critical",
        matches_detected_count=1,
        snippet_redacted="4111-****-****-1111",
        resolution_notes="Detected unmasked Visa card in document draft upload.",
        resolution_status="open",
    )


@pytest.fixture
def retention_schedule(db, tenant_a, admin_user):
    """Fixture providing an active RetentionSchedule in tenant_a."""
    return RetentionSchedule.objects.create(
        tenant=tenant_a,
        name="Financial & Tax Records Schedule",
        schedule_code="RET-FIN-001",
        compliance_framework="irs_rev_proc",
        retention_mode="regulatory_worm",
        retention_period_years=7,
        cutoff_trigger="end_of_fiscal_year",
        disposition_action="secure_purge",
        requires_legal_review=True,
        is_active=True,
        created_by=admin_user,
    )


@pytest.fixture
def record_declaration(db, tenant_a, admin_user, document, document_version, retention_schedule):
    """Fixture providing an active official RecordDeclaration in tenant_a."""
    return RecordDeclaration.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        retention_schedule=retention_schedule,
        declared_by=admin_user,
        record_status="active",
        is_locked=True,
        is_vital_record=True,
        vital_record_category="regulatory_filing",
        retrieval_sla_hours=4,
    )


@pytest.fixture
def document_legal_hold(db, tenant_a, admin_user, document):
    """Fixture providing an active litigation DocumentLegalHold in tenant_a."""
    return DocumentLegalHold.objects.create(
        tenant=tenant_a,
        document=document,
        matter_name="SEC v. Acme Audit Inquiry",
        hold_reason="regulatory_inquiry",
        court_or_agency="Securities and Exchange Commission",
        issued_by=admin_user,
        is_active=True,
    )


@pytest.fixture
def destruction_certificate(db, tenant_a, admin_user, record_declaration):
    """Fixture providing a pending DestructionCertificate in tenant_a."""
    return DestructionCertificate.objects.create(
        tenant=tenant_a,
        record_declaration=record_declaration,
        destruction_type="document_and_history",
        destruction_method="cryptographic_erasure",
        status="pending_approval",
        legal_hold_verified_clear=True,
    )


# --- Sub-module 13.10: Audit Trail & Reporting Fixtures ---

@pytest.fixture
def document_audit_trail(db, tenant_a, admin_user, document, document_version):
    """Fixture providing a verified DocumentAuditTrail record in tenant_a."""
    return DocumentAuditTrail.objects.create(
        tenant=tenant_a,
        document=document,
        version=document_version,
        actor=admin_user,
        actor_email_snapshot="admin@acme.com",
        action_type="viewed",
        document_number_snapshot=document.number,
        document_title_snapshot=document.title,
        is_success=True,
        details_json={"action": "viewed_online"},
    )


@pytest.fixture
def audit_report_definition(db, tenant_a, admin_user):
    """Fixture providing an active custom AuditReportDefinition in tenant_a."""
    return AuditReportDefinition.objects.create(
        tenant=tenant_a,
        name="Quarterly Access Compliance Audit",
        report_type="user_activity",
        description="Comprehensive quarterly user access and view report.",
        filter_criteria_json={"is_success": True},
        output_format="table_view",
        status="active",
        is_system_preset=False,
        created_by=admin_user,
    )


@pytest.fixture
def document_security_alert(db, tenant_a, member_user, document):
    """Fixture providing an open DocumentSecurityAlert in tenant_a."""
    return DocumentSecurityAlert.objects.create(
        tenant=tenant_a,
        title="Mass Download Anomaly Detected",
        alert_type="mass_download",
        severity="high",
        status="investigating",
        target_user=member_user,
        target_document=document,
        risk_score=78,
        description="Detected rapid downloads of 25 documents within 5 minutes.",
        evidence_json={"download_count_last_hour": 25, "threshold": 10},
    )


@pytest.fixture
def custody_export(db, tenant_a, admin_user, document):
    """Fixture providing an active ChainOfCustodyExport in tenant_a."""
    from datetime import timedelta
    from django.utils import timezone

    pkg = ChainOfCustodyExport(
        tenant=tenant_a,
        title="Regulatory Compliance Evidence Package",
        regulatory_framework="fda_21cfr11",
        scope="single_document",
        document=document,
        auditor_name="Dr. Marcus Vance",
        auditor_email="m.vance@fda.gov",
        auditor_organization="US Food and Drug Administration",
        expires_at=timezone.now() + timedelta(days=30),
        is_portal_active=True,
        created_by=admin_user,
    )
    pkg.set_passcode("AuditPass2026!")
    pkg.save()
    return pkg


# --- Sub-module 13.11: Workflow Automation & BPM Fixtures ---

@pytest.fixture
def process_definition(db, tenant_a, admin_user, document_folder, org_unit_a):
    """Fixture providing a published, valid BPM DocumentProcessDefinition in tenant_a."""
    from django.utils import timezone

    return DocumentProcessDefinition.objects.create(
        tenant=tenant_a,
        name="Test Contract Intake Blueprint",
        code="DBPM-TEST-01",
        description="Published BPMN test blueprint with gateway and approval subprocess.",
        process_category="contract_review",
        trigger_event="document_created",
        target_document_type="all",
        target_folder=document_folder,
        department=org_unit_a,
        owner=admin_user,
        version_number=1,
        status="published",
        is_active=True,
        sla_target_hours=48,
        published_at=timezone.now(),
        swimlanes_json=[
            {"id": "lane_intake", "name": "Intake", "role": "Coordinator"},
            {"id": "lane_legal", "name": "Legal", "role": "Reviewer"},
        ],
        nodes_json=[
            {"id": "n_start", "type": "start_event", "label": "Start", "lane_id": "lane_intake"},
            {"id": "n_task", "type": "user_task", "label": "Initial Triage", "lane_id": "lane_intake"},
            {"id": "n_gw", "type": "exclusive_gateway", "label": "Confidential?", "lane_id": "lane_legal"},
            {"id": "n_app", "type": "approval_subprocess", "label": "Executive Approval", "lane_id": "lane_legal"},
            {"id": "n_std", "type": "user_task", "label": "Standard Review", "lane_id": "lane_legal"},
            {"id": "n_end", "type": "end_event", "label": "Completed", "lane_id": "lane_legal"},
        ],
        transitions_json=[
            {"from_node": "n_start", "to_node": "n_task", "label": "Begin"},
            {"from_node": "n_task", "to_node": "n_gw", "label": "Route"},
            {
                "from_node": "n_gw",
                "to_node": "n_app",
                "label": "Confidential",
                "condition": {"source": "document", "field": "classification", "op": "eq", "value": "confidential"},
            },
            {"from_node": "n_gw", "to_node": "n_std", "label": "Standard", "is_default": True},
            {"from_node": "n_app", "to_node": "n_end", "label": "Signed"},
            {"from_node": "n_std", "to_node": "n_end", "label": "Done"},
        ],
    )


@pytest.fixture
def draft_process_definition(db, tenant_a, admin_user, document_folder, org_unit_a):
    """Fixture providing a draft BPM DocumentProcessDefinition in tenant_a."""
    return DocumentProcessDefinition.objects.create(
        tenant=tenant_a,
        name="Draft OCR Triage Flow",
        code="DBPM-TEST-DRAFT",
        description="Editable draft process blueprint.",
        process_category="ocr_classification",
        trigger_event="ocr_completed",
        target_document_type="all",
        target_folder=document_folder,
        department=org_unit_a,
        owner=admin_user,
        version_number=1,
        status="draft",
        is_active=True,
        sla_target_hours=24,
        swimlanes_json=[{"id": "lane_main", "name": "Operations", "role": "Operator"}],
        nodes_json=[
            {"id": "d_start", "type": "start_event", "label": "Start", "lane_id": "lane_main"},
            {"id": "d_end", "type": "end_event", "label": "End", "lane_id": "lane_main"},
        ],
        transitions_json=[{"from_node": "d_start", "to_node": "d_end", "label": "Finish"}],
    )


@pytest.fixture
def routing_rule(db, tenant_a, admin_user, process_definition, document_folder, org_unit_a):
    """Fixture providing an active DocumentRoutingRule in tenant_a."""
    return DocumentRoutingRule.objects.create(
        tenant=tenant_a,
        name="Confidential Contract Routing Rule",
        description="Routes confidential documents to folder and auto-populates metadata.",
        process_definition=process_definition,
        rule_type="routing_distribution",
        trigger_event="on_upload",
        priority=10,
        condition_logic_mode="all_and",
        conditions_json=[
            {"source": "document", "field": "classification", "op": "eq", "value": "internal"},
        ],
        auto_populate_json={
            "document_fields": {"tags": "auto-routed"},
            "metadata_fields": {"bpm_tier": "Standard"},
        },
        route_action="move_to_folder",
        destination_folder=document_folder,
        route_to_org_unit=org_unit_a,
        route_to_user=admin_user,
        is_active=True,
        owner=admin_user,
    )


@pytest.fixture
def process_instance(db, tenant_a, admin_user, process_definition, document, document_version, org_unit_a):
    """Fixture providing a running DocumentProcessInstance via start_process_instance."""
    from apps.documents.services.workflow_automation import start_process_instance

    return start_process_instance(
        tenant=tenant_a,
        process_definition=process_definition,
        document=document,
        actor=admin_user,
        version=document_version,
        department=org_unit_a,
        assignee=admin_user,
        context_variables={"source": "pytest"},
    )


@pytest.fixture
def webhook_trigger(db, tenant_a, admin_user, process_definition):
    """Fixture providing an active outbound DocumentWebhookTrigger with encrypted secret."""
    wh = DocumentWebhookTrigger(
        tenant=tenant_a,
        name="Test ERP Process Completed Hook",
        description="Outbound webhook subscription for contract process completion.",
        direction="outbound_webhook",
        trigger_event="process.completed",
        process_definition=process_definition,
        target_url="https://hooks.partner-erp.example/naverp/dms-events",
        http_method="post",
        payload_format="cloudevents_json",
        custom_headers={"X-NavERP-Test": "1"},
        payload_template_json={"source": "naverp-test"},
        retry_policy_max=5,
        is_active=True,
        owner=admin_user,
    )
    wh.generate_signing_secret()
    wh.save()
    return wh


# --- Sub-module 13.12: Integration & API Ecosystem Fixtures ---

@pytest.fixture
def external_connector(db, tenant_a, admin_user, document_folder):
    """Fixture providing a DocumentExternalConnector in tenant_a."""
    conn = DocumentExternalConnector(
        tenant=tenant_a,
        name="Test SAP S/4HANA Connector",
        connector_family="erp",
        provider="sap",
        auth_mode="oauth2",
        sync_direction="bidirectional",
        status="connected",
        base_url="https://sap-api.example.com/odata/v4",
        conflict_policy="dms_wins",
        is_sandbox=True,
        default_folder=document_folder,
        owner=admin_user,
    )
    conn.generate_auth_secret()
    conn.save()
    return conn


@pytest.fixture
def external_record_link(db, tenant_a, admin_user, external_connector, document, document_version):
    """Fixture providing an ExternalRecordLink in tenant_a."""
    return ExternalRecordLink.objects.create(
        tenant=tenant_a,
        connector=external_connector,
        document=document,
        document_version=document_version,
        external_system="sap",
        external_object_type="purchase_order",
        external_record_id="PO-TEST-001",
        external_record_label="Test SAP PO",
        external_url="https://sap-api.example.com/po/PO-TEST-001",
        sync_direction="bidirectional",
        sync_status="linked",
        linked_by=admin_user,
    )


@pytest.fixture
def document_sync_job(db, tenant_a, admin_user, external_connector, document_folder):
    """Fixture providing a queued DocumentSyncJob in tenant_a."""
    return DocumentSyncJob.objects.create(
        tenant=tenant_a,
        connector=external_connector,
        target_folder=document_folder,
        job_type="delta_sync",
        direction="bidirectional",
        status="queued",
        triggered_by=admin_user,
    )


@pytest.fixture
def document_api_app(db, tenant_a, admin_user, webhook_trigger):
    """Fixture providing a sandbox DocumentApiApp in tenant_a."""
    return DocumentApiApp.objects.create(
        tenant=tenant_a,
        name="Test Portal REST App",
        description="Sandbox REST client for DMS.",
        app_type="rest_client",
        environment="sandbox",
        api_protocol="rest_v1",
        allowed_scopes="documents.read search.query",
        cors_origins_json=["https://portal.example.com"],
        sandbox_test_mode=True,
        sandbox_watermark_enabled=True,
        sdk_language="python",
        status="sandbox_active",
        webhook_trigger=webhook_trigger,
        owner=admin_user,
    )


@pytest.fixture
def mobile_device(db, tenant_a, admin_user):
    """Fixture providing an active corporate MobileDevice in tenant_a."""
    return MobileDevice.objects.create(
        tenant=tenant_a,
        device_name="Test iPhone",
        platform="ios",
        os_version="iOS 18.2",
        managed_mode="corporate",
        status="active",
        owner=admin_user,
    )


@pytest.fixture
def mobile_capture_job(db, tenant_a, admin_user, mobile_device, document):
    """Fixture providing a completed MobileCaptureJob in tenant_a."""
    return MobileCaptureJob.objects.create(
        tenant=tenant_a,
        title="Test scan",
        source="camera_scan",
        pages_captured=3,
        ocr_status="completed",
        ocr_text="Extracted text",
        status="completed",
        device=mobile_device,
        document=document,
        captured_by=admin_user,
    )


@pytest.fixture
def mobile_approval_action(db, tenant_a, admin_user, mobile_device, approval_request):
    """Fixture providing a completed MobileApprovalAction in tenant_a."""
    return MobileApprovalAction.objects.create(
        tenant=tenant_a,
        approval_request=approval_request,
        device=mobile_device,
        action="approve",
        status="completed",
        biometric_verified=True,
        acted_by=admin_user,
    )


@pytest.fixture
def mobile_notification(db, tenant_a, admin_user, mobile_device, document):
    """Fixture providing a sent MobileNotification in tenant_a."""
    return MobileNotification.objects.create(
        tenant=tenant_a,
        title="Test notification",
        message="A document was assigned.",
        category="document_assigned",
        priority="high",
        status="sent",
        device=mobile_device,
        recipient=admin_user,
        document=document,
    )


# ===== 13.14 Archival & Long-Term Preservation =====


@pytest.fixture
def archival_preservation_policy(db, tenant_a, admin_user, storage_volume, document_folder):
    """Fixture providing an active age_modified ArchivePolicy in tenant_a."""
    obj = ArchivePolicy(
        tenant=tenant_a,
        name="13.14 Age Modified Archive Policy",
        code="ARCH-T1314-AGE",
        description="Archives documents modified over 30 days ago.",
        trigger_type="age_modified",
        age_threshold_days=30,
        target_folder=document_folder,
        target_document_type="all",
        min_classification="public",
        target_volume=storage_volume,
        default_target_format="pdf_a_2b",
        default_package_format="bagit",
        default_worm_mode="governance",
        default_worm_retention_years=7,
        cooldown_days=120,
        fixity_check_interval_days=90,
        is_active=True,
        priority=10,
        owner=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def archival_preservation_package(db, tenant_a, admin_user, document, document_version, archival_preservation_policy, storage_volume):
    """Fixture providing an unlocked governance ArchivalPackage in tenant_a."""
    obj = ArchivalPackage(
        tenant=tenant_a,
        title="13.14 Test Governance AIP",
        document=document,
        version=document_version,
        policy=archival_preservation_policy,
        storage_volume=storage_volume,
        package_type="aip",
        package_format="bagit",
        oais_status="preserved_aip",
        storage_location="cold/test/gov-aip",
        archive_size_bytes=2048,
        detected_mime_type="application/pdf",
        pronom_puid="fmt/477",
        preservation_format="pdf_a_2b",
        format_risk_level="low",
        checksum_algorithm="sha256",
        expected_checksum="a" * 64,
        worm_mode="governance",
        vault_lock_state="unlocked",
        archived_by=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def archival_preservation_locked_package(db, tenant_a, admin_user, document, document_version, archival_preservation_policy, storage_volume):
    """Fixture providing a compliance-locked immutable ArchivalPackage in tenant_a."""
    from datetime import timedelta
    from django.utils import timezone

    obj = ArchivalPackage(
        tenant=tenant_a,
        title="13.14 Compliance Locked AIP",
        document=document,
        version=document_version,
        policy=archival_preservation_policy,
        storage_volume=storage_volume,
        package_type="aip",
        package_format="bagit",
        oais_status="preserved_aip",
        storage_location="glacier/test/comp-aip",
        archive_size_bytes=4096,
        pronom_puid="fmt/477",
        preservation_format="pdf_a_2b",
        format_risk_level="low",
        checksum_algorithm="sha256",
        expected_checksum="b" * 64,
        worm_mode="compliance",
        worm_retain_until=timezone.now().date() + timedelta(days=365 * 7),
        vault_lock_state="unlocked",
        archived_by=admin_user,
    )
    obj.full_clean()
    obj.save()
    obj.advance_vault_lock(admin_user)
    obj.advance_vault_lock(admin_user)
    return obj


@pytest.fixture
def archival_preservation_migration_job(db, tenant_a, admin_user, document, document_version, archival_preservation_package, archival_preservation_policy):
    """Fixture providing a queued FormatMigrationJob in tenant_a."""
    obj = FormatMigrationJob(
        tenant=tenant_a,
        document=document,
        source_version=document_version,
        archival_package=archival_preservation_package,
        policy=archival_preservation_policy,
        migration_type="pdf_a_conversion",
        job_status="queued",
        source_format="DOCX",
        source_pronom_puid="fmt/412",
        target_format="pdf_a_2b",
        target_pronom_puid="fmt/477",
        keep_original_bitstream=True,
        conversion_engine="manual_upload",
        validation_status="not_validated",
        requested_by=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def archival_preservation_retrieval_request(db, tenant_a, admin_user, document, archival_preservation_package):
    """Fixture providing a requested ArchiveRetrievalRequest in tenant_a."""
    from decimal import Decimal

    obj = ArchiveRetrievalRequest(
        tenant=tenant_a,
        title="13.14 Test Retrieval Request",
        archival_package=archival_preservation_package,
        document=document,
        request_type="temporary_rehydration",
        retrieval_tier="standard",
        estimated_sla_hours=Decimal("12.00"),
        status="requested",
        business_justification="Audit inspection of archived package.",
        access_duration_hours=72,
        max_downloads=5,
        requested_by=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def archival_preservation_grant_request(db, tenant_a, admin_user, document, archival_preservation_package):
    """Fixture providing an approved ready ArchiveRetrievalRequest with active grant in tenant_a."""
    from django.utils import timezone

    obj = ArchiveRetrievalRequest(
        tenant=tenant_a,
        title="13.14 Active Grant Request",
        archival_package=archival_preservation_package,
        document=document,
        request_type="external_access_grant",
        retrieval_tier="expedited",
        status="approved",
        business_justification="External counsel review grant.",
        access_duration_hours=48,
        max_downloads=3,
        allow_download=True,
        requested_by=admin_user,
        approved_by=admin_user,
        approved_at=timezone.now(),
        recipient_name="External Counsel",
        recipient_email="counsel@example.com",
    )
    obj.full_clean()
    obj.mark_ready()
    obj.issue_grant("StrongPasscode123!", duration_hours=48, max_downloads=3, allow_download=True)
    obj._raw_passcode = "StrongPasscode123!"
    return obj


@pytest.fixture
def archival_preservation_tenant_b_bundle(db, tenant_b, admin_b):
    """Fixture providing isolated Tenant B 13.14 records for cross-tenant IDOR testing."""
    doc_b = Document.objects.create(
        tenant=tenant_b,
        title="Tenant B Secret Document",
        document_type="contract",
        classification="restricted",
        status="published",
        owner=admin_b,
    )
    ver_b = DocumentVersion.objects.create(
        tenant=tenant_b,
        document=doc_b,
        version_label="1.0",
        major_number=1,
        minor_number=0,
        author=admin_b,
    )
    pol_b = ArchivePolicy(
        tenant=tenant_b,
        name="Tenant B Policy",
        code="ARCH-B-01",
        trigger_type="manual",
        target_document_type="all",
        min_classification="public",
        owner=admin_b,
    )
    pol_b.full_clean()
    pol_b.save()
    pkg_b = ArchivalPackage(
        tenant=tenant_b,
        title="Tenant B Secret AIP",
        document=doc_b,
        version=ver_b,
        policy=pol_b,
        package_type="aip",
        oais_status="preserved_aip",
        checksum_algorithm="sha256",
        expected_checksum="f" * 64,
        archived_by=admin_b,
    )
    pkg_b.full_clean()
    pkg_b.save()
    mig_b = FormatMigrationJob(
        tenant=tenant_b,
        document=doc_b,
        source_version=ver_b,
        archival_package=pkg_b,
        policy=pol_b,
        requested_by=admin_b,
    )
    mig_b.full_clean()
    mig_b.save()
    ret_b = ArchiveRetrievalRequest(
        tenant=tenant_b,
        title="Tenant B Retrieval",
        archival_package=pkg_b,
        document=doc_b,
        business_justification="Tenant B internal review.",
        requested_by=admin_b,
    )
    ret_b.full_clean()
    ret_b.save()
    return {
        "document": doc_b,
        "version": ver_b,
        "policy": pol_b,
        "package": pkg_b,
        "migration": mig_b,
        "retrieval": ret_b,
    }










# ===== 13.15 Electronic Forms & Data Capture =====

ELECTRONIC_FORMS_PASSCODE = "Passcode2027!"

ELECTRONIC_FORMS_MODEL_FIELDS = {
    "ElectronicForm": (
        "id",
        "tenant",
        "created_at",
        "updated_at",
        "number",
        "title",
        "slug",
        "description",
        "category",
        "status",
        "version_number",
        "published_at",
        "schema_json",
        "logic_rules_json",
        "theme_config_json",
        "accent_color",
        "allow_web_intake",
        "allow_mobile_intake",
        "allow_kiosk_mode",
        "allow_anonymous_public",
        "public_token",
        "require_passcode",
        "passcode_hash",
        "kiosk_auto_reset_seconds",
        "kiosk_idle_timeout_seconds",
        "allow_save_and_resume",
        "allow_offline_cache",
        "consent_required",
        "rate_limit_per_hour",
        "max_submissions",
        "opens_at",
        "closes_at",
        "default_folder",
        "metadata_schema",
        "retention_schedule",
        "process_definition",
        "default_kiosk_device",
        "consent_purpose",
        "notification_rule",
        "department",
        "owner",
        "default_document_type",
        "default_classification",
        "view_count",
        "start_count",
        "submission_count",
    ),
    "FormWorkflowStep": (
        "id",
        "tenant",
        "created_at",
        "updated_at",
        "number",
        "form",
        "step_order",
        "name",
        "description",
        "step_type",
        "assignment_mode",
        "assignee_user",
        "assignee_role",
        "assignee_org_unit",
        "assignee_field_key",
        "condition_json",
        "on_approve_action",
        "on_approve_target_step",
        "on_reject_action",
        "on_reject_target_step",
        "sla_hours",
        "escalation_user",
        "escalation_role",
        "notification_template",
        "notification_rule",
        "notify_submitter_on_enter",
        "notify_submitter_on_complete",
        "is_required",
        "is_active",
    ),
    "FormDocumentRule": (
        "id",
        "tenant",
        "created_at",
        "updated_at",
        "number",
        "form",
        "name",
        "is_active",
        "priority",
        "trigger_event",
        "output_mode",
        "output_format",
        "template",
        "target_folder",
        "target_document",
        "metadata_schema",
        "title_pattern",
        "condition_json",
        "field_mapping_json",
        "conditional_sections_json",
        "metadata_mapping_json",
        "naming_tags_pattern",
        "target_document_type",
        "target_classification",
        "auto_declare_record",
        "retention_schedule",
        "auto_start_approval",
        "auto_start_process",
        "process_definition",
        "webhook_trigger",
        "notes",
    ),
    "ElectronicFormSubmission": (
        "id",
        "tenant",
        "created_at",
        "updated_at",
        "number",
        "form",
        "submission_channel",
        "form_version_snapshot",
        "schema_snapshot_json",
        "status",
        "response_data_json",
        "computed_values_json",
        "validation_status",
        "validation_errors_json",
        "step_history_json",
        "current_step_order",
        "started_at",
        "submitted_at",
        "completed_at",
        "completion_seconds",
        "total_visible_fields",
        "answered_fields_count",
        "field_completion_pct",
        "last_field_interacted",
        "offline_client_id",
        "resume_token_hash",
        "submitter_user",
        "submitter_party",
        "submitter_name",
        "submitter_email",
        "ip_address",
        "user_agent",
        "consent_captured",
        "consent_timestamp",
        "consent_record",
        "signature_data_ref",
        "submission_hash",
        "uploaded_attachment",
        "kiosk_device",
        "generated_draft",
        "generated_document",
        "generated_version",
        "approval_workflow",
        "process_instance",
        "record_declaration",
        "notes",
    ),
}

ELECTRONIC_FORMS_FORM_FIELDS = {
    "ElectronicFormForm": (
        "title",
        "slug",
        "description",
        "category",
        "schema_json",
        "logic_rules_json",
        "theme_config_json",
        "accent_color",
        "allow_web_intake",
        "allow_mobile_intake",
        "allow_kiosk_mode",
        "allow_anonymous_public",
        "kiosk_auto_reset_seconds",
        "kiosk_idle_timeout_seconds",
        "allow_save_and_resume",
        "allow_offline_cache",
        "consent_required",
        "rate_limit_per_hour",
        "max_submissions",
        "opens_at",
        "closes_at",
        "default_folder",
        "metadata_schema",
        "retention_schedule",
        "process_definition",
        "default_kiosk_device",
        "consent_purpose",
        "notification_rule",
        "department",
        "default_document_type",
        "default_classification",
    ),
    "ElectronicFormPasscodeForm": (
        "passcode",
        "confirm_passcode",
        "clear_passcode",
    ),
    "FormWorkflowStepForm": (
        "form",
        "step_order",
        "name",
        "description",
        "step_type",
        "assignment_mode",
        "assignee_user",
        "assignee_role",
        "assignee_org_unit",
        "assignee_field_key",
        "condition_json",
        "on_approve_action",
        "on_approve_target_step",
        "on_reject_action",
        "on_reject_target_step",
        "sla_hours",
        "escalation_user",
        "escalation_role",
        "notification_template",
        "notification_rule",
        "notify_submitter_on_enter",
        "notify_submitter_on_complete",
        "is_required",
        "is_active",
    ),
    "FormDocumentRuleForm": (
        "form",
        "name",
        "is_active",
        "priority",
        "trigger_event",
        "output_mode",
        "output_format",
        "template",
        "target_folder",
        "target_document",
        "metadata_schema",
        "title_pattern",
        "condition_json",
        "field_mapping_json",
        "conditional_sections_json",
        "metadata_mapping_json",
        "naming_tags_pattern",
        "target_document_type",
        "target_classification",
        "auto_declare_record",
        "retention_schedule",
        "auto_start_approval",
        "auto_start_process",
        "process_definition",
        "webhook_trigger",
        "notes",
    ),
    "ElectronicFormSubmissionForm": (
        "form",
        "submission_channel",
        "response_data_json",
        "offline_client_id",
        "submitter_party",
        "submitter_name",
        "submitter_email",
        "consent_captured",
        "signature_data_ref",
        "uploaded_attachment",
        "kiosk_device",
        "notes",
    ),
}

ELECTRONIC_FORMS_URL_NAMES = (
    # ElectronicForm (15)
    "electronic_form_list",
    "electronic_form_create",
    "electronic_form_public_intake",
    "electronic_form_kiosk_intake",
    "electronic_form_detail",
    "electronic_form_edit",
    "electronic_form_delete",
    "electronic_form_builder",
    "electronic_form_builder_save",
    "electronic_form_preview",
    "electronic_form_publish",
    "electronic_form_pause",
    "electronic_form_archive",
    "electronic_form_set_passcode",
    "electronic_form_rotate_token",
    # FormWorkflowStep (6)
    "form_workflow_step_list",
    "form_workflow_step_create",
    "form_workflow_step_reorder",
    "form_workflow_step_detail",
    "form_workflow_step_edit",
    "form_workflow_step_delete",
    # FormDocumentRule (6)
    "form_document_rule_list",
    "form_document_rule_create",
    "form_document_rule_detail",
    "form_document_rule_edit",
    "form_document_rule_delete",
    "form_document_rule_test_merge",
    # ElectronicFormSubmission (11)
    "electronic_form_submission_list",
    "electronic_form_submission_create",
    "form_approval_inbox",
    "electronic_form_analytics",
    "electronic_form_submission_export",
    "electronic_form_submission_resume",
    "electronic_form_submission_detail",
    "electronic_form_submission_edit",
    "electronic_form_submission_delete",
    "electronic_form_submission_step_action",
    "electronic_form_submission_generate_doc",
)


def _electronic_forms_build_submission(
    *,
    tenant,
    form_obj,
    status,
    response_data,
    channel="web",
    submitter_user=None,
    submitter_name="",
    submitter_email="",
    completion_seconds=None,
    consent_captured=False,
    issue_resume=False,
):
    from datetime import timedelta

    from django.utils import timezone

    from apps.documents.models.ElectronicForms.ElectronicFormSubmissions import (
        ElectronicFormSubmission,
    )
    from apps.documents.services.electronic_forms import validate_submission_payload

    now = timezone.now()
    val_result = validate_submission_payload(
        form_obj.field_list,
        form_obj.logic_rules_json or [],
        response_data,
    )
    computed_payload = dict(val_result["computed_values"])
    if val_result["skipped_fields"]:
        computed_payload["skipped_fields"] = val_result["skipped_fields"]

    if status == "draft":
        started_at = now
        submitted_at = None
        final_completion_seconds = None
    else:
        final_completion_seconds = completion_seconds
        submitted_at = now
        started_at = now - timedelta(seconds=completion_seconds) if completion_seconds is not None else None

    sub = ElectronicFormSubmission(
        tenant=tenant,
        form=form_obj,
        submission_channel=channel,
        form_version_snapshot=form_obj.version_number,
        schema_snapshot_json=form_obj.field_list,
        status=status,
        response_data_json=response_data,
        computed_values_json=computed_payload,
        validation_status=val_result["validation_status"],
        validation_errors_json=val_result["errors"],
        started_at=started_at,
        submitted_at=submitted_at,
        completion_seconds=final_completion_seconds,
        total_visible_fields=val_result["total_visible_fields"],
        answered_fields_count=val_result["answered_fields_count"],
        field_completion_pct=val_result["field_completion_pct"],
        submitter_user=submitter_user,
        submitter_name=submitter_name,
        submitter_email=submitter_email,
        consent_captured=consent_captured,
        consent_timestamp=now if consent_captured else None,
    )
    if status != "draft":
        sub.submission_hash = sub.compute_submission_hash()
    raw_token = None
    if issue_resume:
        raw_token = sub.issue_resume_token()
        sub._raw_resume_token = raw_token
    sub.full_clean()
    sub.save()
    return (sub, raw_token) if issue_resume else sub


@pytest.fixture
def electronic_forms_vendor_form(db, tenant_a, admin_user):
    """Published tenant_a ElectronicForm with conditional tax_exempt -> exemption_note and calculated buffer_estimate."""
    from django.utils import timezone

    from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm

    obj = ElectronicForm(
        tenant=tenant_a,
        title="Vendor Onboarding Form",
        slug="vendor-onboarding-form",
        description="Supplier intake form with conditional tax exemption note and buffer estimate.",
        category="vendor",
        status="published",
        version_number=1,
        published_at=timezone.now(),
        schema_json=[
            {"key": "vendor_name", "label": "Vendor Name", "type": "short_text", "page": 1, "order": 10, "required": True},
            {"key": "contact_email", "label": "Contact Email", "type": "email", "page": 1, "order": 20, "required": True},
            {
                "key": "estimated_spend",
                "label": "Estimated Spend",
                "type": "decimal",
                "page": 1,
                "order": 30,
                "required": False,
                "validation": {"min": 0},
            },
            {
                "key": "buffer_estimate",
                "label": "Buffer Estimate",
                "type": "calculated",
                "page": 1,
                "order": 40,
                "required": False,
                "formula": "round(estimated_spend * 1.15, 2)",
            },
            {"key": "tax_exempt", "label": "Tax Exempt", "type": "checkbox", "page": 1, "order": 50, "required": False},
            {"key": "exemption_note", "label": "Exemption Note", "type": "long_text", "page": 1, "order": 60, "required": False},
        ],
        logic_rules_json=[
            {
                "logic": "all_and",
                "conditions": [{"field": "tax_exempt", "operator": "eq", "value": True}],
                "action": "show",
                "target_field": "exemption_note",
            },
            {
                "logic": "all_and",
                "conditions": [{"field": "tax_exempt", "operator": "eq", "value": True}],
                "action": "require",
                "target_field": "exemption_note",
            },
        ],
        theme_config_json={
            "layout_mode": "single_page",
            "show_progress_bar": True,
            "confirmation_message": "Thank you for your vendor submission.",
        },
        allow_web_intake=True,
        allow_mobile_intake=True,
        allow_kiosk_mode=False,
        allow_anonymous_public=True,
        allow_save_and_resume=True,
        owner=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def electronic_forms_kiosk_form(db, tenant_a, admin_user):
    """Published tenant_a kiosk ElectronicForm (authenticated only, offline cache flag set)."""
    from django.utils import timezone

    from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm

    obj = ElectronicForm(
        tenant=tenant_a,
        title="Lobby Kiosk Check-In",
        slug="lobby-kiosk-check-in",
        description="Authenticated kiosk intake station form.",
        category="intake",
        status="published",
        version_number=1,
        published_at=timezone.now(),
        schema_json=[
            {"key": "visitor_name", "label": "Visitor Name", "type": "short_text", "page": 1, "order": 10, "required": True},
            {"key": "host_name", "label": "Host Name", "type": "short_text", "page": 1, "order": 20, "required": False},
        ],
        allow_web_intake=True,
        allow_mobile_intake=True,
        allow_kiosk_mode=True,
        allow_anonymous_public=False,
        allow_offline_cache=True,
        kiosk_auto_reset_seconds=15,
        kiosk_idle_timeout_seconds=120,
        owner=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def electronic_forms_protected_form(db, tenant_a, admin_user):
    """Published tenant_a anonymous ElectronicForm gated by consent and passcode."""
    from django.utils import timezone

    from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm

    obj = ElectronicForm(
        tenant=tenant_a,
        title="Protected Compliance Intake",
        slug="protected-compliance-intake",
        description="Consent-required and passcode-gated compliance attestation form.",
        category="compliance",
        status="published",
        version_number=1,
        published_at=timezone.now(),
        schema_json=[
            {"key": "full_name", "label": "Full Name", "type": "short_text", "page": 1, "order": 10, "required": True},
            {"key": "attestation_email", "label": "Attestation Email", "type": "email", "page": 1, "order": 20, "required": True},
        ],
        allow_web_intake=True,
        allow_mobile_intake=True,
        allow_anonymous_public=True,
        consent_required=True,
        owner=admin_user,
    )
    obj.set_passcode(ELECTRONIC_FORMS_PASSCODE)
    obj._raw_passcode = ELECTRONIC_FORMS_PASSCODE
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def electronic_forms_ownerless_form(db, tenant_a):
    """Published tenant_a anonymous ElectronicForm with owner=None (C1 regression fixture)."""
    from django.utils import timezone

    from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm

    obj = ElectronicForm(
        tenant=tenant_a,
        title="Ownerless Public Intake",
        slug="ownerless-public-intake",
        description="Anonymous form without an owner for C1 artifact generation guard tests.",
        category="intake",
        status="published",
        version_number=1,
        published_at=timezone.now(),
        schema_json=[
            {"key": "subject", "label": "Subject", "type": "short_text", "page": 1, "order": 10, "required": True},
        ],
        allow_web_intake=True,
        allow_anonymous_public=True,
        owner=None,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def electronic_forms_other_tenant_form(db, tenant_b, admin_b):
    """Published tenant_b ElectronicForm for cross-tenant IDOR tests."""
    from django.utils import timezone

    from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm

    obj = ElectronicForm(
        tenant=tenant_b,
        title="Globex Vendor Intake",
        slug="globex-vendor-intake",
        description="Isolated Tenant B form for cross-tenant IDOR testing.",
        category="vendor",
        status="published",
        version_number=1,
        published_at=timezone.now(),
        schema_json=[
            {"key": "vendor_name", "label": "Vendor Name", "type": "short_text", "page": 1, "order": 10, "required": True},
        ],
        allow_web_intake=True,
        allow_anonymous_public=True,
        owner=admin_b,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def electronic_forms_workflow_step(db, tenant_a, admin_user, electronic_forms_vendor_form):
    """Active tenant_a approval FormWorkflowStep (order 10, SLA 24h) on electronic_forms_vendor_form."""
    from apps.documents.models.ElectronicForms.FormWorkflowSteps import FormWorkflowStep

    obj = FormWorkflowStep(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        step_order=10,
        name="Procurement Review",
        description="Primary procurement gate for vendor onboarding submissions.",
        step_type="approval",
        assignment_mode="specific_user",
        assignee_user=admin_user,
        on_approve_action="complete",
        on_reject_action="reject_final",
        sla_hours=24,
        is_required=True,
        is_active=True,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def electronic_forms_doc_rule(db, tenant_a, electronic_forms_vendor_form):
    """Active tenant_a manual HTML create_draft FormDocumentRule on electronic_forms_vendor_form."""
    from apps.documents.models.ElectronicForms.FormDocumentRules import FormDocumentRule

    obj = FormDocumentRule(
        tenant=tenant_a,
        form=electronic_forms_vendor_form,
        name="Vendor Summary Draft Rule",
        is_active=True,
        priority=100,
        trigger_event="manual",
        output_mode="create_draft",
        output_format="html",
        title_pattern="Vendor Summary - {{vendor_name}} ({{submission_number}})",
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def electronic_forms_submission(db, tenant_a, electronic_forms_vendor_form):
    """Submitted tenant_a ElectronicFormSubmission with valid payload and completion_seconds=120."""
    return _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={
            "vendor_name": "Northwind Supplies",
            "contact_email": "ops@northwind.example",
            "estimated_spend": "1000.00",
            "tax_exempt": False,
        },
        channel="web",
        submitter_user=None,
        submitter_name="Northwind Ops",
        submitter_email="ops@northwind.example",
        completion_seconds=120,
    )


@pytest.fixture
def electronic_forms_draft_submission(db, tenant_a, electronic_forms_vendor_form):
    """Draft tenant_a ElectronicFormSubmission returning (submission, raw_resume_token)."""
    return _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="draft",
        response_data={
            "vendor_name": "Draft Vendor Co",
            "tax_exempt": False,
        },
        channel="web",
        submitter_user=None,
        submitter_name="Draft Submitter",
        submitter_email="draft@vendor.example",
        issue_resume=True,
    )


@pytest.fixture
def electronic_forms_other_tenant_submission(db, tenant_b, admin_b, electronic_forms_other_tenant_form):
    """Submitted tenant_b ElectronicFormSubmission for cross-tenant IDOR tests."""
    return _electronic_forms_build_submission(
        tenant=tenant_b,
        form_obj=electronic_forms_other_tenant_form,
        status="submitted",
        response_data={"vendor_name": "Globex Secret Vendor"},
        channel="web",
        submitter_user=admin_b,
        submitter_name="Globex Admin",
        submitter_email="admin@globex.com",
        completion_seconds=60,
    )


# ===== 13.16 Contract Lifecycle Management (CLM) =====

CLM_MODEL_FIELDS = {
    "ClmClause": (
        "id",
        "tenant",
        "created_at",
        "updated_at",
        "number",
        "code",
        "title",
        "category",
        "jurisdiction",
        "governing_law",
        "applicable_contract_types",
        "preferred_text",
        "fallback_tier_1_text",
        "fallback_tier_2_text",
        "walk_away_position",
        "guidance_notes",
        "risk_level",
        "deviation_triggers",
        "version",
        "status",
        "is_pre_approved",
        "is_mandatory",
        "is_locked",
        "effective_from",
        "superseded_at",
        "usage_count",
        "parent_clause",
        "template_section",
        "owner",
        "approved_by",
        "escalation_role",
    ),
    "ClmContract": (
        "id",
        "tenant",
        "created_at",
        "updated_at",
        "number",
        "title",
        "contract_type",
        "direction",
        "lifecycle_stage",
        "execution_method",
        "external_envelope_id",
        "external_envelope_status",
        "external_signing_url",
        "governing_law",
        "jurisdiction",
        "total_contract_value",
        "annual_contract_value",
        "effective_date",
        "expiration_date",
        "term_type",
        "auto_renew",
        "renewal_term_months",
        "renewal_notice_days",
        "notice_deadline",
        "risk_score",
        "risk_tier",
        "selected_clauses_json",
        "assembly_notes",
        "termination_reason",
        "source_module",
        "source_ref_number",
        "submitted_for_review_at",
        "negotiation_started_at",
        "approved_at",
        "sent_for_signature_at",
        "executed_at",
        "terminated_at",
        "parent_contract",
        "document",
        "active_version",
        "template",
        "draft",
        "intake_submission",
        "approval_workflow",
        "esign_connector",
        "certificate_document",
        "counterparty",
        "org_unit",
        "owner",
        "legal_counsel",
        "currency",
        "payment_term",
    ),
    "ClmNegotiationRound": (
        "id",
        "tenant",
        "created_at",
        "updated_at",
        "number",
        "contract",
        "clause",
        "round_number",
        "party_turn",
        "title",
        "counterparty_party",
        "counterparty_contact_name",
        "counterparty_contact_email",
        "playbook_position_used",
        "deviation_risk",
        "baseline_text",
        "proposed_text",
        "diff_summary",
        "change_rationale",
        "status",
        "opened_at",
        "responded_at",
        "turnaround_hours",
        "decision_notes",
        "submitted_by",
        "decided_by",
        "base_version",
        "revised_version",
        "share",
        "approval_workflow",
        "review_comment",
    ),
    "ClmObligation": (
        "id",
        "tenant",
        "created_at",
        "updated_at",
        "number",
        "contract",
        "clause",
        "title",
        "description",
        "obligation_type",
        "responsible_party",
        "frequency",
        "due_date",
        "next_review_date",
        "notice_lead_days",
        "alert_trigger_date",
        "sla_metric_target",
        "sla_actual_value",
        "financial_exposure",
        "risk_level",
        "status",
        "completed_at",
        "recurrence_count",
        "evidence_notes",
        "notes",
        "owner",
        "owner_role",
        "org_unit",
        "currency",
        "completed_by",
        "evidence_document",
        "task",
    ),
}

CLM_FORM_FIELDS = {
    "ClmClauseForm": (
        "code",
        "title",
        "category",
        "jurisdiction",
        "governing_law",
        "applicable_contract_types",
        "preferred_text",
        "fallback_tier_1_text",
        "fallback_tier_2_text",
        "walk_away_position",
        "guidance_notes",
        "risk_level",
        "deviation_triggers",
        "version",
        "is_pre_approved",
        "is_mandatory",
        "effective_from",
        "parent_clause",
        "template_section",
        "escalation_role",
    ),
    "ClmContractForm": (
        "title",
        "contract_type",
        "direction",
        "execution_method",
        "external_envelope_id",
        "external_signing_url",
        "governing_law",
        "jurisdiction",
        "total_contract_value",
        "annual_contract_value",
        "effective_date",
        "expiration_date",
        "term_type",
        "auto_renew",
        "renewal_term_months",
        "renewal_notice_days",
        "assembly_notes",
        "source_module",
        "source_ref_number",
        "parent_contract",
        "document",
        "active_version",
        "template",
        "draft",
        "intake_submission",
        "approval_workflow",
        "esign_connector",
        "certificate_document",
        "counterparty",
        "org_unit",
        "legal_counsel",
        "currency",
        "payment_term",
    ),
    "ClmContractEnvelopeForm": (
        "execution_method",
        "esign_connector",
        "external_envelope_id",
        "external_envelope_status",
        "external_signing_url",
        "certificate_document",
    ),
    "ClmNegotiationRoundForm": (
        "contract",
        "clause",
        "party_turn",
        "title",
        "counterparty_party",
        "counterparty_contact_name",
        "counterparty_contact_email",
        "playbook_position_used",
        "deviation_risk",
        "baseline_text",
        "proposed_text",
        "change_rationale",
        "base_version",
        "revised_version",
        "share",
        "approval_workflow",
        "review_comment",
    ),
    "ClmObligationForm": (
        "contract",
        "clause",
        "title",
        "description",
        "obligation_type",
        "responsible_party",
        "frequency",
        "due_date",
        "next_review_date",
        "notice_lead_days",
        "sla_metric_target",
        "sla_actual_value",
        "financial_exposure",
        "currency",
        "risk_level",
        "owner",
        "owner_role",
        "org_unit",
        "evidence_document",
        "evidence_notes",
        "task",
        "notes",
    ),
}

CLM_URL_NAMES = (
    # ClmClause (6)
    "clm_clause_list",
    "clm_clause_create",
    "clm_clause_detail",
    "clm_clause_edit",
    "clm_clause_delete",
    "clm_clause_transition",
    # ClmContract / Dashboard / Execution Queue (11)
    "clm_dashboard",
    "clm_dashboard_export",
    "clm_execution_queue",
    "clm_contract_list",
    "clm_contract_create",
    "clm_contract_detail",
    "clm_contract_edit",
    "clm_contract_delete",
    "clm_contract_assemble",
    "clm_contract_transition",
    "clm_contract_update_envelope",
    # ClmNegotiationRound (6)
    "clm_negotiation_round_list",
    "clm_negotiation_round_create",
    "clm_negotiation_round_detail",
    "clm_negotiation_round_edit",
    "clm_negotiation_round_delete",
    "clm_negotiation_round_decision",
    # ClmObligation (6)
    "clm_obligation_list",
    "clm_obligation_create",
    "clm_obligation_detail",
    "clm_obligation_edit",
    "clm_obligation_delete",
    "clm_obligation_transition",
)


def _clm_create_party(tenant, name: str, tax_id: str = ""):
    from apps.core.models import Party

    obj, _ = Party.objects.get_or_create(
        tenant=tenant,
        name=name,
        defaults={"kind": "organization", "tax_id": tax_id},
    )
    return obj


@pytest.fixture
def clm_currency_usd(db):
    """Global USD Currency fixture (shared across tenants)."""
    from apps.accounting.models import Currency

    obj, _ = Currency.objects.get_or_create(
        code="USD",
        defaults={"name": "US Dollar", "symbol": "$", "is_active": True},
    )
    return obj


@pytest.fixture
def clm_currency_eur(db):
    """Global EUR Currency fixture (shared across tenants)."""
    from apps.accounting.models import Currency

    obj, _ = Currency.objects.get_or_create(
        code="EUR",
        defaults={"name": "Euro", "symbol": "€", "is_active": True},
    )
    return obj


@pytest.fixture
def clm_payment_term(db, tenant_a):
    """Tenant-scoped Net 30 PaymentTerm fixture for tenant_a."""
    from apps.accounting.models import PaymentTerm

    obj, _ = PaymentTerm.objects.get_or_create(
        tenant=tenant_a,
        name="Net 30",
        defaults={"days_due": 30, "is_active": True},
    )
    return obj


@pytest.fixture
def clm_esign_connector(db, tenant_a, admin_user):
    """eSignature DocuSign DocumentExternalConnector for tenant_a."""
    obj = DocumentExternalConnector(
        tenant=tenant_a,
        name="CLM DocuSign eSignature Connector",
        connector_family="esignature",
        provider="docusign",
        auth_mode="oauth2",
        sync_direction="bidirectional",
        status="connected",
        base_url="https://docusign.example.com/restapi",
        conflict_policy="dms_wins",
        is_sandbox=True,
        owner=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_other_connector(db, tenant_a, admin_user):
    """Non-eSignature ERP SAP DocumentExternalConnector for family rejection tests."""
    obj = DocumentExternalConnector(
        tenant=tenant_a,
        name="CLM SAP ERP Connector",
        connector_family="erp",
        provider="sap",
        auth_mode="oauth2",
        sync_direction="bidirectional",
        status="connected",
        base_url="https://sap-clm.example.com/odata/v4",
        conflict_policy="dms_wins",
        is_sandbox=True,
        owner=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_party(db, tenant_a):
    """Primary tenant_a counterparty Party for CLM contracts."""
    return _clm_create_party(tenant_a, "Northwind Partner LLC", tax_id="US-12-3456789")


@pytest.fixture
def clm_globex_party(db, tenant_b):
    """Foreign tenant_b counterparty Party for cross-tenant IDOR tests."""
    return _clm_create_party(tenant_b, "Globex Vendor Inc", tax_id="US-98-7654321")


@pytest.fixture
def clm_clause(db, tenant_a, admin_user):
    """Draft unlocked tenant_a ClmClause."""
    from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause

    obj = ClmClause(
        tenant=tenant_a,
        code="CLM-CONF-01",
        title="Mutual Confidentiality Clause",
        category="confidentiality",
        jurisdiction="US-DE",
        governing_law="Delaware",
        applicable_contract_types=["msa", "nda"],
        preferred_text="Both parties shall protect Confidential Information for {{term_years}} years.",
        risk_level="low",
        status="draft",
        is_locked=False,
        owner=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_approved_clause(db, tenant_a, admin_user):
    """Approved unlocked tenant_a ClmClause with fallback tiers and deviation_triggers."""
    from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause

    obj = ClmClause(
        tenant=tenant_a,
        code="CLM-IND-01",
        title="IP Indemnification Clause",
        category="indemnification",
        jurisdiction="US-DE",
        governing_law="Delaware",
        applicable_contract_types=["msa", "sow"],
        preferred_text="Provider shall indemnify Client against third-party IP claims up to the liability cap.",
        fallback_tier_1_text="Provider shall indemnify Client against direct IP infringement claims up to 2x fees paid.",
        fallback_tier_2_text="Provider liability for IP claims is capped at 12 months of fees paid.",
        walk_away_position="No unlimited consequential or uncapped third-party indemnification.",
        guidance_notes="Escalate to legal counsel if fallback tier 2 is requested.",
        risk_level="high",
        deviation_triggers={
            "forbidden_terms": ["unlimited liability", "uncapped indemnity"],
            "required_jurisdictions": ["US-DE", "US-NY"],
            "numeric_thresholds": [
                {
                    "metric": "contract_value",
                    "operator": "gt",
                    "value": 500000,
                    "label": "High-value indemnity cap review",
                }
            ],
            "requires_escalation_on_deviation": True,
        },
        status="approved",
        is_pre_approved=True,
        is_mandatory=True,
        is_locked=False,
        owner=admin_user,
        approved_by=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_locked_clause(db, tenant_a, admin_user):
    """Approved locked tenant_a ClmClause."""
    from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause

    obj = ClmClause(
        tenant=tenant_a,
        code="CLM-LOL-LOCK",
        title="Locked Limitation of Liability Clause",
        category="limitation_of_liability",
        jurisdiction="US-NY",
        governing_law="New York",
        applicable_contract_types=["msa"],
        preferred_text="Aggregate liability shall not exceed fees paid in the preceding 12 months.",
        risk_level="critical",
        status="approved",
        is_pre_approved=True,
        is_mandatory=True,
        is_locked=True,
        owner=admin_user,
        approved_by=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_globex_clause(db, tenant_b, admin_b):
    """Foreign tenant_b approved ClmClause for cross-tenant isolation tests."""
    from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause

    obj = ClmClause(
        tenant=tenant_b,
        code="CLM-GLOBEX-01",
        title="Globex Confidentiality Clause",
        category="confidentiality",
        jurisdiction="UK",
        governing_law="England & Wales",
        preferred_text="Globex confidential clause text.",
        status="approved",
        owner=admin_b,
        approved_by=admin_b,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_document(db, tenant_a, admin_user):
    """Primary tenant_a contract Document backing CLM contract tests."""
    return Document.objects.create(
        tenant=tenant_a,
        title="CLM Master Services Agreement Document",
        document_type="contract",
        classification="confidential",
        status="draft",
        versioning_scheme="semantic",
        current_version_label="1.0.0",
        current_version_no=1,
        owner=admin_user,
        description="Primary DMS document backing CLM contract tests.",
    )


@pytest.fixture
def clm_document_version(db, tenant_a, admin_user, clm_document):
    """Official baseline DocumentVersion on clm_document with extracted_text."""
    return DocumentVersion.objects.create(
        tenant=tenant_a,
        document=clm_document,
        version_label="1.0.0",
        major_number=1,
        minor_number=0,
        patch_number=0,
        version_type="major",
        status="approved",
        is_official=True,
        change_summary="Official baseline contract text",
        extracted_text="Master Services Agreement covering uptime SLA, indemnification cap, and Delaware governing law.",
        author=admin_user,
    )


@pytest.fixture
def clm_contract(
    db,
    tenant_a,
    admin_user,
    org_unit_a,
    clm_document,
    clm_document_version,
    clm_currency_usd,
    clm_payment_term,
    clm_party,
):
    """Draft tenant_a ClmContract linked to clm_document, clm_currency_usd, and clm_party."""
    from datetime import timedelta
    from decimal import Decimal

    from django.utils import timezone

    from apps.documents.models.ContractLifecycle.ClmContracts import ClmContract

    today = timezone.localdate()
    obj = ClmContract(
        tenant=tenant_a,
        title="Northwind Master Services Agreement",
        contract_type="msa",
        direction="buy_side",
        lifecycle_stage="draft",
        execution_method="native_dms",
        governing_law="Delaware",
        jurisdiction="US-DE",
        total_contract_value=Decimal("120000.00"),
        annual_contract_value=Decimal("120000.00"),
        effective_date=today,
        expiration_date=today + timedelta(days=365),
        term_type="fixed",
        renewal_notice_days=30,
        document=clm_document,
        active_version=clm_document_version,
        counterparty=clm_party,
        org_unit=org_unit_a,
        owner=admin_user,
        legal_counsel=admin_user,
        currency=clm_currency_usd,
        payment_term=clm_payment_term,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_globex_contract(db, tenant_b, admin_b, clm_globex_party, clm_currency_usd):
    """Foreign tenant_b draft ClmContract for cross-tenant isolation and IDOR tests."""
    from datetime import timedelta
    from decimal import Decimal

    from django.utils import timezone

    from apps.documents.models.ContractLifecycle.ClmContracts import ClmContract

    today = timezone.localdate()
    obj = ClmContract(
        tenant=tenant_b,
        title="Globex Secret MSA",
        contract_type="msa",
        direction="sell_side",
        lifecycle_stage="draft",
        governing_law="England & Wales",
        jurisdiction="UK",
        total_contract_value=Decimal("250000.00"),
        effective_date=today,
        expiration_date=today + timedelta(days=180),
        counterparty=clm_globex_party,
        owner=admin_b,
        currency=clm_currency_usd,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_round(
    db,
    tenant_a,
    admin_user,
    clm_contract,
    clm_approved_clause,
    clm_party,
    clm_document_version,
):
    """Open ClmNegotiationRound on clm_contract and clm_approved_clause."""
    from apps.documents.models.ContractLifecycle.ClmNegotiationRounds import ClmNegotiationRound

    obj = ClmNegotiationRound(
        tenant=tenant_a,
        contract=clm_contract,
        clause=clm_approved_clause,
        party_turn="internal",
        title="Initial Indemnity Redline",
        counterparty_party=clm_party,
        counterparty_contact_name="Alex Rivera",
        counterparty_contact_email="alex@northwind.example",
        playbook_position_used="standard",
        deviation_risk="low",
        baseline_text="Provider shall indemnify Client against third-party IP claims up to the liability cap.",
        proposed_text="Provider shall indemnify Client against third-party IP claims up to 2x annual fees.",
        change_rationale="Counterparty requested 2x cap adjustment.",
        status="open",
        submitted_by=admin_user,
        base_version=clm_document_version,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_obligation(
    db,
    tenant_a,
    admin_user,
    clm_contract,
    clm_approved_clause,
    clm_currency_usd,
):
    """Pending ClmObligation on clm_contract."""
    from datetime import timedelta
    from decimal import Decimal

    from django.utils import timezone

    from apps.documents.models.ContractLifecycle.ClmObligations import ClmObligation

    obj = ClmObligation(
        tenant=tenant_a,
        contract=clm_contract,
        clause=clm_approved_clause,
        title="Annual SOC2 Audit Report Delivery",
        obligation_type="audit_report",
        responsible_party="counterparty",
        frequency="annual",
        due_date=timezone.localdate() + timedelta(days=45),
        notice_lead_days=15,
        financial_exposure=Decimal("10000.00"),
        currency=clm_currency_usd,
        risk_level="medium",
        status="pending",
        owner=admin_user,
    )
    obj.full_clean()
    obj.save()
    return obj


@pytest.fixture
def clm_staff_client(member_client):
    """Logged-in non-admin tenant_a staff client (reuses root member_client)."""
    return member_client


@pytest.fixture
def clm_superuser_client(db):
    """Logged-in superuser client with tenant=None."""
    from django.test import Client

    from apps.accounts.models import User

    superuser = User.objects.create_superuser(
        email="clm_superadmin@naverp.example",
        username="clm_superadmin",
        password="TestPass123!",
        tenant=None,
    )
    client = Client()
    client.force_login(superuser)
    return client
