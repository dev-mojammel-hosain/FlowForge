"""Server-only configuration with validation.

Every value is read from FF_API_* environment variables. Validation refuses a
configuration that could bind a public interface, reach a remote database or
trust a foreign origin, so a misconfiguration fails at startup instead of
silently weakening the boundary.
"""
from __future__ import annotations

import json
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from . import SERVICE_NAME, SERVICE_VERSION
from .local_origin import require_local_origin

LOOPBACK = "127.0.0.1"
DEFAULT_DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
DEFAULT_WEB_ORIGIN = "http://127.0.0.1:3000"
DEFAULT_SUPABASE_URL = "http://127.0.0.1:54321"


class Settings(BaseSettings):
    """Validated server configuration. Unknown FF_API_* keys are refused."""

    model_config = SettingsConfigDict(
        env_prefix="FF_API_",
        case_sensitive=False,
        extra="forbid",
        validate_default=True,
    )

    env: Literal["development", "test", "production"] = "development"
    host: str = LOOPBACK
    port: int = 8000
    database_url: str = DEFAULT_DATABASE_URL
    allowed_origins: list[str] = Field(default_factory=lambda: [DEFAULT_WEB_ORIGIN])
    diagnostics_enabled: bool = True
    db_pool_min_size: int = 1
    db_pool_max_size: int = 8
    db_pool_timeout_seconds: float = 3.0
    # Bearer verification against the local Supabase Auth. The issuer and JWKS
    # URL are derived from this base; both stay loopback-only.
    supabase_url: str = DEFAULT_SUPABASE_URL
    supabase_jwt_audience: str = "authenticated"
    # Offline/test override: an inline JWKS document instead of fetching the
    # local endpoint. Production and the live proof use the real JWKS URL.
    supabase_jwks_json: str | None = None
    supabase_jwks_ttl_seconds: float = 300.0
    # Application session lifetimes (R04). The idle anchor is the last real user
    # action (a state-changing request); the absolute anchor is the first verified
    # authentication. Both are evaluated from server time inside the database, so
    # polling, token refresh, stream keep-alive and repeated session-open calls
    # never extend either window.
    session_idle_seconds: int = 1800
    session_absolute_seconds: int = 43200
    session_step_up_seconds: int = 600
    # Local media volume. Bytes live here, never in Postgres; the API refuses a
    # path outside this root. Both reserves are floors that protect the physical
    # disk and the database volume, never a quota: R02 raised them to the stated
    # minima so an undersized default cannot weaken admission again.
    media_root: str = "data/media"
    media_reserve_bytes: int = 1_006_632_960      # max(512 MiB, 120 s x 8 MiB/s) = 960 MiB
    database_reserve_bytes: int = 2_147_483_648   # 2 GiB database floor
    # Growth estimate for the media floor: the configured conservative rate
    # stands until enough measured samples span the window.
    capacity_growth_bytes_per_second: int = 8_388_608
    capacity_growth_window_seconds: int = 600
    capacity_sweep_batch: int = 50
    media_part_size_bytes: int = 8388608
    ffprobe_path: str = "ffprobe"
    # Analysis jobs are local only. The offline switch cannot be turned off and a
    # provider URL must be empty or loopback, so a public model endpoint is
    # refused at startup instead of becoming a silent fallback.
    analysis_offline: bool = True
    analysis_provider: Literal["simulated", "local", "pipeline"] = "local"
    # The trusted port for the local provider. The origin below must equal
    # http://127.0.0.1:<this port>; the port is policy, never derived from the URL.
    analysis_provider_port: int = 11434
    analysis_provider_url: str = ""
    analysis_observation_command: str | None = None
    analysis_models_root: str = "data/offline/models"
    analysis_tools_root: str = "data/offline/bin"
    proposal_model: str = "qwen3-vl:2b"
    # The decoder is the pinned local FFmpeg build. An empty value falls back to
    # the provisioned data/offline binary, then to imageio-ffmpeg, then PATH.
    ffmpeg_path: str = ""
    tesseract_path: str | None = None
    analysis_ocr_command: str | None = None
    analysis_speech_command: str | None = None
    # Self-hosted Temporal. The address must stay loopback; discovery is
    # configurable but a hosted cluster is refused.
    temporal_address: str = "127.0.0.1:7233"
    temporal_namespace: str = "default"
    temporal_control_queue: str = "flowforge-control"
    temporal_analysis_queue: str = "flowforge-analysis"
    # B18 simulation steps are light local ledger actions, so they get their own
    # queue and never share the single heavy analysis slot.
    temporal_simulation_queue: str = "flowforge-simulation"
    # Analysis admission, leases and paging (R06). The heavy queue keeps one
    # execution slot (`max_concurrent_activities = 1`) and the control queue is
    # independent, so the two waiting limits below bound the backlog admission
    # may create: two waiting jobs per workspace and eight across the host.
    # Those initial values come from the measured profile — one heavy slot, and
    # the B13 decode benchmark (163 ms for a 9 s clip, four frames = 2.1 KB) —
    # which makes a waiting job cheap to hold but slow to finish once a real
    # model runs. They are configuration, re-measurable in B28, never a promise
    # of throughput. A lease is renewed well inside its own interval so a live
    # worker keeps it and an abandoned one loses it.
    analysis_max_waiting_per_workspace: int = 2
    analysis_max_waiting_host: int = 8
    analysis_lease_seconds: int = 30
    analysis_lease_renew_seconds: int = 10
    analysis_window_page_size: int = 100

    @property
    def supabase_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def supabase_jwks_url(self) -> str:
        return f"{self.supabase_issuer}/.well-known/jwks.json"

    @field_validator("host")
    @classmethod
    def _host_is_loopback(cls, value: str) -> str:
        if value != LOOPBACK:
            raise ValueError(f"host must be {LOOPBACK}; a public interface is never allowed")
        return value

    @field_validator("port")
    @classmethod
    def _port_is_real(cls, value: int) -> int:
        if not 1024 <= value <= 65535:
            raise ValueError("port must be between 1024 and 65535")
        return value

    @field_validator("database_url")
    @classmethod
    def _database_is_loopback_postgres(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in {"postgres", "postgresql"}:
            raise ValueError("database_url must be a postgres:// or postgresql:// URL")
        if parts.hostname != LOOPBACK:
            raise ValueError(f"database_url must point at {LOOPBACK}; remote databases are not allowed")
        return value

    @field_validator("allowed_origins")
    @classmethod
    def _origins_are_loopback(cls, values: list[str]) -> list[str]:
        for origin in values:
            parts = urlsplit(origin)
            if parts.scheme not in {"http", "https"}:
                raise ValueError(f"origin {origin!r} must use http or https")
            if parts.hostname != LOOPBACK:
                raise ValueError(f"origin {origin!r} must be a {LOOPBACK} origin")
            if parts.username or parts.password:
                raise ValueError(f"origin {origin!r} must not embed credentials")
            if parts.query or parts.fragment or parts.path not in {"", "/"}:
                raise ValueError(f"origin {origin!r} must not include a path, query or fragment")
        return values

    @field_validator("supabase_url")
    @classmethod
    def _supabase_is_loopback(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"}:
            raise ValueError("supabase_url must use http or https")
        if parts.hostname != LOOPBACK:
            raise ValueError(f"supabase_url must point at {LOOPBACK}; the trusted issuer stays local")
        if parts.username or parts.password:
            raise ValueError("supabase_url must not embed credentials")
        if parts.query or parts.fragment or parts.path not in {"", "/"}:
            raise ValueError("supabase_url must be a bare origin such as http://127.0.0.1:54321")
        return value.rstrip("/")

    @field_validator("supabase_jwt_audience")
    @classmethod
    def _audience_is_pinned(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("supabase_jwt_audience must not be empty")
        return value.strip()

    @field_validator("supabase_jwks_json")
    @classmethod
    def _inline_jwks_is_a_document(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            document = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"supabase_jwks_json is not valid JSON: {exc.msg}") from exc
        keys = document.get("keys") if isinstance(document, dict) else None
        if not isinstance(keys, list) or not keys:
            raise ValueError("supabase_jwks_json must be a JWKS document with a non-empty keys list")
        return value

    @field_validator("supabase_jwks_ttl_seconds")
    @classmethod
    def _jwks_ttl_is_positive(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("supabase_jwks_ttl_seconds must be positive")
        return value

    @field_validator("db_pool_max_size")
    @classmethod
    def _pool_max_is_sane(cls, value: int) -> int:
        if value < 1:
            raise ValueError("db_pool_max_size must be at least 1")
        return value

    @field_validator("db_pool_timeout_seconds")
    @classmethod
    def _pool_timeout_is_positive(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("db_pool_timeout_seconds must be positive")
        return value

    @field_validator("media_reserve_bytes")
    @classmethod
    def _media_reserve_is_a_floor(cls, value: int) -> int:
        if value < 536_870_912:
            raise ValueError("media_reserve_bytes must be at least 512 MiB")
        return value

    @field_validator("database_reserve_bytes")
    @classmethod
    def _database_reserve_is_a_floor(cls, value: int) -> int:
        if value < 2_147_483_648:
            raise ValueError("database_reserve_bytes must be at least 2 GiB")
        return value

    @field_validator("capacity_growth_bytes_per_second")
    @classmethod
    def _growth_rate_is_positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("capacity_growth_bytes_per_second must be positive")
        return value

    @field_validator("capacity_growth_window_seconds")
    @classmethod
    def _growth_window_is_meaningful(cls, value: int) -> int:
        if value < 30:
            raise ValueError("capacity_growth_window_seconds must be at least 30")
        return value

    @field_validator("capacity_sweep_batch")
    @classmethod
    def _sweep_batch_is_bounded(cls, value: int) -> int:
        if not 1 <= value <= 500:
            raise ValueError("capacity_sweep_batch must be between 1 and 500")
        return value

    @field_validator("analysis_offline")
    @classmethod
    def _analysis_stays_offline(cls, value: bool) -> bool:
        if not value:
            raise ValueError("analysis must run offline; cloud features are disabled in this build")
        return value

    @field_validator("analysis_provider_port")
    @classmethod
    def _provider_port_is_real(cls, value: int) -> int:
        if not 1024 <= value <= 65535:
            raise ValueError("analysis_provider_port must be between 1024 and 65535")
        return value

    @model_validator(mode="after")
    def _provider_origin_is_canonical_loopback(self) -> "Settings":
        """An empty value means the manual path; anything else must be canonical.

        The strict parser is shared with every provider constructor, so a setting
        and a directly constructed client can never disagree about the policy. A
        trailing slash, a path, a query, credentials or a non-loopback host are
        refused here instead of being normalised into something acceptable.
        """
        if self.analysis_provider_url == "":
            return self
        self.analysis_provider_url = require_local_origin(
            self.analysis_provider_url, allowed_port=self.analysis_provider_port
        )
        return self

    @field_validator(
        "analysis_observation_command",
        "tesseract_path",
        "analysis_ocr_command",
        "analysis_speech_command",
        "ffmpeg_path",
    )
    @classmethod
    def _command_is_not_a_url(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return value
        if "://" in value:
            raise ValueError("local tool settings must be executable paths, not URLs")
        return value

    @field_validator("temporal_address")
    @classmethod
    def _temporal_is_loopback(cls, value: str) -> str:
        host = value.rsplit(":", 1)[0]
        if host not in {LOOPBACK, "localhost"}:
            raise ValueError(f"temporal_address must point at {LOOPBACK}; a hosted cluster is not allowed")
        return value

    @field_validator("analysis_max_waiting_per_workspace")
    @classmethod
    def _workspace_waiting_is_bounded(cls, value: int) -> int:
        if not 1 <= value <= 100:
            raise ValueError("analysis_max_waiting_per_workspace must be between 1 and 100")
        return value

    @field_validator("analysis_max_waiting_host")
    @classmethod
    def _host_waiting_is_bounded(cls, value: int) -> int:
        if not 1 <= value <= 1000:
            raise ValueError("analysis_max_waiting_host must be between 1 and 1000")
        return value

    @field_validator("analysis_lease_seconds")
    @classmethod
    def _lease_is_positive(cls, value: int) -> int:
        if not 5 <= value <= 600:
            raise ValueError("analysis_lease_seconds must be between 5 and 600")
        return value

    @field_validator("analysis_lease_renew_seconds")
    @classmethod
    def _renew_is_positive(cls, value: int) -> int:
        if not 1 <= value <= 300:
            raise ValueError("analysis_lease_renew_seconds must be between 1 and 300")
        return value

    @field_validator("analysis_window_page_size")
    @classmethod
    def _page_size_is_a_safety_limit(cls, value: int) -> int:
        if not 1 <= value <= 100:
            raise ValueError("analysis_window_page_size must be between 1 and 100")
        return value

    @model_validator(mode="after")
    def _heartbeat_is_well_inside_the_lease(self) -> "Settings":
        """A renewal interval at or past the lease would let a live worker lose it."""
        if self.analysis_lease_renew_seconds >= self.analysis_lease_seconds:
            raise ValueError(
                "analysis_lease_renew_seconds must be shorter than analysis_lease_seconds"
            )
        return self


def describe() -> dict[str, str]:
    """Static service identity shared by probes and the OpenAPI document."""
    return {"service": SERVICE_NAME, "version": SERVICE_VERSION}
