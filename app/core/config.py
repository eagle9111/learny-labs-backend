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
    PRIMARY_LLM_PROVIDER: str = "deepseek"
    FALLBACK_LLM_PROVIDER: str = "gemini"
    BRAVE_SEARCH_API_KEY: str = ""
    CONTACT_EMAIL: str = ""
    SUPPORT_EMAIL: str = "help@learny-labs.com"
    DAILY_TOKEN_BUDGET: int = 1500000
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

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

@lru_cache()
def get_settings():
    return Settings()  # type: ignore
