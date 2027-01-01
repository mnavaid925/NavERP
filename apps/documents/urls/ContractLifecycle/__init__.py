from apps.documents.urls.ContractLifecycle.ClmClauses import urlpatterns as clm_clause_urls
from apps.documents.urls.ContractLifecycle.ClmContracts import urlpatterns as clm_contract_urls
from apps.documents.urls.ContractLifecycle.ClmNegotiationRounds import (
    urlpatterns as clm_negotiation_round_urls,
)
from apps.documents.urls.ContractLifecycle.ClmObligations import urlpatterns as clm_obligation_urls

urlpatterns = clm_clause_urls + clm_contract_urls + clm_negotiation_round_urls + clm_obligation_urls
