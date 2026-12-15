import os
from dataclasses import dataclass, field


def _flag(name: str) -> bool:
    return os.environ.get(name, "0").lower() in ("1", "true", "yes")


@dataclass
class Settings:
    region: str = field(default_factory=lambda: os.environ.get("APP_REGION", "eu-west-1"))
    public_url: str = field(default_factory=lambda: os.environ.get("APP_URL", "https://shop.example.com"))
    workers: int = field(default_factory=lambda: int(os.environ.get("APP_WORKERS", "4")))
    request_timeout: float = field(default_factory=lambda: float(os.environ.get("APP_TIMEOUT", "30")))
    smtp_host: str = field(default_factory=lambda: os.environ.get("SMTP_HOST", "smtp.example.com"))
    smtp_user: str = field(default_factory=lambda: os.environ.get("SMTP_USER", "shop"))
    smtp_password: str = field(default_factory=lambda: os.environ.get("SMTP_PASSWORD", ""))
    cdn_api_token: str = field(default_factory=lambda: os.environ.get("CDN_API_TOKEN", ""))
    maintenance: bool = field(default_factory=lambda: _flag("APP_MAINTENANCE"))
    new_checkout: bool = field(default_factory=lambda: _flag("APP_NEW_CHECKOUT"))
