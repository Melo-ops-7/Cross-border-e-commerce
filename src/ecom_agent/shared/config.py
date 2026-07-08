"""Environment-driven platform configuration (FR-018 & Section 12.3).

Sensitive credentials (API keys, ERP secrets) are loaded exclusively from
environment variables or local .env files and are never serialized to logs
or public API responses.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv_if_present() -> None:
    """Lightweight .env loader without extra dependencies."""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[3] / ".env",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
        break


def read_dotenv_var(*names: str) -> str:
    """Read a key directly from local .env without caching (used for hot-reloading optional API keys outside pytest)."""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return ""
    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[3] / ".env",
    ]
    wanted = set(names)
    for path in candidates:
        if not path.is_file():
            continue
        found: dict[str, str] = {}
        try:
            for raw_line in path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key = key.strip()
                if key in wanted:
                    val = val.strip().strip('"').strip("'")
                    if val:
                        found[key] = val
        except OSError:
            continue
        for name in names:
            if found.get(name):
                return found[name]
        break
    return ""


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass
class PlatformSettings:
    # LLM settings
    llm_provider: str = "openai_compatible"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    anthropic_api_key: str = ""

    # Product research defaults
    default_marketplace: str = "US"
    default_currency: str = "USD"
    default_target_margin: float = 25.0
    cache_ttl_hours: float = 6.0
    crawler_timeout: float = 30.0
    crawler_max_retries: int = 3
    crawler_delay: float = 1.0
    live_crawl_enabled: bool = False
    searchapi_api_key: str = ""
    serpapi_api_key: str = ""

    # Lingxing ERP settings
    erp_live_enabled: bool = False
    erp_base_url: str = "https://47.107.76.124/lingxing-erp"
    erp_app_id: str = "admin"
    erp_app_secret: str = "admin"
    erp_budget_cny: float = 10000.0
    erp_safety_days: int = 14
    erp_demo_sku: str = "TEE-RD-S"
    erp_demo_as_of: str = "2026-03-31"

    # Data Lab server-side API keys (never trust client-supplied role)
    data_lab_student_key: str = "student-demo-key"
    data_lab_cs_key: str = "cs-agent-demo-key"
    data_lab_teacher_key: str = "teacher-admin-key"

    @classmethod
    def from_env(cls) -> "PlatformSettings":
        _load_dotenv_if_present()
        return cls(
            llm_provider=os.getenv("LLM_PROVIDER", "openai_compatible"),
            openai_api_key=os.getenv("OPENAI_API_KEY", "") or os.getenv("DEEPSEEK_API_KEY", ""),
            openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com/v1"),
            llm_model=os.getenv("LLM_MODEL", "deepseek-chat"),
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
            default_marketplace=os.getenv("DEFAULT_MARKETPLACE", "US"),
            default_currency=os.getenv("DEFAULT_CURRENCY", "USD"),
            default_target_margin=_env_float("DEFAULT_TARGET_MARGIN", 25.0),
            cache_ttl_hours=_env_float("CACHE_TTL_HOURS", 6.0),
            crawler_timeout=_env_float("CRAWLER_TIMEOUT", 30.0),
            crawler_max_retries=max(1, _env_int("CRAWLER_MAX_RETRIES", 3)),
            crawler_delay=max(0.0, _env_float("CRAWLER_DELAY", 1.0)),
            live_crawl_enabled=_env_bool("LIVE_CRAWL_ENABLED", False),
            searchapi_api_key=os.getenv("SEARCHAPI_API_KEY", "") or os.getenv("SEARCHAPI_KEY", ""),
            serpapi_api_key=os.getenv("SERPAPI_API_KEY", "") or os.getenv("SERPAPI_KEY", ""),
            erp_live_enabled=_env_bool("ERP_LIVE_ENABLED", False),
            erp_base_url=os.getenv("ERP_BASE_URL", "https://47.107.76.124/lingxing-erp").rstrip("/"),
            erp_app_id=os.getenv("ERP_APP_ID", "admin"),
            erp_app_secret=os.getenv("ERP_APP_SECRET", "admin"),
            erp_budget_cny=_env_float("ERP_BUDGET_CNY", 10000.0),
            erp_safety_days=_env_int("ERP_SAFETY_DAYS", 14),
            erp_demo_sku=os.getenv("ERP_DEMO_SKU", "TEE-RD-S"),
            erp_demo_as_of=os.getenv("ERP_DEMO_AS_OF", "2026-03-31"),
            data_lab_student_key=os.getenv("DATA_LAB_STUDENT_KEY", "student-demo-key"),
            data_lab_cs_key=os.getenv("DATA_LAB_CS_KEY", "cs-agent-demo-key"),
            data_lab_teacher_key=os.getenv("DATA_LAB_TEACHER_KEY", "teacher-admin-key"),
        )

    def public_summary(self) -> dict[str, object]:
        """Safe configuration view with zero secret exposure (Section 12.3)."""
        return {
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model,
            "llm_configured": bool(self.openai_api_key or self.anthropic_api_key),
            "default_marketplace": self.default_marketplace,
            "default_currency": self.default_currency,
            "default_target_margin": self.default_target_margin,
            "cache_ttl_hours": self.cache_ttl_hours,
            "live_crawl_enabled": self.live_crawl_enabled,
            "searchapi_configured": bool(
                os.getenv("SEARCHAPI_API_KEY", "")
                or os.getenv("SEARCHAPI_KEY", "")
                or self.searchapi_api_key
                or read_dotenv_var("SEARCHAPI_API_KEY", "SEARCHAPI_KEY")
            ),
            "serpapi_configured": bool(
                os.getenv("SERPAPI_API_KEY", "")
                or os.getenv("SERPAPI_KEY", "")
                or self.serpapi_api_key
                or read_dotenv_var("SERPAPI_API_KEY", "SERPAPI_KEY")
            ),
            "erp_live_enabled": self.erp_live_enabled,
            "erp_base_url": self.erp_base_url,
            "erp_budget_cny": self.erp_budget_cny,
            "erp_safety_days": self.erp_safety_days,
            "erp_demo_sku": self.erp_demo_sku,
            "erp_demo_as_of": self.erp_demo_as_of,
        }


settings = PlatformSettings.from_env()
