
import os
from dataclasses import dataclass
from urllib.parse import urlparse


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    proxy_port: int
    backend_url: str
    backend_timeout_s: float
    static_dir: str = None


def load_config():

    port = os.getenv("PROXY_PORT", "8080")

    backend_url = os.getenv(
        "BACKEND_URL",
        "http://127.0.0.1:8081"
    )

    timeout = os.getenv("BACKEND_TIMEOUT_S", "3")

    static_dir = os.getenv("STATIC_DIR")

    try:
        port = int(port)
    except ValueError:
        raise ConfigError("PROXY_PORT must be an integer")

    if not 1 <= port <= 65535:
        raise ConfigError("Invalid proxy port")

    try:
        timeout = float(timeout)
    except ValueError:
        raise ConfigError("BACKEND_TIMEOUT_S must be a number")

    if timeout <= 0:
        raise ConfigError("Timeout must be greater than zero")

    parsed = urlparse(backend_url)

    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ConfigError("Invalid BACKEND_URL")

    return Config(
        proxy_port=port,
        backend_url=backend_url.rstrip("/"),
        backend_timeout_s=timeout,
        static_dir=static_dir
    )
