from apps.documents.urls.IntegrationEcosystem.DocumentApiApps import (
    urlpatterns as document_api_app_patterns,
)
from apps.documents.urls.IntegrationEcosystem.DocumentExternalConnectors import (
    urlpatterns as external_connector_patterns,
)
from apps.documents.urls.IntegrationEcosystem.DocumentSyncJobs import (
    urlpatterns as document_sync_job_patterns,
)
from apps.documents.urls.IntegrationEcosystem.ExternalRecordLinks import (
    urlpatterns as external_record_link_patterns,
)
from apps.documents.urls.IntegrationEcosystem.IntegrationHub import (
    urlpatterns as integration_hub_patterns,
)

urlpatterns = (
    integration_hub_patterns
    + external_connector_patterns
    + external_record_link_patterns
    + document_sync_job_patterns
    + document_api_app_patterns
)
