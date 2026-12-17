"""Read the project .env as data. Never source it in a shell or pass secrets to Vite."""
import os
from pathlib import Path
import shlex

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
LAUNCH_KEYS = (
    "BACKEND_HOST", "BACKEND_PORT", "FRONTEND_HOST", "FRONTEND_PORT",
    "BACKEND_PROXY_TARGET", "VITE_API_BASE_URL", "START_TIMEOUT", "STOP_TIMEOUT",
    "QA_RUNTIME_DIR", "QA_DB_MODE",
)


def load_settings(path=ENV_FILE):
    settings = {}
    if path.is_file():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, raw = line.partition("=")
            key = key.strip()
            try:
                values = shlex.split(raw, comments=True)
            except ValueError:
                raise RuntimeError(f".env 第 {number} 行引号不完整") from None
            if not sep or not key.isidentifier() or len(values) > 1:
                raise RuntimeError(f".env 第 {number} 行格式错误，请使用 KEY=value，含空格的值请加引号")
            if values and values[0]:
                settings[key] = values[0]
    settings.update(os.environ)
    return settings


def launch_settings(settings):
    return {key: settings[key] for key in LAUNCH_KEYS if settings.get(key)}


if __name__ == "__main__":
    # Only these non-sensitive settings may be exported by scripts/common.sh.
    for key, value in launch_settings(load_settings()).items():
        if "\n" in value or "\r" in value:
            raise SystemExit(f"{key} 不能包含换行")
        print(f"{key}={value}")
