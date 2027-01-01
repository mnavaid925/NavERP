from django.contrib import admin

from apps.documents.models.ApprovalWorkflow.DocumentApprovalRequests import (
    DocumentApprovalRequest,
)
from apps.documents.models.ApprovalWorkflow.DocumentApprovalWorkflows import (
    DocumentApprovalWorkflow,
)
from apps.documents.models.ApprovalWorkflow.DocumentReviewComments import (
    DocumentReviewComment,
)
from apps.documents.models.ApprovalWorkflow.DocumentSignatures import DocumentSignature
from apps.documents.models.AuditReporting.AuditReportDefinitions import AuditReportDefinition
from apps.documents.models.AuditReporting.ChainOfCustodyExports import ChainOfCustodyExport
from apps.documents.models.AuditReporting.DocumentAuditTrails import DocumentAuditTrail
from apps.documents.models.AuditReporting.DocumentSecurityAlerts import DocumentSecurityAlert
from apps.documents.models.CollaborationSharing.CoauthorSessions import CoauthorSession
from apps.documents.models.CollaborationSharing.DocumentActivities import DocumentActivity
from apps.documents.models.CollaborationSharing.DocumentShares import DocumentShare
from apps.documents.models.CollaborationSharing.DocumentTasks import DocumentTask
from apps.documents.models.DocumentAuthoring.DocumentDrafts import DocumentDraft
from apps.documents.models.DocumentAuthoring.DocumentTemplates import DocumentTemplate
from apps.documents.models.DocumentAuthoring.DraftCollaborations import DraftCollaboration
from apps.documents.models.DocumentAuthoring.TemplateSections import TemplateSection
from apps.documents.models.MetadataIndexing.DocumentMetadataValues import DocumentMetadataValue
from apps.documents.models.MetadataIndexing.DocumentOcrJobs import DocumentOcrJob
from apps.documents.models.MetadataIndexing.MetadataSchemas import MetadataSchema
from apps.documents.models.MetadataIndexing.TaxonomyTerms import TaxonomyTerm
from apps.documents.models.RecordsManagement.DestructionCertificates import DestructionCertificate
from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold
from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration
from apps.documents.models.RecordsManagement.RetentionSchedules import RetentionSchedule
from apps.documents.models.SearchDiscovery.DocumentSavedSearches import DocumentSavedSearch
from apps.documents.models.SearchDiscovery.DocumentSearchAlerts import DocumentSearchAlert
from apps.documents.models.SearchDiscovery.DocumentSearchQueryLogs import DocumentSearchQueryLog
from apps.documents.models.SearchDiscovery.DocumentSearchSynonyms import DocumentSearchSynonym
from apps.documents.models.SecurityAccessControl.DlpIncidents import DlpIncident
from apps.documents.models.SecurityAccessControl.DlpPolicies import DlpPolicy
from apps.documents.models.SecurityAccessControl.DocumentAccessPermissions import (
    DocumentAccessPermission,
)
from apps.documents.models.SecurityAccessControl.DocumentDrmPolicies import (
    DocumentDrmPolicy,
)
from apps.documents.models.SecurityAccessControl.WatermarkPolicies import WatermarkPolicy
from apps.documents.models.StorageRepository.DocumentBatchImports import DocumentBatchImport
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder
from apps.documents.models.StorageRepository.DocumentRelationships import DocumentRelationship
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.models.VersionControl.DocumentBranches import DocumentBranch
from apps.documents.models.VersionControl.DocumentLocks import DocumentLock
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
from apps.documents.models.WorkflowAutomation.DocumentProcessDefinitions import (
    DocumentProcessDefinition,
)
from apps.documents.models.WorkflowAutomation.DocumentProcessInstances import (
    DocumentProcessInstance,
)
from apps.documents.models.WorkflowAutomation.DocumentRoutingRules import DocumentRoutingRule
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnector,
)
from apps.documents.models.IntegrationEcosystem.ExternalRecordLinks import (
    ExternalRecordLink,
)
from apps.documents.models.IntegrationEcosystem.DocumentSyncJobs import DocumentSyncJob
from apps.documents.models.IntegrationEcosystem.DocumentApiApps import DocumentApiApp
from apps.documents.models.MobileDocumentAccess.MobileApprovalActions import (
    MobileApprovalAction,
)
from apps.documents.models.MobileDocumentAccess.MobileCaptureJobs import MobileCaptureJob
from apps.documents.models.MobileDocumentAccess.MobileDevices import MobileDevice
from apps.documents.models.MobileDocumentAccess.MobileNotifications import MobileNotification
from apps.documents.models.WorkflowAutomation.DocumentWebhookTriggers import (
    DocumentWebhookTrigger,
)
from apps.documents.models.ElectronicForms import (
    ElectronicForm,
    ElectronicFormSubmission,
    FormDocumentRule,
    FormWorkflowStep,
)
from apps.documents.models.ArchivalPreservation import (
    ArchivalPackage,
    ArchivePolicy,
    ArchiveRetrievalRequest,
    FormatMigrationJob,
)
from apps.documents.models.ContractLifecycle import (
    ClmClause,
    ClmContract,
    ClmNegotiationRound,
    ClmObligation,
)


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "document_type", "classification", "status", "current_version_label", "is_locked", "owner", "tenant")
    list_filter = ("document_type", "classification", "status", "is_locked", "tenant")
    search_fields = ("number", "title", "description", "tags")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentVersion)
class DocumentVersionAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "version_label", "version_type", "is_official", "status", "author", "tenant")
    list_filter = ("version_type", "is_official", "status", "tenant")
    search_fields = ("number", "version_label", "change_summary", "file_name", "document__title")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentLock)
class DocumentLockAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "locked_by", "lock_type", "status", "checked_out_at", "expires_at", "tenant")
    list_filter = ("lock_type", "status", "tenant")
    search_fields = ("number", "checkout_note", "document__title", "locked_by__username")
    readonly_fields = ("number", "checked_out_at", "unlocked_at")


@admin.register(DocumentBranch)
class DocumentBranchAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "document", "branch_type", "status", "created_by", "created_at", "tenant")
    list_filter = ("branch_type", "status", "tenant")
    search_fields = ("number", "name", "description", "document__title")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentTemplate)
class DocumentTemplateAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "template_type", "is_active", "is_locked", "tenant")
    list_filter = ("template_type", "is_active", "is_locked", "tenant")
    search_fields = ("number", "name", "category")


@admin.register(TemplateSection)
class TemplateSectionAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "template", "section_type", "order", "is_locked", "is_mandatory", "tenant")
    list_filter = ("section_type", "is_locked", "is_mandatory", "tenant")
    search_fields = ("number", "title")


@admin.register(DocumentDraft)
class DocumentDraftAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "template", "status", "author", "tenant")
    list_filter = ("status", "tenant")
    search_fields = ("number", "title")


@admin.register(DraftCollaboration)
class DraftCollaborationAdmin(admin.ModelAdmin):
    list_display = ("number", "draft", "entry_type", "status", "author", "tenant")
    list_filter = ("entry_type", "status", "tenant")
    search_fields = ("number", "comment_text", "draft__title", "draft__number")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentApprovalWorkflow)
class DocumentApprovalWorkflowAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "document", "workflow_type", "status", "urgency", "current_stage", "total_stages", "initiator", "tenant")
    list_filter = ("workflow_type", "status", "urgency", "tenant")
    search_fields = ("number", "title", "document__title", "initiator__username")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentApprovalRequest)
class DocumentApprovalRequestAdmin(admin.ModelAdmin):
    list_display = ("number", "workflow", "stage_number", "stage_name", "stage_type", "approver", "status", "due_date", "tenant")
    list_filter = ("stage_type", "status", "is_escalated", "tenant")
    search_fields = ("number", "workflow__title", "approver__username", "decision_comments")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentSignature)
class DocumentSignatureAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "signer_name", "signature_type", "signature_meaning", "is_valid", "signed_at", "tenant")
    list_filter = ("signature_type", "signature_meaning", "is_valid", "tenant")
    search_fields = ("number", "signer_name", "signature_token", "document__title", "document_checksum")
    readonly_fields = ("number", "signature_token", "signed_at", "created_at", "updated_at")


@admin.register(DocumentReviewComment)
class DocumentReviewCommentAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "page_number", "annotation_type", "status", "is_blocking", "author", "tenant")
    list_filter = ("annotation_type", "status", "is_blocking", "tenant")
    search_fields = ("number", "content", "selected_text", "document__title", "author__username")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentFolder)
class DocumentFolderAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "path", "parent", "department", "default_classification", "is_virtual", "is_active", "tenant")
    list_filter = ("default_classification", "is_virtual", "is_active", "tenant")
    search_fields = ("number", "name", "path", "slug")
    readonly_fields = ("number", "path", "created_at", "updated_at")


@admin.register(StorageVolume)
class StorageVolumeAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "code", "backend_type", "tier", "utilized_percentage", "is_default", "is_active", "tenant")
    list_filter = ("backend_type", "tier", "is_default", "is_active", "tenant")
    search_fields = ("number", "name", "code", "base_path")
    readonly_fields = ("number", "utilized_percentage", "created_at", "updated_at")


@admin.register(DocumentRelationship)
class DocumentRelationshipAdmin(admin.ModelAdmin):
    list_display = ("number", "source_document", "relationship_type", "target_document", "dependency_level", "is_bidirectional", "tenant")
    list_filter = ("relationship_type", "dependency_level", "is_bidirectional", "tenant")
    search_fields = ("number", "source_document__title", "target_document__title", "description")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentBatchImport)
class DocumentBatchImportAdmin(admin.ModelAdmin):
    list_display = ("number", "batch_name", "source_type", "target_folder", "storage_volume", "status", "processed_files_count", "tenant")
    list_filter = ("source_type", "status", "tenant")
    search_fields = ("number", "batch_name", "log_summary")
    readonly_fields = ("number", "total_files_detected", "processed_files_count", "success_files_count", "failed_files_count", "started_at", "completed_at", "created_at", "updated_at")


@admin.register(MetadataSchema)
class MetadataSchemaAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "code", "target_type", "inheritance_mode", "is_required", "is_active", "tenant")
    list_filter = ("target_type", "inheritance_mode", "is_required", "is_active", "tenant")
    search_fields = ("number", "name", "code", "description")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentMetadataValue)
class DocumentMetadataValueAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "field_name", "data_type", "source", "validation_status", "is_overridden", "tenant")
    list_filter = ("data_type", "source", "validation_status", "is_overridden", "tenant")
    search_fields = ("number", "field_name", "field_label", "value_text", "document__title")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(TaxonomyTerm)
class TaxonomyTermAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "term_code", "category", "parent", "is_governed", "usage_count", "is_active", "tenant")
    list_filter = ("category", "is_governed", "is_active", "tenant")
    search_fields = ("number", "name", "term_code", "synonyms_json", "external_code")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentOcrJob)
class DocumentOcrJobAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "status", "ocr_engine", "confidence_score", "page_count", "applied_to_document", "tenant")
    list_filter = ("status", "ocr_engine", "applied_to_document", "tenant")
    search_fields = ("number", "document__title", "extracted_full_text", "suggested_category")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentSavedSearch)
class DocumentSavedSearchAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "owner", "visibility", "query_text", "sort_by", "is_pinned", "run_count", "is_active", "tenant")
    list_filter = ("visibility", "is_pinned", "is_active", "tenant")
    list_select_related = ("owner", "tenant")
    search_fields = ("number", "name", "description", "query_text", "owner__username")
    readonly_fields = ("number", "run_count", "last_run_at", "total_results_last_run", "created_at", "updated_at")


@admin.register(DocumentSearchAlert)
class DocumentSearchAlertAdmin(admin.ModelAdmin):
    list_display = ("number", "saved_search", "subscriber", "frequency", "delivery_channel", "status", "new_matches_count", "is_active", "tenant")
    list_filter = ("frequency", "delivery_channel", "status", "is_active", "tenant")
    list_select_related = ("saved_search", "subscriber", "tenant")
    search_fields = ("number", "saved_search__name", "subscriber__username", "notes")
    readonly_fields = ("number", "last_notified_at", "last_checked_at", "new_matches_count", "created_at", "updated_at")


@admin.register(DocumentSearchSynonym)
class DocumentSearchSynonymAdmin(admin.ModelAdmin):
    list_display = ("number", "term", "category", "is_bidirectional", "hit_count", "is_active", "tenant")
    list_filter = ("category", "is_bidirectional", "is_active", "tenant")
    list_select_related = ("created_by", "tenant")
    search_fields = ("number", "term", "synonyms")
    readonly_fields = ("number", "hit_count", "created_at", "updated_at")


@admin.register(DocumentSearchQueryLog)
class DocumentSearchQueryLogAdmin(admin.ModelAdmin):
    list_display = ("number", "query_text", "user", "search_source", "results_count", "is_zero_result", "execution_time_ms", "created_at", "tenant")
    list_filter = ("search_source", "is_zero_result", "tenant")
    list_select_related = ("user", "tenant")
    search_fields = ("number", "query_text", "user__username")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentAccessPermission)
class DocumentAccessPermissionAdmin(admin.ModelAdmin):
    list_display = ("number", "grantee_type", "permission_level", "document", "folder", "user", "is_active", "access_count", "tenant")
    list_filter = ("grantee_type", "permission_level", "is_active", "tenant")
    list_select_related = ("document", "folder", "user", "tenant")
    search_fields = ("number", "role_name", "notes", "user__username", "document__title")
    readonly_fields = ("number", "access_count", "last_accessed_at", "created_at", "updated_at")


@admin.register(WatermarkPolicy)
class WatermarkPolicyAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "classification", "position", "opacity_percent", "priority", "is_active", "tenant")
    list_filter = ("classification", "position", "is_active", "tenant")
    search_fields = ("number", "name", "watermark_text")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentDrmPolicy)
class DocumentDrmPolicyAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "classification", "allow_download", "allow_print", "is_revoked", "is_active", "tenant")
    list_filter = ("classification", "allow_download", "allow_print", "is_revoked", "is_active", "tenant")
    search_fields = ("number", "name", "description")
    readonly_fields = ("number", "revoked_at", "created_at", "updated_at")


@admin.register(DlpPolicy)
class DlpPolicyAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "rule_type", "built_in_pattern", "action", "severity", "incident_count", "is_active", "tenant")
    list_filter = ("rule_type", "severity", "action", "is_active", "tenant")
    search_fields = ("number", "name", "description", "custom_regex")
    readonly_fields = ("number", "incident_count", "last_triggered_at", "created_at", "updated_at")


@admin.register(DlpIncident)
class DlpIncidentAdmin(admin.ModelAdmin):
    list_display = ("number", "policy", "document", "triggered_by", "severity", "action_taken", "resolution_status", "created_at", "tenant")
    list_filter = ("severity", "action_taken", "resolution_status", "tenant")
    list_select_related = ("policy", "document", "triggered_by", "tenant")
    search_fields = ("number", "snippet_redacted", "resolution_notes", "policy__name", "document__title")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(DocumentShare)
class DocumentShareAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "share_type", "access_level", "shared_by", "shared_with_user", "shared_with_email", "access_count", "expires_at", "is_active", "tenant")
    list_filter = ("share_type", "access_level", "is_active", "tenant")
    search_fields = ("number", "share_token", "shared_with_email", "document__title")
    readonly_fields = ("number", "share_token", "password_hash", "access_count", "last_accessed_at", "revoked_at", "created_at", "updated_at")


@admin.register(CoauthorSession)
class CoauthorSessionAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "user", "guest_name", "color_code", "status", "is_editing", "current_section", "last_heartbeat", "tenant")
    list_filter = ("status", "is_editing", "tenant")
    search_fields = ("number", "session_token", "guest_name", "current_section", "document__title")
    readonly_fields = ("number", "session_token", "joined_at", "last_heartbeat", "disconnected_at", "created_at", "updated_at")


@admin.register(DocumentTask)
class DocumentTaskAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "document", "task_type", "priority", "status", "assigned_to", "assigned_org_unit", "due_date", "tenant")
    list_filter = ("task_type", "priority", "status", "tenant")
    search_fields = ("number", "title", "description", "document__title")
    readonly_fields = ("number", "completed_at", "created_at", "updated_at")


@admin.register(DocumentActivity)
class DocumentActivityAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "actor", "guest_name", "target_user", "action_type", "is_read", "created_at", "tenant")
    list_filter = ("action_type", "is_read", "notification_channel", "tenant")
    search_fields = ("number", "summary", "document__title")
    readonly_fields = ("number", "read_at", "created_at", "updated_at")


@admin.register(RetentionSchedule)
class RetentionScheduleAdmin(admin.ModelAdmin):
    list_display = ("number", "code", "name", "compliance_framework", "retention_mode", "is_permanent", "is_active", "department", "tenant")
    list_filter = ("compliance_framework", "retention_mode", "is_permanent", "is_active", "tenant")
    search_fields = ("number", "code", "name", "legal_citation", "description")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(RecordDeclaration)
class RecordDeclarationAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "retention_schedule", "record_status", "is_vital_record", "is_locked", "cutoff_date", "disposition_due_date", "tenant")
    list_filter = ("record_status", "is_vital_record", "is_locked", "declaration_mode", "tenant")
    search_fields = ("number", "document__title", "document__number", "retention_schedule__code", "version_hash_snapshot")
    readonly_fields = ("number", "declaration_date", "cutoff_triggered_at", "version_hash_snapshot", "created_at", "updated_at")


@admin.register(DocumentLegalHold)
class DocumentLegalHoldAdmin(admin.ModelAdmin):
    list_display = ("number", "matter_name", "matter_number", "document", "hold_reason", "custodian", "is_active", "placed_at", "tenant")
    list_filter = ("hold_reason", "is_active", "custodian_notified", "tenant")
    search_fields = ("number", "matter_name", "matter_number", "document__title", "description")
    readonly_fields = ("number", "placed_at", "released_at", "custodian_acknowledged_at", "created_at", "updated_at")


@admin.register(DestructionCertificate)
class DestructionCertificateAdmin(admin.ModelAdmin):
    list_display = ("number", "document_title_snapshot", "disposition_type", "destruction_method", "status", "legal_hold_verified_clear", "authorized_by", "executed_by", "tenant")
    list_filter = ("disposition_type", "destruction_method", "status", "legal_hold_verified_clear", "tenant")
    search_fields = ("number", "document_title_snapshot", "document_number_snapshot", "schedule_name_snapshot", "content_verification_hash")
    readonly_fields = (
        "number",
        "status",
        "authorized_by",
        "executed_by",
        "authorized_at",
        "executed_at",
        "legal_hold_verified_clear",
        "content_verification_hash",
        "hold_verification_date",
        "created_at",
        "updated_at",
    )


@admin.register(DocumentAuditTrail)
class DocumentAuditTrailAdmin(admin.ModelAdmin):
    list_display = ("number", "action_type", "document_number_snapshot", "actor_email_snapshot", "is_success", "event_timestamp", "ip_address", "tenant")
    list_filter = ("action_type", "is_success", "tenant")
    search_fields = ("number", "document_number_snapshot", "document_title_snapshot", "actor_email_snapshot", "chain_hash")
    readonly_fields = ("number", "chain_hash", "prev_hash", "event_timestamp", "created_at", "updated_at")


@admin.register(AuditReportDefinition)
class AuditReportDefinitionAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "report_type", "is_system_preset", "status", "date_range_preset", "total_runs", "tenant")
    list_filter = ("report_type", "is_system_preset", "status", "tenant")
    search_fields = ("number", "name", "description")
    readonly_fields = ("number", "total_runs", "last_run_at", "created_at", "updated_at")


@admin.register(DocumentSecurityAlert)
class DocumentSecurityAlertAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "alert_type", "severity", "risk_score", "status", "target_user", "tenant")
    list_filter = ("alert_type", "severity", "status", "tenant")
    search_fields = ("number", "title", "description", "triage_notes")
    readonly_fields = ("number", "detected_at", "resolved_at", "created_at", "updated_at")


@admin.register(ChainOfCustodyExport)
class ChainOfCustodyExportAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "regulatory_framework", "scope", "auditor_name", "is_portal_active", "expires_at", "tenant")
    list_filter = ("regulatory_framework", "scope", "is_portal_active", "tenant")
    search_fields = ("number", "title", "auditor_name", "auditor_email", "package_hash")
    readonly_fields = ("number", "access_token", "package_hash", "sealed_at", "created_at", "updated_at")


class _WorkflowAdminDeferMixin:
    defer_changelist_fields = ()

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        url_name = getattr(getattr(request, "resolver_match", None), "url_name", "") or ""
        if self.defer_changelist_fields and "change" not in url_name:
            return qs.defer(*self.defer_changelist_fields)
        return qs


# 13.11 Workflow Automation & BPM
@admin.register(DocumentProcessDefinition)
class DocumentProcessDefinitionAdmin(_WorkflowAdminDeferMixin, admin.ModelAdmin):
    list_display = (
        "number",
        "code",
        "name",
        "version_number",
        "process_category",
        "trigger_event",
        "status",
        "is_active",
        "instance_count",
        "tenant",
    )
    list_filter = ("status", "process_category", "trigger_event", "is_active", "tenant")
    list_select_related = ("tenant",)
    raw_id_fields = ("target_folder", "department", "core_workflow_ref", "owner")
    defer_changelist_fields = ("swimlanes_json", "nodes_json", "transitions_json", "description")
    search_fields = ("number", "code", "name", "description")
    readonly_fields = ("number", "instance_count", "published_at", "created_at", "updated_at")


@admin.register(DocumentRoutingRule)
class DocumentRoutingRuleAdmin(_WorkflowAdminDeferMixin, admin.ModelAdmin):
    list_display = (
        "number",
        "name",
        "rule_type",
        "trigger_event",
        "route_action",
        "priority",
        "is_active",
        "execution_count",
        "match_count",
        "tenant",
    )
    list_filter = ("rule_type", "trigger_event", "route_action", "is_active", "tenant")
    list_select_related = ("tenant",)
    raw_id_fields = (
        "process_definition",
        "core_rule_ref",
        "source_folder",
        "destination_folder",
        "route_to_org_unit",
        "route_to_role",
        "route_to_user",
        "owner",
    )
    defer_changelist_fields = (
        "conditions_json",
        "else_action_json",
        "validation_rules_json",
        "auto_populate_json",
        "description",
    )
    search_fields = ("number", "name", "description")
    readonly_fields = ("number", "execution_count", "match_count", "last_evaluated_at", "created_at", "updated_at")


@admin.register(DocumentProcessInstance)
class DocumentProcessInstanceAdmin(_WorkflowAdminDeferMixin, admin.ModelAdmin):
    list_display = (
        "number",
        "process_definition",
        "document",
        "status",
        "current_node_id",
        "is_sla_breached",
        "is_conformant",
        "started_at",
        "tenant",
    )
    list_filter = ("status", "is_sla_breached", "is_conformant", "tenant")
    list_select_related = ("tenant", "process_definition", "document")
    raw_id_fields = (
        "process_definition",
        "document",
        "version",
        "triggered_by_rule",
        "approval_workflow",
        "department",
        "initiated_by",
        "current_assignee",
    )
    defer_changelist_fields = (
        "step_trace_json",
        "context_variables_json",
        "error_message",
        "process_definition__swimlanes_json",
        "process_definition__nodes_json",
        "process_definition__transitions_json",
    )
    search_fields = ("number", "current_node_id", "current_node_label", "variant_signature")
    readonly_fields = (
        "number",
        "started_at",
        "due_at",
        "completed_at",
        "cycle_time_minutes",
        "rework_count",
        "is_sla_breached",
        "is_conformant",
        "variant_signature",
        "created_at",
        "updated_at",
    )


@admin.register(DocumentWebhookTrigger)
class DocumentWebhookTriggerAdmin(_WorkflowAdminDeferMixin, admin.ModelAdmin):
    list_display = (
        "number",
        "name",
        "direction",
        "trigger_event",
        "http_method",
        "last_status",
        "is_active",
        "fire_count",
        "failure_count",
        "tenant",
    )
    list_filter = ("direction", "trigger_event", "last_status", "is_active", "tenant")
    list_select_related = ("tenant",)
    raw_id_fields = ("process_definition", "connector_ref", "owner")
    defer_changelist_fields = (
        "custom_headers",
        "payload_template_json",
        "delivery_history_json",
        "signing_secret",
        "description",
    )
    search_fields = ("number", "name", "target_url", "signing_secret_prefix")
    exclude = ("signing_secret",)
    readonly_fields = (
        "number",
        "signing_secret_prefix",
        "last_status",
        "last_fired_at",
        "fire_count",
        "failure_count",
        "delivery_history_json",
        "created_at",
        "updated_at",
    )


@admin.register(DocumentExternalConnector)
class DocumentExternalConnectorAdmin(_WorkflowAdminDeferMixin, admin.ModelAdmin):
    list_display = ("number", "name", "connector_family", "provider", "sync_direction", "status", "is_sandbox", "tenant")
    list_filter = ("connector_family", "provider", "status", "is_sandbox", "tenant")
    list_select_related = ("tenant", "owner")
    defer_changelist_fields = ("auth_secret", "config_json")
    search_fields = ("number", "name", "base_url", "inbound_email_alias")
    exclude = ("auth_secret",)
    readonly_fields = ("number", "auth_secret_prefix", "sync_cursor_token", "last_sync_at", "last_sync_status", "created_at", "updated_at")


@admin.register(ExternalRecordLink)
class ExternalRecordLinkAdmin(_WorkflowAdminDeferMixin, admin.ModelAdmin):
    list_display = ("number", "external_system", "external_object_type", "external_record_id", "document", "sync_status", "tenant")
    list_filter = ("external_system", "external_object_type", "sync_status", "tenant")
    list_select_related = ("document", "party", "tenant")
    defer_changelist_fields = ("metadata_snapshot_json",)
    search_fields = ("number", "external_record_id", "external_record_label", "document__title")
    readonly_fields = ("number", "last_synced_at", "created_at", "updated_at")


@admin.register(DocumentSyncJob)
class DocumentSyncJobAdmin(_WorkflowAdminDeferMixin, admin.ModelAdmin):
    list_display = ("number", "connector", "job_type", "direction", "status", "items_scanned", "conflicts_detected", "tenant")
    list_filter = ("job_type", "direction", "status", "tenant")
    list_select_related = ("connector", "tenant")
    defer_changelist_fields = ("summary_json",)
    search_fields = ("number", "connector__name", "cursor_after")
    readonly_fields = ("number", "started_at", "completed_at", "created_at", "updated_at")


@admin.register(DocumentApiApp)
class DocumentApiAppAdmin(_WorkflowAdminDeferMixin, admin.ModelAdmin):
    list_display = ("number", "name", "app_type", "environment", "api_protocol", "status", "request_count_30d", "tenant")
    list_filter = ("app_type", "environment", "api_protocol", "status", "tenant")
    list_select_related = ("tenant", "owner")
    defer_changelist_fields = ("description", "cors_origins_json", "sample_payload_json")
    search_fields = ("number", "name", "allowed_scopes")
    readonly_fields = ("number", "last_request_at", "request_count_30d", "created_at", "updated_at")


@admin.register(MobileDevice)
class MobileDeviceAdmin(admin.ModelAdmin):
    list_display = ("number", "device_name", "platform", "managed_mode", "status", "owner", "last_seen_at", "tenant")
    list_filter = ("platform", "managed_mode", "status", "tenant")
    list_select_related = ("tenant", "owner")
    search_fields = ("number", "device_name", "os_version")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(MobileCaptureJob)
class MobileCaptureJobAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "source", "pages_captured", "ocr_status", "status", "device", "tenant")
    list_filter = ("source", "ocr_status", "status", "tenant")
    list_select_related = ("tenant", "device", "document", "captured_by")
    defer_changelist_fields = ("ocr_text",)
    search_fields = ("number", "title")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(MobileApprovalAction)
class MobileApprovalActionAdmin(admin.ModelAdmin):
    list_display = ("number", "approval_request", "action", "status", "biometric_verified", "signature_captured", "acted_by", "tenant")
    list_filter = ("action", "status", "biometric_verified", "tenant")
    list_select_related = ("tenant", "approval_request", "device", "acted_by")
    search_fields = ("number", "approval_request__number")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(MobileNotification)
class MobileNotificationAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "category", "priority", "status", "recipient", "due_at", "tenant")
    list_filter = ("category", "priority", "status", "tenant")
    list_select_related = ("tenant", "device", "recipient", "document")
    search_fields = ("number", "title", "message")
    readonly_fields = ("number", "created_at", "updated_at")


@admin.register(ArchivePolicy)
class ArchivePolicyAdmin(admin.ModelAdmin):
    list_display = ("number", "code", "name", "trigger_type", "default_worm_mode", "is_active", "priority", "tenant")
    list_filter = ("trigger_type", "default_worm_mode", "is_active", "tenant")
    list_select_related = ("tenant", "target_volume", "owner")
    search_fields = ("number", "code", "name")
    readonly_fields = ("number", "created_at", "updated_at")

    def get_queryset(self, request):
        return super().get_queryset(request).defer("description", "notes")


@admin.register(ArchivalPackage)
class ArchivalPackageAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "document", "package_type", "oais_status", "fixity_status", "worm_mode", "vault_lock_state", "tenant")
    list_filter = ("package_type", "oais_status", "fixity_status", "worm_mode", "vault_lock_state", "format_risk_level", "tenant")
    list_select_related = ("tenant", "document", "storage_volume", "archived_by")
    search_fields = ("number", "title", "pronom_puid", "document__number")
    readonly_fields = (
        "number",
        "last_computed_checksum",
        "fixity_status",
        "last_fixity_check_at",
        "fixity_check_count",
        "vault_locked_at",
        "vault_locked_by",
        "is_worm_locked",
        "anchor_merkle_root",
        "anchored_at",
        "audit_chain_hash_ref",
        "archived_at",
        "created_at",
        "updated_at",
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if getattr(request, "resolver_match", None) and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer(
                "anchor_proof_json",
                "premis_events_json",
                "premis_agents_json",
                "premis_rights_json",
                "bag_manifest_json",
            )
        return qs

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions


@admin.register(FormatMigrationJob)
class FormatMigrationJobAdmin(admin.ModelAdmin):
    list_display = ("number", "document", "migration_type", "target_format", "job_status", "validation_status", "tenant")
    list_filter = ("migration_type", "target_format", "job_status", "validation_status", "tenant")
    list_select_related = ("tenant", "document", "source_version", "target_version", "requested_by")
    search_fields = ("number", "document__number", "source_pronom_puid", "target_pronom_puid")
    readonly_fields = (
        "number",
        "source_checksum_snapshot",
        "target_checksum_snapshot",
        "started_at",
        "completed_at",
        "created_at",
        "updated_at",
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if getattr(request, "resolver_match", None) and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer("validation_report_json")
        return qs


@admin.register(ArchiveRetrievalRequest)
class ArchiveRetrievalRequestAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "archival_package", "request_type", "retrieval_tier", "status", "is_grant_active", "tenant")
    list_filter = ("request_type", "retrieval_tier", "status", "is_grant_active", "tenant")
    list_select_related = ("tenant", "archival_package", "document", "requested_by")
    search_fields = ("number", "title", "recipient_name", "recipient_email")
    exclude = ("passcode_hash", "access_token")
    readonly_fields = (
        "number",
        "access_token_prefix",
        "requested_at",
        "approved_at",
        "rehydrated_at",
        "ready_at",
        "re_archive_due_at",
        "cooldown_until",
        "download_count",
        "last_accessed_at",
        "revoked_at",
        "created_at",
        "updated_at",
    )

    @admin.display(description="Access Token (Prefix)")
    def access_token_prefix(self, obj):
        if not obj or not obj.access_token:
            return "—"
        return f"{obj.access_token[:8]}…"

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if getattr(request, "resolver_match", None) and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer("passcode_hash", "business_justification", "rejection_reason", "notes")
        return qs


@admin.register(ElectronicForm)
class ElectronicFormAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "category", "status", "version_number", "allow_anonymous_public", "allow_kiosk_mode", "submission_count", "tenant")
    list_filter = ("category", "status", "allow_anonymous_public", "allow_kiosk_mode", "tenant")
    list_select_related = ("tenant", "department", "owner")
    search_fields = ("number", "title", "slug")
    exclude = ("passcode_hash", "public_token")
    readonly_fields = (
        "number",
        "version_number",
        "published_at",
        "public_token_prefix",
        "view_count",
        "start_count",
        "submission_count",
        "created_at",
        "updated_at",
    )

    @admin.display(description="Public Token (Prefix)")
    def public_token_prefix(self, obj):
        if not obj or not obj.public_token:
            return "—"
        return f"{obj.public_token[:8]}…"

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.resolver_match and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer("description", "schema_json", "logic_rules_json", "theme_config_json", "passcode_hash", "public_token")
        return qs


@admin.register(ElectronicFormSubmission)
class ElectronicFormSubmissionAdmin(admin.ModelAdmin):
    list_display = ("number", "form", "submission_channel", "status", "validation_status", "submitter_name", "submitted_at", "tenant")
    list_filter = ("submission_channel", "status", "validation_status", "tenant")
    list_select_related = ("tenant", "form", "submitter_user")
    search_fields = ("number", "submitter_name", "submitter_email", "offline_client_id")
    exclude = ("resume_token_hash",)
    readonly_fields = (
        "number",
        "form_version_snapshot",
        "submission_hash",
        "started_at",
        "submitted_at",
        "completed_at",
        "completion_seconds",
        "total_visible_fields",
        "answered_fields_count",
        "field_completion_pct",
        "consent_timestamp",
        "created_at",
        "updated_at",
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.resolver_match and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer(
                "schema_snapshot_json",
                "response_data_json",
                "computed_values_json",
                "validation_errors_json",
                "step_history_json",
                "notes",
                "resume_token_hash",
            )
        return qs


@admin.register(FormDocumentRule)
class FormDocumentRuleAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "form", "trigger_event", "output_mode", "output_format", "priority", "is_active", "tenant")
    list_filter = ("trigger_event", "output_mode", "output_format", "is_active", "tenant")
    list_select_related = ("tenant", "form", "template")
    search_fields = ("number", "name", "title_pattern")
    readonly_fields = ("number", "created_at", "updated_at")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.resolver_match and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer(
                "condition_json",
                "field_mapping_json",
                "conditional_sections_json",
                "metadata_mapping_json",
                "notes",
                "template__content",
            )
        return qs


@admin.register(FormWorkflowStep)
class FormWorkflowStepAdmin(admin.ModelAdmin):
    list_display = ("number", "form", "step_order", "name", "step_type", "assignment_mode", "sla_hours", "is_active", "tenant")
    list_filter = ("step_type", "assignment_mode", "is_active", "tenant")
    list_select_related = ("tenant", "form", "assignee_user", "assignee_role", "assignee_org_unit")
    search_fields = ("number", "name", "assignee_field_key")
    readonly_fields = ("number", "created_at", "updated_at")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.resolver_match and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer("description", "condition_json")
        return qs


@admin.register(ClmClause)
class ClmClauseAdmin(admin.ModelAdmin):
    list_display = ("number", "code", "title", "category", "jurisdiction", "risk_level", "status", "is_locked", "usage_count", "tenant")
    list_filter = ("category", "risk_level", "status", "is_pre_approved", "is_mandatory", "is_locked", "tenant")
    list_select_related = ("tenant",)
    raw_id_fields = ("parent_clause", "template_section", "owner", "approved_by", "escalation_role")
    search_fields = ("number", "code", "title", "jurisdiction")
    readonly_fields = ("number", "superseded_at", "usage_count", "created_at", "updated_at")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.resolver_match and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer(
                "preferred_text",
                "fallback_tier_1_text",
                "fallback_tier_2_text",
                "walk_away_position",
                "guidance_notes",
                "deviation_triggers",
            )
        return qs


@admin.register(ClmContract)
class ClmContractAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "contract_type", "direction", "lifecycle_stage", "execution_method", "external_envelope_status", "risk_tier", "risk_score", "expiration_date", "tenant")
    list_filter = ("contract_type", "direction", "lifecycle_stage", "execution_method", "external_envelope_status", "risk_tier", "term_type", "tenant")
    list_select_related = ("tenant",)
    raw_id_fields = (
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
    )
    search_fields = ("number", "title", "external_envelope_id", "source_ref_number")
    readonly_fields = (
        "number",
        "notice_deadline",
        "risk_score",
        "risk_tier",
        "submitted_for_review_at",
        "negotiation_started_at",
        "approved_at",
        "sent_for_signature_at",
        "executed_at",
        "terminated_at",
        "created_at",
        "updated_at",
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.resolver_match and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer("selected_clauses_json", "assembly_notes", "termination_reason")
        return qs


@admin.register(ClmNegotiationRound)
class ClmNegotiationRoundAdmin(admin.ModelAdmin):
    list_display = ("number", "contract", "round_number", "title", "party_turn", "playbook_position_used", "deviation_risk", "status", "turnaround_hours", "tenant")
    list_filter = ("party_turn", "playbook_position_used", "deviation_risk", "status", "tenant")
    list_select_related = ("tenant", "contract")
    raw_id_fields = (
        "contract",
        "clause",
        "counterparty_party",
        "submitted_by",
        "decided_by",
        "base_version",
        "revised_version",
        "share",
        "approval_workflow",
        "review_comment",
    )
    search_fields = ("number", "title", "counterparty_contact_name", "counterparty_contact_email")
    readonly_fields = ("number", "round_number", "diff_summary", "opened_at", "responded_at", "turnaround_hours", "created_at", "updated_at")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.resolver_match and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer(
                "baseline_text",
                "proposed_text",
                "diff_summary",
                "change_rationale",
                "decision_notes",
                "contract__selected_clauses_json",
                "contract__assembly_notes",
                "contract__termination_reason",
            )
        return qs


@admin.register(ClmObligation)
class ClmObligationAdmin(admin.ModelAdmin):
    list_display = ("number", "contract", "title", "obligation_type", "responsible_party", "due_date", "alert_trigger_date", "risk_level", "status", "tenant")
    list_filter = ("obligation_type", "responsible_party", "frequency", "risk_level", "status", "tenant")
    list_select_related = ("tenant", "contract")
    raw_id_fields = (
        "contract",
        "clause",
        "owner",
        "owner_role",
        "org_unit",
        "currency",
        "completed_by",
        "evidence_document",
        "task",
    )
    search_fields = ("number", "title", "sla_metric_target")
    readonly_fields = ("number", "alert_trigger_date", "completed_at", "recurrence_count", "created_at", "updated_at")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.resolver_match and request.resolver_match.url_name.endswith("_changelist"):
            return qs.defer(
                "description",
                "evidence_notes",
                "notes",
                "contract__selected_clauses_json",
                "contract__assembly_notes",
                "contract__termination_reason",
            )
        return qs







