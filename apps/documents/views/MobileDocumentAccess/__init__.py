from apps.documents.views.MobileDocumentAccess.MobileApprovalActions import (
    mobile_approval_action_create,
    mobile_approval_action_delete,
    mobile_approval_action_detail,
    mobile_approval_action_edit,
    mobile_approval_action_list,
)
from apps.documents.views.MobileDocumentAccess.MobileCaptureJobs import (
    mobile_capture_job_create,
    mobile_capture_job_delete,
    mobile_capture_job_detail,
    mobile_capture_job_edit,
    mobile_capture_job_list,
)
from apps.documents.views.MobileDocumentAccess.MobileDevices import (
    mobile_device_create,
    mobile_device_delete,
    mobile_device_detail,
    mobile_device_edit,
    mobile_device_list,
)
from apps.documents.views.MobileDocumentAccess.MobileNotifications import (
    mobile_notification_create,
    mobile_notification_delete,
    mobile_notification_detail,
    mobile_notification_edit,
    mobile_notification_list,
)

__all__ = [
    "mobile_device_list",
    "mobile_device_create",
    "mobile_device_detail",
    "mobile_device_edit",
    "mobile_device_delete",
    "mobile_capture_job_list",
    "mobile_capture_job_create",
    "mobile_capture_job_detail",
    "mobile_capture_job_edit",
    "mobile_capture_job_delete",
    "mobile_approval_action_list",
    "mobile_approval_action_create",
    "mobile_approval_action_detail",
    "mobile_approval_action_edit",
    "mobile_approval_action_delete",
    "mobile_notification_list",
    "mobile_notification_create",
    "mobile_notification_detail",
    "mobile_notification_edit",
    "mobile_notification_delete",
]
