from apps.documents.urls.ArchivalPreservation.ArchivalCockpit import (
    urlpatterns as archival_cockpit_urls,
)
from apps.documents.urls.ArchivalPreservation.ArchivalPackages import (
    urlpatterns as archival_packages_urls,
)
from apps.documents.urls.ArchivalPreservation.ArchivePolicies import (
    urlpatterns as archive_policies_urls,
)
from apps.documents.urls.ArchivalPreservation.ArchiveRetrievalRequests import (
    urlpatterns as archive_retrieval_requests_urls,
)
from apps.documents.urls.ArchivalPreservation.FormatMigrationJobs import (
    urlpatterns as format_migration_jobs_urls,
)

urlpatterns = (
    archive_policies_urls
    + archival_packages_urls
    + format_migration_jobs_urls
    + archive_retrieval_requests_urls
    + archival_cockpit_urls
)
