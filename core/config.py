import os
from turtle import mode

from pydantic import ConfigDict, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class CopilotSettings(BaseSettings):
    GITHUB_COPILOT_TOKEN: str | None = None


class Settings(CopilotSettings):
    """Application configuration loaded from config.json. Validated and parsed by pydantic."""

    model_config = SettingsConfigDict(
        env_file=os.path.join(os.path.dirname(__file__), "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @model_validator(mode="before")
    def validate_github_token(cls, values):
        token = values.get("GITHUB_COPILOT_TOKEN") or os.getenv("GITHUB_COPILOT_TOKEN")
        if not token:
            raise ValueError(
                "GITHUB_COPILOT_TOKEN is required in config or environment variables."
            )
        values["GITHUB_COPILOT_TOKEN"] = token.strip()
        return values


settings = Settings()
