"""Runtime configuration. All secrets come from the environment / secret store."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigError(RuntimeError):
    """Raised at startup when configuration is unsafe. The app must not start."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: str = Field(default="development", pattern="^(development|test|staging|production)$")
    staffmissive_database_url: str = "sqlite:///./staffmissive.db"

    # Identity
    staffmissive_allow_demo_identity: bool = False
    staffmissive_oidc_issuer: str = ""
    staffmissive_oidc_audience: str = ""
    staffmissive_oidc_jwks_url: str = ""
    staffmissive_oidc_algorithms: str = "RS256"
    staffmissive_oidc_leeway_seconds: int = Field(default=30, ge=0, le=120)
    staffmissive_jwks_cache_seconds: int = Field(default=300, ge=30, le=86400)

    # Crypto: comma-separated Fernet keys, newest first (MultiFernet rotation).
    staffmissive_encryption_keys: str = ""
    # Separate HMAC key for answer fingerprints (never derive from the encryption key).
    staffmissive_fingerprint_key: str = ""

    # HTTP hardening
    staffmissive_cors_origins: str = ""
    staffmissive_max_body_bytes: int = Field(default=64 * 1024, ge=1024, le=10 * 1024 * 1024)
    staffmissive_rate_limit_per_minute: int = Field(default=120, ge=1)
    staffmissive_trust_forwarded_for: bool = False
    # Number of trusted reverse proxies in front of the app that each append to X-Forwarded-For.
    # The client address is taken this many entries from the RIGHT (FIND-20261101-009).
    staffmissive_trusted_proxy_hops: int = Field(default=1, ge=1, le=10)

    # Guidopress integration (published-content source)
    staffmissive_guidopress_base_url: str = ""
    staffmissive_guidopress_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    # Outbound response-size ceilings (FIND-20261101-008).
    staffmissive_guidopress_max_response_bytes: int = Field(default=1024 * 1024, ge=1024, le=64 * 1024 * 1024)
    staffmissive_jwks_max_response_bytes: int = Field(default=256 * 1024, ge=1024, le=8 * 1024 * 1024)

    # Retention
    staffmissive_message_retention_days: int = Field(default=2555, ge=1)

    staffmissive_seed_demo_data: bool = False

    # Optional external patient channel. Off by default. This slice never makes a live call.
    staffmissive_external_patient_channel: bool = False
    staffmissive_external_patient_channel_url: str = ""
    staffmissive_external_patient_channel_credential: str = ""

    # AI staff assistance (OFF by default; see docs/AI.md). Also needs the org feature `ai_staff_assist`.
    staffmissive_ai_enabled: bool = False
    staffmissive_ai_provider: str = Field(default="local", pattern="^(local|openai-compatible|openai|anthropic|fake)$")
    staffmissive_ai_base_url: str = "http://127.0.0.1:11434/v1"  # Ollama / llama.cpp OpenAI-compatible server
    staffmissive_ai_model: str = "llama3.1"
    staffmissive_ai_api_key_env: str = ""  # NAME of the env var holding the key, never the key itself
    staffmissive_ai_timeout_seconds: float = Field(default=60.0, gt=0, le=600)
    # A self-hosted model elsewhere on your own network (e.g. http://ollama:11434/v1) counts as local.
    staffmissive_ai_endpoint_on_premises: bool = False
    # Hosted providers receive PHI: the operator must confirm a BAA is in place.
    staffmissive_ai_hosted_baa_confirmed: bool = False

    @field_validator("staffmissive_oidc_algorithms")
    @classmethod
    def _no_none_alg(cls, v: str) -> str:
        algs = [a.strip() for a in v.split(",") if a.strip()]
        allowed = {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
        bad = [a for a in algs if a not in allowed]
        if not algs or bad:
            raise ValueError(f"Unsupported/insecure JWT algorithms: {bad or 'empty'}")
        return ",".join(algs)

    @property
    def is_production(self) -> bool:
        return self.app_env in ("production", "staging")

    @property
    def algorithms(self) -> list[str]:
        return self.staffmissive_oidc_algorithms.split(",")

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.staffmissive_cors_origins.split(",") if o.strip()]

    @property
    def encryption_keys(self) -> list[str]:
        return [k.strip() for k in self.staffmissive_encryption_keys.split(",") if k.strip()]

    @property
    def ai_endpoint_is_local(self) -> bool:
        if self.staffmissive_ai_provider == "fake":
            return True
        if self.staffmissive_ai_provider in ("openai", "anthropic"):
            return False
        if self.staffmissive_ai_endpoint_on_premises:
            return True
        return self.staffmissive_ai_base_url.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]"))

    @property
    def ai_effective_base_url(self) -> str:
        hosted = {"openai": "https://api.openai.com/v1", "anthropic": "https://api.anthropic.com/v1"}
        if self.staffmissive_ai_provider in hosted and "staffmissive_ai_base_url" not in self.model_fields_set:
            return hosted[self.staffmissive_ai_provider]
        return self.staffmissive_ai_base_url

    def _ai_problems(self) -> list[str]:
        if not self.staffmissive_ai_enabled:
            return []
        problems: list[str] = []
        if self.staffmissive_ai_provider == "fake" and self.app_env not in ("development", "test"):
            problems.append("STAFFMISSIVE_AI_PROVIDER=fake is only allowed in development/test")
        if not self.ai_endpoint_is_local and not self.staffmissive_ai_hosted_baa_confirmed:
            problems.append(
                "AI endpoint is not local: set STAFFMISSIVE_AI_HOSTED_BAA_CONFIRMED=true only after a Business "
                "Associate Agreement with the provider is in place (see docs/AI.md)"
            )
        return problems

    def validate_for_startup(self) -> None:
        """Fail closed on unsafe production configuration."""
        ai_problems = self._ai_problems()
        if ai_problems:
            raise ConfigError("Unsafe configuration: " + "; ".join(ai_problems))
        if not self.is_production:
            return
        problems: list[str] = []
        if self.staffmissive_allow_demo_identity:
            problems.append("STAFFMISSIVE_ALLOW_DEMO_IDENTITY must be false outside development/test")
        if self.staffmissive_seed_demo_data:
            problems.append("STAFFMISSIVE_SEED_DEMO_DATA must be false outside development/test")
        if self.staffmissive_external_patient_channel:
            problems.append("STAFFMISSIVE_EXTERNAL_PATIENT_CHANNEL must stay false until a live adapter is implemented")
        for name in ("staffmissive_oidc_issuer", "staffmissive_oidc_audience", "staffmissive_oidc_jwks_url"):
            if not getattr(self, name):
                problems.append(f"{name.upper()} is required")
        if self.staffmissive_oidc_jwks_url and not self.staffmissive_oidc_jwks_url.startswith("https://"):
            problems.append("STAFFMISSIVE_OIDC_JWKS_URL must use https")
        if self.staffmissive_guidopress_base_url and not self.staffmissive_guidopress_base_url.startswith("https://"):
            problems.append("STAFFMISSIVE_GUIDOPRESS_BASE_URL must use https")
        if not self.encryption_keys:
            problems.append("STAFFMISSIVE_ENCRYPTION_KEYS is required")
        if len(self.staffmissive_fingerprint_key) < 32:
            problems.append("STAFFMISSIVE_FINGERPRINT_KEY must be at least 32 characters")
        if self.staffmissive_database_url.startswith("sqlite"):
            problems.append("SQLite is not supported in production")
        if "*" in self.cors_origins:
            problems.append("Wildcard CORS origin is not allowed")
        if problems:
            raise ConfigError("Unsafe configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
