"""All settings come from environment variables (see .env.example). No key is ever written in the code."""
import os


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


class Settings:
    database_url = _env("DATABASE_URL", "sqlite:///./data/fraudshield.db")
    shop_name = _env("SHOP_NAME", "Demo Shop")
    seller_user = _env("SELLER_USER", "seller")
    seller_password = _env("SELLER_PASSWORD")

    # Chat AI. "local" = any OpenAI-style server such as LM Studio or llama.cpp. "offline" = scripted replies, no AI at all.
    llm_mode = _env("LLM_MODE", "offline").lower()
    llm_base_url = _env("LLM_BASE_URL", "http://localhost:1234/v1").rstrip("/")
    llm_model = _env("LLM_MODEL", "qwen-9b")
    llm_api_key = _env("LLM_API_KEY", "not-needed")

    # Voice AI (Gemini Live). Without a key the call page offers two test buttons instead.
    gemini_api_key = _env("GEMINI_API_KEY")
    voice_model = _env("VOICE_MODEL", "gemini-4-live")
    voice_max_seconds = int(_env("VOICE_MAX_SECONDS", "180"))

    # Courier booking on Pathao's sandbox. Empty = a demo parcel number, nothing is sent.
    pathao_login = {"client_id": _env("PATHAO_CLIENT_ID"), "client_secret": _env("PATHAO_CLIENT_SECRET"),
                    "username": _env("PATHAO_USERNAME"), "password": _env("PATHAO_PASSWORD")}
    pathao_store_id = _env("PATHAO_STORE_ID")

    # auto = safe replies are sent at once. approve = the seller sends every AI reply.
    reply_mode = _env("REPLY_MODE", "auto").lower()
    ai_daily_limit = int(_env("AI_DAILY_LIMIT", "500"))

    delivery_charge = {"inside_dhaka": int(_env("DELIVERY_INSIDE_DHAKA", "70")),
                       "outside_dhaka": int(_env("DELIVERY_OUTSIDE_DHAKA", "130"))}


settings = Settings()
