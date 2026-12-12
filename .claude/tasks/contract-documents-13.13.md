# Contract — documents 13.13 Mobile Document Access

App: `apps/documents` (existing) · BASE: 72b1bbf60b8add4c1ced26cee657191f10fbea42

## Scope
NavERP.md 13.13 bullets → pages:
- Native Mobile Apps → `mobile_device_list` (device registry + offline access flags)
- Mobile Capture & Scanning → `mobile_capture_job_list` (camera scan, auto-crop, perspective, OCR)
- Mobile Approval & Signing → `mobile_approval_action_list` (one-tap approvals, signing, biometric)
- Push Notifications & Alerts → `mobile_notification_list`
- Secure Mobile Container → `mobile_device_list?managed_mode=corporate` (encryption / remote wipe / separation flags on MobileDevice)

## Models (all TenantNumbered, tenant FK from `TenantOwned`)
1. `MobileDevice` [MDEV-] — device_name, platform(ios/android), os_version, app_version, managed_mode(corporate/byod/shared), status(pending/active/suspended/wipe_requested/wiped), owner FK User, push_enabled, biometric_enabled, offline_access_enabled, container_encrypted, corporate_data_separation, remote_wipe_requested_at, last_seen_at, notes.
2. `MobileCaptureJob` [MCAP-] — title, source(camera_scan/photo_library/file_import), pages_captured, auto_crop, perspective_correction, ocr_enabled, ocr_status(pending/processing/completed/failed/skipped), ocr_text, status(queued/processing/review/completed/failed), device FK MobileDevice, document FK documents.Document, captured_by FK User, captured_at, notes.
3. `MobileApprovalAction` [MAPR-] — approval_request FK DocumentApprovalRequest, device FK MobileDevice, action(approve/reject/sign/request_changes), status(pending/completed/declined/expired), biometric_verified, signature_captured, decision_note, acted_by FK User, acted_at.
4. `MobileNotification` [MNTF-] — title, message, category(document_assigned/approval_requested/deadline_reminder/security_alert/capture_complete), priority(low/normal/high/critical), status(queued/sent/delivered/read/dismissed/failed), device FK MobileDevice, recipient FK User, document FK documents.Document, due_at, sent_at, read_at.

## Forms (`TenantModelForm`)
- `MobileDeviceForm` fields: device_name, platform, os_version, app_version, managed_mode, status, owner, push_enabled, biometric_enabled, offline_access_enabled, container_encrypted, corporate_data_separation, notes.
- `MobileCaptureJobForm` fields: title, source, pages_captured, auto_crop, perspective_correction, ocr_enabled, ocr_status, ocr_text, status, device, document, captured_at, notes.
- `MobileApprovalActionForm` fields: approval_request, device, action, status, biometric_verified, signature_captured, decision_note, acted_at.
- `MobileNotificationForm` fields: title, message, category, priority, status, device, recipient, document, due_at, sent_at, read_at.

## URLs (`app_name = documents`)
- `mobile/devices/` list `mobile_device_list` · `create/` `mobile_device_create` · `<pk>/` `mobile_device_detail` · `<pk>/edit/` `mobile_device_edit` · `<pk>/delete/` `mobile_device_delete`
- `mobile/capture-jobs/` … `mobile_capture_job_*`
- `mobile/approvals/` … `mobile_approval_action_*`
- `mobile/notifications/` … `mobile_notification_*`

## View context keys
- device list: `devices`, `page_obj`, `total_count`, `active_count`, `managed_count`, `wipe_pending_count`, `platform_choices`, `managed_mode_choices`, `status_choices`, `q`, `platform`, `managed_mode`, `status`
- capture list: `jobs`, `page_obj`, `total_count`, `ocr_completed_count`, `review_count`, `pages_total`, `source_choices`, `ocr_status_choices`, `status_choices`, `q`, `source`, `ocr_status`, `status`
- approval list: `actions`, `page_obj`, `total_count`, `completed_count`, `biometric_count`, `pending_count`, `action_choices`, `status_choices`, `q`, `action`, `status`
- notification list: `notifications`, `page_obj`, `total_count`, `unread_count`, `critical_count`, `queued_count`, `category_choices`, `priority_choices`, `status_choices`, `q`, `category`, `priority`, `status`

## Templates
`templates/documents/mobile_document_access/<entity>/<page>.html` for mobile_device, mobile_capture_job, mobile_approval_action, mobile_notification (list/detail/form each).

## Seeders
Extend `seed_documents.py` with a guarded 13.13 block (4 devices, 4 capture jobs, 4 approval actions, 4 notifications) reusing existing Users/Documents/ApprovalRequests.

## Navigation
`LIVE_LINKS["13.13"]` mapping the five bullets (see Scope).
