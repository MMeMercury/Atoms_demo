import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")

APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
DATA_ROOT = Path(os.getenv("DATA_ROOT", str(PROJECT_ROOT / "data"))).expanduser().resolve()
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(DATA_ROOT / "atoms.db"))).expanduser().resolve()
GENERATED_ROOT = Path(os.getenv("GENERATED_ROOT", str(PROJECT_ROOT / "generated"))).expanduser().resolve()

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")


def require_deepseek_api_key() -> str:
    if not DEEPSEEK_API_KEY:
        raise RuntimeError(
            "未找到 DEEPSEEK_API_KEY。请将 .env.example 复制为 .env，"
            "并填入你的 DeepSeek API Key。"
        )
    return DEEPSEEK_API_KEY
