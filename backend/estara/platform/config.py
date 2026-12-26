"""Settings. Secrets come only from the environment."""
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    environment: Literal["development", "test", "production"] = "development"
    deployment_mode: Literal["shared", "dedicated"] = "shared"
    database_url: str = "postgresql://estara_app:apppass@localhost:5432/estara"
    db_pool_max: int = 10
    # Encrypts each workspace's data key. Comma-separated: the first encrypts, the rest still decrypt.
    master_keys: SecretStr = SecretStr("")
    auth_provider: Literal["supabase", "local"] = "local"
    allow_local_auth_in_production: bool = False  # `local` does not check that people own their email address
    supabase_url: str = ""
    supabase_anon_key: SecretStr = SecretStr("")
    supabase_service_key: SecretStr = SecretStr("")
    supabase_jwt_secret: SecretStr = SecretStr("")  # only for projects still on a shared secret
    storage_bucket: str = "estara-private"
    storage_dir: str = "./data/files"  # used when Supabase Storage is not configured
    session_secret: SecretStr = SecretStr("")
    session_minutes: int = 60
    public_api_url: str = "http://localhost:8000"
    public_voice_url: str = "http://localhost:8001"
    public_web_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000"
    trusted_proxy_hops: int = 1  # proxies in front of the API that append to X-Forwarded-For
    web_proxy_secret: SecretStr = SecretStr("")  # lets our own web server say which visitor it is calling for
    dograh_bridge_secret: SecretStr = SecretStr("")  # signs short-lived, workspace-scoped Dograh tool tokens
    platform_admin_emails: str = ""
    allow_signup: bool = True
    upload_max_mb: int = 20
    require_mfa_for_admins: bool = False
    tool_timeout_s: float = 6.0
    turn_timeout_s: float = 20.0

    @model_validator(mode="after")
    def _safe(self) -> "Settings":
        if self.environment == "production":
            if not self.database_url.startswith(("postgresql://", "postgres://")):
                raise ValueError(
                    "DATABASE_URL must contain only a PostgreSQL URI starting with "
                    "postgresql:// or postgres://. Do not include DATABASE_URL= or quotes."
                )
            for f in ("master_keys", "session_secret"):
                if len(getattr(self, f).get_secret_value()) < 32:
                    raise ValueError(f"{f.upper()} must be set (32+ characters) in production")
            if self.auth_provider == "local" and not self.allow_local_auth_in_production:
                raise ValueError("AUTH_PROVIDER=supabase is required in production")
            if self.auth_provider == "supabase":
                if not self.supabase_url:
                    raise ValueError("SUPABASE_URL is required when AUTH_PROVIDER=supabase")
                if not self.supabase_anon_key.get_secret_value():
                    raise ValueError("SUPABASE_ANON_KEY is required when AUTH_PROVIDER=supabase")
                if not self.supabase_service_key.get_secret_value():
                    raise ValueError("SUPABASE_SERVICE_KEY is required for production storage")
            for name in ("public_api_url", "public_voice_url", "public_web_url"):
                value = getattr(self, name).strip()
                if not value.startswith("https://"):
                    raise ValueError(f"{name.upper()} must be https in production")
            origins = self.origins
            if not origins or any(not origin.startswith("https://") for origin in origins):
                raise ValueError("CORS_ORIGINS must contain only explicit https origins in production")
        else:
            for f in ("master_keys", "session_secret"):
                if not getattr(self, f).get_secret_value():
                    setattr(self, f, SecretStr("development-only-" + f + "-0123456789abcdef"))
        return self

    @property
    def origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def settings() -> Settings:
    return Settings()
