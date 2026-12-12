from apps.documents.urls.MobileDocumentAccess.MobileApprovalActions import (
    urlpatterns as mobile_approval_actions_urls,
)
from apps.documents.urls.MobileDocumentAccess.MobileCaptureJobs import (
    urlpatterns as mobile_capture_jobs_urls,
)
from apps.documents.urls.MobileDocumentAccess.MobileDevices import (
    urlpatterns as mobile_devices_urls,
)
from apps.documents.urls.MobileDocumentAccess.MobileNotifications import (
    urlpatterns as mobile_notifications_urls,
)

urlpatterns = (
    mobile_devices_urls
    + mobile_capture_jobs_urls
    + mobile_approval_actions_urls
    + mobile_notifications_urls
)
