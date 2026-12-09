import os
from pathlib import Path
from dataclasses import dataclass, field


def _load_dotenv() -> None:
    """Read KEY=VALUE lines from a .env file next to the app. Real environment variables win."""
    if os.getenv("CARGOMIND_NO_DOTENV"):
        return
    path = Path(__file__).resolve().parent.parent / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip().removeprefix("export ").strip(), v.strip().strip("'\"")
        if k and v and not os.getenv(k):
            os.environ[k] = v


_load_dotenv()


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    anthropic_api_key: str | None = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY") or None)
    model: str = field(default_factory=lambda: os.getenv("CARGOMIND_MODEL", "claude-sonnet-5-5"))
    fast_model: str = field(default_factory=lambda: os.getenv("CARGOMIND_FAST_MODEL", "claude-haiku-5-5"))
    web_search: bool = field(default_factory=lambda: _bool("CARGOMIND_WEB_SEARCH", True))
    web_search_tool: str = field(default_factory=lambda: os.getenv("CARGOMIND_WEB_SEARCH_TOOL", "web_search_20250305"))
    max_searches: int = field(default_factory=lambda: int(os.getenv("CARGOMIND_MAX_SEARCHES", "3")))
    concurrency: int = field(default_factory=lambda: int(os.getenv("CARGOMIND_CONCURRENCY", "4")))
    agent_timeout_s: float = field(default_factory=lambda: float(os.getenv("CARGOMIND_AGENT_TIMEOUT", "150")))
    db_path: str = field(default_factory=lambda: os.getenv("CARGOMIND_DB", "data/cargomind.db"))
    force_offline: bool = field(default_factory=lambda: _bool("CARGOMIND_OFFLINE", False))
    simulations: int = field(default_factory=lambda: int(os.getenv("CARGOMIND_SIMULATIONS", "5000")))

    @property
    def llm_enabled(self) -> bool:
        return bool(self.anthropic_api_key) and not self.force_offline


settings = Settings()
