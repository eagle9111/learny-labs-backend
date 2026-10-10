from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache

class Settings(BaseSettings):
    GOOGLE_CLIENT_ID: str
    GOOGLE_CLIENT_SECRET: str
    DATABASE_URL: str
    JWT_SECRET_KEY: str
    JWT_REFRESH_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    ENVIRONMENT: str = "development"
    STT_CONNECTION_LIMIT: str = "30/minute;600/hour"
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000,http://workspace.localhost:3000,http://admin.localhost:3000"
    COOKIE_DOMAIN: str = ""
    
    CLOUDFLARE_ACCOUNT_ID: str = ""
    CLOUDFLARE_R2_ACCESS_KEY_ID: str = ""
    CLOUDFLARE_R2_SECRET_ACCESS_KEY: str = ""
    CLOUDFLARE_R2_BUCKET_NAME: str = ""
    CLOUDFLARE_R2_PUBLIC_URL: str = ""
    
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.1-flash-lite"
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_MODEL: str = "deepseek-flash"
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_ENABLE_THINKING: bool = False
    QWEN_API_KEY: str = ""
    QWEN_MODEL: str = "qwen3.8-flash"
    QWEN_BASE_URL: str = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    QWEN_ENABLE_THINKING: bool = True
    QWEN_THINKING_BUDGET: int = 1024
    AGENT_MAX_TOOL_ROUNDS: int = 64
    QWEN_VISION_MODEL: str = "qwen3-vl-plus"
    QWEN_VISION_FALLBACK_MODELS: str = "qwen-vl-ocr-2025-11-20"
    CLASSROOM_THINKING_BUDGET: int = 0
    PRIMARY_LLM_PROVIDER: str = "qwen"
    FALLBACK_LLM_PROVIDER: str = "deepseek"
    FALLBACK_LLM_PROVIDERS: str = "deepseek,gemini"
    BRAVE_SEARCH_API_KEY: str = ""
    MATH_REASONING_PROVIDER: str = "deepseek"
    MATH_REASONING_MODEL: str = "deepseek-reasoner"
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_HOST: str = "https://cloud.langfuse.com"
    CONTACT_EMAIL: str = ""
    SUPPORT_EMAIL: str = "help@learny-labs.com"
    DAILY_TOKEN_BUDGET: int = 4000000
    DEEPGRAM_STT: str = ""
    DEEPGRAM_MODEL: str = "nova-3"
    REDIS_URL: str = ""
    MAX_GLOBAL_USERS: int = 3000
    MAX_CONCURRENT_QUIZ_BATCHES: int = 250
    ADMIN_EMAIL: str = "admin@learny-labs.com"
    ADMIN_PASSWORD: str = ""
    NOTIFICATION_RETENTION_DAYS: int = 30

    ZOHO_SERVER_NAME: str = "smtp.zoho.com"
    ZOHO_DOMAIN: str = ""
    ZOHO_USERNAME: str = ""
    ZOHO_PASSWORD: str = ""
    ZOHO_TLS_PORT: int = 587
    ZOHO_SENDER_EMAIL: str = ""

    # Whish Pay Payment Gateway
    WHISH_CHANNEL_ID: str = ""
    WHISH_SECRET: str = ""
    WHISH_ENVIRONMENT: str = "sandbox"
    WHISH_WEBSITE_URL: str = "https://learny-labs.com"
    WHISH_USER_AGENT: str = "LearnyLabs/1.0 (https://learny-labs.com; help@learny-labs.com)"
    API_PUBLIC_URL: str = "https://api.learny-labs.com"
    APP_PUBLIC_URL: str = "https://learny-labs.com"

    @property
    def whish_base_url(self) -> str:
        if self.WHISH_ENVIRONMENT.lower() == "production":
            return "https://api.whish.money/itel-service/api"
        return "https://partner.api.sbx.whish.money/itel-service/api"

    @property
    def whish_callback_allowed_ips(self) -> set[str]:
        """Source IPs Whish uses to POST/GET callbacks. Allowlist all official Whish IPs."""
        allowed = {"18.213.222.45", "52.21.189.51", "52.21.55.64", "52.4.4.47"}
        if self.ENVIRONMENT.lower() == "development":
            allowed.update({"127.0.0.1", "::1", "localhost", "testclient"})
        return allowed

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def fallback_llm_providers_list(self) -> list[str]:
        raw = self.FALLBACK_LLM_PROVIDERS or self.FALLBACK_LLM_PROVIDER or "deepseek,gemini"
        providers = [p.strip().lower() for p in raw.split(",") if p.strip()]
        return providers if providers else ["deepseek", "gemini"]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

@lru_cache()
def get_settings():
    return Settings()  # type: ignore
