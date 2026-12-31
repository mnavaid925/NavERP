from apps.documents.urls.ElectronicForms.ElectronicForms import (
    urlpatterns as electronic_form_urls,
)
from apps.documents.urls.ElectronicForms.ElectronicFormSubmissions import (
    urlpatterns as electronic_form_submission_urls,
)
from apps.documents.urls.ElectronicForms.FormDocumentRules import (
    urlpatterns as form_document_rule_urls,
)
from apps.documents.urls.ElectronicForms.FormWorkflowSteps import (
    urlpatterns as form_workflow_step_urls,
)

# Literal sub-routes (submissions/, doc-rules/, workflow-steps/) precede forms/<int:pk>/
urlpatterns = (
    electronic_form_submission_urls
    + form_document_rule_urls
    + form_workflow_step_urls
    + electronic_form_urls
)
