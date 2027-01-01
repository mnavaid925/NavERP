from apps.documents.models.AuditReporting.DocumentAuditTrails import DocumentAuditTrail

_USE_REQUEST_USER = object()


def record_form_audit(
    request,
    *,
    tenant,
    action_type,
    document=None,
    version=None,
    details=None,
    is_success=True,
    failure_reason="",
    actor_override=_USE_REQUEST_USER,
    fallback_email="",
):
    """Persist a DocumentAuditTrail row for 13.15 electronic-form events."""
    if actor_override is _USE_REQUEST_USER:
        actor = (
            request.user
            if request is not None and getattr(request, "user", None) and request.user.is_authenticated
            else None
        )
    else:
        actor = actor_override
    actor_email = (getattr(actor, "email", "") if actor else "") or fallback_email or ""
    ip_address = None
    user_agent = ""
    if request is not None:
        meta = getattr(request, "META", {}) or {}
        ip_address = meta.get("REMOTE_ADDR") or None
        user_agent = (meta.get("HTTP_USER_AGENT") or "")[:255]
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
        ip_address=ip_address,
        user_agent=user_agent,
        details_json=details or {},
    )
