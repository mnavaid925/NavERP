# Gaps & Deferred Scope — Sub-module 13.12: Integration & API Ecosystem (`apps/documents`)

- [~] **GAP-documents-13.12-01**
  - **Owner:** `documents` (13.12) / Platform Infrastructure
  - **Waiting For / Blocked On:** Celery async worker queue + external tenant OAuth2 app credentials (SAP S/4HANA, Oracle NetSuite, Salesforce, Microsoft Graph, Google Drive, Dropbox, Box).
  - **Reason Deferred:** Connector configuration, Fernet-encrypted secrets, sync cursors, conflict policies, and local simulated/dry-run sync jobs (`DocumentExternalConnector`, `ExternalRecordLink`, `DocumentSyncJob`) are built now; live outbound HTTP/IMAP/OAuth2 token exchange is deferred until background transport workers are provisioned.
  - **Done When:** Background sync tasks exchange OAuth2 tokens and execute real delta pulls/pushes against external provider APIs, updating `sync_cursor_token` and `ExternalRecordLink.sync_status`.

- [~] **GAP-documents-13.12-02**
  - **Owner:** `documents` (13.12)
  - **Waiting For / Blocked On:** Decision to add a GraphQL server dependency (`strawberry-graphql` or `graphene-django`).
  - **Reason Deferred:** `DocumentApiApp`, GraphQL schema SDL introspection, interactive API Explorer (`document_api_explorer`), and `@api_credential_required` REST v1 JSON endpoints (`api_v1_documents_list`, `api_v1_document_detail`) with `within_rate_limit` enforcement ship now; live GraphQL query execution is deferred.
  - **Done When:** A `/documents/integrations/graphql/` endpoint executes tenant-scoped GraphQL queries against `Document` and `DocumentMetadataValue` under `@api_credential_required`.
