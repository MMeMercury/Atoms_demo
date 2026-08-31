import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")

APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
DATA_ROOT = Path(os.getenv("DATA_ROOT", str(PROJECT_ROOT / "data"))).expanduser().resolve()
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(DATA_ROOT / "atoms.db"))).expanduser().resolve()
GENERATED_ROOT = Path(os.getenv("GENERATED_ROOT", str(PROJECT_ROOT / "generated"))).expanduser().resolve()
EMAIL_VALIDATE_MX = os.getenv("EMAIL_VALIDATE_MX", "true").strip().lower() == "true"
EMAIL_WEBHOOK_SECRET = os.getenv("EMAIL_WEBHOOK_SECRET", "").strip()

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")

RESEARCH_PROVIDER = os.getenv("RESEARCH_PROVIDER", "auto").strip().lower()
RESEARCH_TIMEOUT_SECONDS = float(os.getenv("RESEARCH_TIMEOUT_SECONDS", "8"))
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()
SERPER_API_KEY = os.getenv("SERPER_API_KEY", "").strip()
BING_SEARCH_API_KEY = os.getenv("BING_SEARCH_API_KEY", "").strip()
BING_SEARCH_ENDPOINT = os.getenv("BING_SEARCH_ENDPOINT", "https://api.bing.microsoft.com/v7.0/search").strip()


def require_deepseek_api_key() -> str:
    if not DEEPSEEK_API_KEY:
        raise RuntimeError(
            "未找到 DEEPSEEK_API_KEY。请将 .env.example 复制为 .env，"
            "并填入你的 DeepSeek API Key。"
        )
    return DEEPSEEK_API_KEY
