from apps.documents.models.AuditReporting.DocumentAuditTrails import DocumentAuditTrail

_USE_REQUEST_USER = object()


def record_archival_audit(
    request,
    *,
    tenant,
    document,
    version=None,
    action_type,
    details=None,
    is_success=True,
    failure_reason="",
    actor_override=_USE_REQUEST_USER,
    fallback_email="",
):
    """Persist a DocumentAuditTrail row for 13.14 archival actions with safe UA truncation and actor sentinel."""
    if actor_override is _USE_REQUEST_USER:
        actor = request.user if request.user.is_authenticated else None
    else:
        actor = actor_override
    actor_email = (actor.email if actor else "") or fallback_email or ""
    return DocumentAuditTrail.objects.create(
        tenant=tenant,
        document=document,
        version=version,
        document_number_snapshot=document.number if document else "",
        document_title_snapshot=document.title if document else "",
        actor=actor,
        actor_email_snapshot=actor_email,
        action_type=action_type,
        is_success=is_success,
        failure_reason=(failure_reason or "")[:100],
        ip_address=request.META.get("REMOTE_ADDR") or None,
        user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:255],
        details_json=details or {},
    )
