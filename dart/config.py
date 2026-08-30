from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Database
    database_url: str = "sqlite:///./data/dart.db"

    # Kambi
    kambi_offering: str = "unibet"
    kambi_base_url: str = "https://eu-offering-api.kambicdn.com/offering/v2018"

    # Sportradar
    sportradar_api_key: str = ""
    sportradar_base_url: str = "https://api.sportradar.us/darts/trial/v2/en"

    # Flashscore
    flashscore_base_url: str = "https://www.flashscore.com"

    # Scheduler
    scheduler_timezone: str = "UTC"
    discovery_days_ahead: int = 14

    # Logging
    log_level: str = "INFO"
    log_json: bool = False


settings = Settings()
