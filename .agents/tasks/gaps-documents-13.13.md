# Gaps — documents 13.13 Mobile Document Access

Run: built from BASE `72b1bbf60b8add4c1ced26cee657191f10fbea42`.

## GAP-documents-13.13-01
- **Owner:** documents (13.13)
- **Waiting For / Blocked On:** External mobile app + push infrastructure (APNs/FCM credentials, native iOS/Android
  clients) is outside this repository. The backend registry, secure-container policy fields, capture pipeline
  records and notification feed ship now.
- **Status:** `- [~]` Deferred / Transferred (no external credentials or native clients in repo scope)
- **Done When:** A native client and push provider are connected and `MobileNotification.status` transitions are
  driven by real delivery receipts instead of manual/bookkeeping updates.

## GAP-documents-13.13-02
- **Owner:** documents (13.13)
- **Waiting For / Blocked On:** OCR engine execution. `MobileCaptureJob` models the OCR state machine and stores
  extracted text, but processing is performed by the capture client / external OCR service, not by a worker in
  this repo.
- **Status:** `- [~]` Deferred / Transferred (worker infrastructure)
- **Done When:** A background worker consumes queued capture jobs, runs OCR, and writes `ocr_text` +
  `ocr_status = completed` automatically.
