from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

# 固定为「本仓库根目录」的 .env，避免从其它 cwd 启动 Uvicorn 时读到错误/示例 .env
_ROOT = Path(__file__).resolve().parent.parent
_ENV_FILE = _ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE if _ENV_FILE.is_file() else None,
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # 默认顺序下「系统/终端环境变量」会盖过 .env，易导致 IMAP_HOST 仍为 imap.example.com。
        # 本地开发以项目根目录 .env 为准：init → dotenv → env → secrets
        return init_settings, dotenv_settings, env_settings, file_secret_settings

    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""
    imap_folder: str = "INBOX"
    imap_mark_seen: bool = False
    # 单封 AI 摘要成功后是否将邮件移入该文件夹（归档）。Gmail 常见为 [Gmail]/All Mail 或留空仅标已读不移动
    imap_archive_folder: str = Field(default="", validation_alias=AliasChoices("IMAP_ARCHIVE_FOLDER"))

    database_url: str = "emails.db"

    # AI（OpenAI 兼容接口；密钥务必只放在 .env，勿提交）
    ai_api_key: str = Field(
        default="",
        validation_alias=AliasChoices(
            "AI_API_KEY",
            "OPENAI_API_KEY",
            "DEEPSEEK_API_KEY",
        ),
    )
    ai_base_url: str = Field(default="https://api.deepseek.com", validation_alias=AliasChoices("AI_BASE_URL"))
    ai_model: str = Field(default="deepseek-chat", validation_alias=AliasChoices("AI_MODEL"))

    @field_validator("ai_api_key", "ai_base_url", "ai_model", mode="before")
    @classmethod
    def strip_ai(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("imap_host", "imap_user", "imap_password", "imap_folder", "imap_archive_folder", mode="before")
    @classmethod
    def strip_spaces(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @property
    def db_path(self) -> Path:
        p = Path(self.database_url)
        if not p.is_absolute():
            p = Path(__file__).resolve().parent.parent / p
        return p


settings = Settings()
