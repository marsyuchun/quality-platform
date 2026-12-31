"""Check local preview settings before creating files or stopping a live backend."""

import os
from pathlib import Path


MAIN_RUNTIME = Path(__file__).resolve().parents[2] / ".runtime"


def check_local_preview(runtime_dir):
    if os.getenv("QA_DB_MODE") != "local" or os.getenv("QA_ALLOW_LOCAL_DB") != "1":
        raise ValueError("默认沿用已配置的 MySQL。未经明确授权禁止启动本地数据库，请查阅 AGENTS.md。")
    path = Path(runtime_dir)
    if not path.is_absolute() or path.resolve() == MAIN_RUNTIME.resolve():
        raise ValueError("本地预览需要独立的 QA_RUNTIME_DIR 绝对路径，不能复用主运行目录。")


if __name__ == "__main__":
    try:
        check_local_preview(os.getenv("QA_RUNTIME_DIR", ""))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
