from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.documents.models._base import TenantNumbered


class DocumentApiApp(TenantNumbered):
    """DMS-specific REST, GraphQL, CMIS, Embeddable UI, and Developer Sandbox application."""

    NUMBER_PREFIX = "DAPP"

    APP_TYPE_CHOICES = (
        ("rest_client", "REST API Client"),
        ("graphql_client", "GraphQL Client"),
        ("embedded_ui_widget", "Embeddable UI Widget"),
        ("sdk_integration", "SDK Integration"),
        ("sandbox_app", "Developer Sandbox App"),
    )

    ENVIRONMENT_CHOICES = (
        ("sandbox", "Sandbox"),
        ("staging", "Staging"),
        ("production", "Production"),
    )

    PROTOCOL_CHOICES = (
        ("rest_v1", "REST v1 JSON"),
        ("graphql", "GraphQL"),
        ("cmis_1_1", "CMIS 1.1"),
        ("hybrid", "Hybrid REST + GraphQL"),
    )

    SDK_LANGUAGE_CHOICES = (
        ("curl", "cURL"),
        ("python", "Python"),
        ("typescript", "TypeScript"),
        ("csharp", "C# / .NET"),
        ("java", "Java"),
        ("php", "PHP"),
        ("ruby", "Ruby"),
    )

    STATUS_CHOICES = (
        ("draft", "Draft"),
        ("sandbox_active", "Sandbox Active"),
        ("review", "In Review"),
        ("live", "Live"),
        ("suspended", "Suspended"),
    )

    STATUS_CSS = {
        "draft": "badge-slate",
        "sandbox_active": "badge-info",
        "review": "badge-amber",
        "live": "badge-green",
        "suspended": "badge-red",
    }

    ENV_CSS = {
        "sandbox": "badge-amber",
        "staging": "badge-info",
        "production": "badge-green",
    }

    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    app_type = models.CharField(
        max_length=30,
        choices=APP_TYPE_CHOICES,
        default="rest_client",
        db_index=True,
    )
    environment = models.CharField(
        max_length=20,
        choices=ENVIRONMENT_CHOICES,
        default="sandbox",
        db_index=True,
    )
    api_protocol = models.CharField(
        max_length=20,
        choices=PROTOCOL_CHOICES,
        default="rest_v1",
    )
    allowed_scopes = models.CharField(
        max_length=255,
        default="documents.read search.query",
    )
    cors_origins_json = models.JSONField(default=list, blank=True)
    graphql_introspection_enabled = models.BooleanField(default=True)
    sandbox_test_mode = models.BooleanField(default=True)
    sandbox_watermark_enabled = models.BooleanField(default=True)
    sdk_language = models.CharField(
        max_length=20,
        choices=SDK_LANGUAGE_CHOICES,
        default="python",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="sandbox_active",
        db_index=True,
    )
    last_request_at = models.DateTimeField(null=True, blank=True, editable=False)
    request_count_30d = models.PositiveIntegerField(default=0, editable=False)
    sample_payload_json = models.JSONField(default=dict, blank=True)

    core_credential = models.ForeignKey(
        "core.ApiCredential",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_api_apps",
    )
    rate_limit_policy = models.ForeignKey(
        "core.RateLimitPolicy",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms_api_apps",
    )
    webhook_trigger = models.ForeignKey(
        "documents.DocumentWebhookTrigger",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="api_apps",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_dms_api_apps",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Document API App"
        verbose_name_plural = "Document API Apps"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dapp_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "environment", "status"], name="doc_dapp_tnt_env_sts_idx"),
            models.Index(fields=["tenant", "app_type"], name="doc_dapp_tnt_typ_idx"),
            models.Index(fields=["tenant", "status"], name="doc_dapp_tnt_sts_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.name} ({self.get_environment_display()})"

    def clean(self):
        super().clean()
        if self.cors_origins_json is not None:
            if not isinstance(self.cors_origins_json, list):
                raise ValidationError({"cors_origins_json": "CORS origins must be a JSON list."})
            for origin in self.cors_origins_json:
                if not isinstance(origin, str) or not origin.strip() or "*" in origin:
                    raise ValidationError(
                        {"cors_origins_json": "Each CORS origin must be an explicit http/https origin without wildcards."}
                    )
                parsed = urlsplit(origin.strip())
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    raise ValidationError(
                        {"cors_origins_json": f"Invalid CORS origin {origin!r}: must use http or https with a valid host."}
                    )
        if self.sample_payload_json is not None and not isinstance(self.sample_payload_json, dict):
            raise ValidationError({"sample_payload_json": "Sample payload must be a JSON object."})

    def build_sdk_snippets(self, base_url="https://erp.example.com"):
        endpoint = f"{base_url.rstrip('/')}/documents/integrations/api/v1/documents/"
        prefix = self.core_credential.prefix if self.core_credential else "nvr_..."
        return {
            "curl": (
                f"curl -X GET \"{endpoint}\" \\\n"
                f"  -H \"Authorization: Bearer {prefix}<YOUR_SECRET>\""
            ),
            "python": (
                "import requests\n\n"
                f"resp = requests.get(\"{endpoint}\",\n"
                f"    headers={{\"Authorization\": \"Bearer {prefix}<YOUR_SECRET>\"}}, timeout=15)\n"
                "print(resp.json())"
            ),
            "typescript": (
                f"const res = await fetch(\"{endpoint}\", {{\n"
                f"  headers: {{ Authorization: `Bearer {prefix}<YOUR_SECRET>` }}\n"
                "});\n"
                "const data = await res.json();"
            ),
        }

    @property
    def status_badge(self):
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def environment_badge(self):
        return self.ENV_CSS.get(self.environment, "badge-slate")
