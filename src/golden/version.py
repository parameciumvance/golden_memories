"""版本號：部署時的 git tag 名稱。

取得順序：環境變數 GOLDEN_VERSION（Docker 映像檔，CI 以 tag 名稱傳入）→ git describe
（開發環境）→ "dev"。行程內只取一次。鏡像 ../gash_card_battle 的 src/gash/version.py。
"""

from __future__ import annotations

import os
import subprocess
from functools import lru_cache

from .paths import app_root

ENV_VERSION = "GOLDEN_VERSION"


@lru_cache(maxsize=1)
def app_version() -> str:
    env = os.environ.get(ENV_VERSION, "").strip()
    if env:
        return env
    try:
        out = subprocess.run(
            ["git", "describe", "--tags", "--always", "--dirty"],
            cwd=app_root(),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "dev"
