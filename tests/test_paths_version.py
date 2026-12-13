"""Task 1.2 驗證：paths 的路徑解析與 version 的回退順序。"""

from __future__ import annotations

from pathlib import Path

from golden import paths, version


def test_app_root_contains_src_golden():
    root = paths.app_root()
    assert (root / "src" / "golden" / "paths.py").is_file()


def test_frontend_and_data_dirs():
    root = paths.app_root()
    assert paths.frontend_dir() == root / "frontend"
    assert paths.data_dir() == root / "data"


def test_resolve_assets_env_takes_priority(tmp_path: Path):
    cards = tmp_path / "cards"
    cards.mkdir()
    info = paths.resolve_assets({paths.ENV_ASSETS: str(tmp_path)})
    assert info.dir == tmp_path
    assert info.installed is True


def test_resolve_assets_env_missing_dir_not_installed(tmp_path: Path):
    info = paths.resolve_assets({paths.ENV_ASSETS: str(tmp_path / "nope")})
    assert info.installed is False


def test_resolve_assets_default_to_repo_frontend():
    info = paths.resolve_assets({})
    assert info.dir == paths.frontend_dir() / "assets"


def test_version_env_first():
    version.app_version.cache_clear()
    import os

    old = os.environ.get(version.ENV_VERSION)
    os.environ[version.ENV_VERSION] = "v9.9.9"
    try:
        assert version.app_version() == "v9.9.9"
    finally:
        version.app_version.cache_clear()
        if old is None:
            del os.environ[version.ENV_VERSION]
        else:
            os.environ[version.ENV_VERSION] = old


def test_version_falls_back_to_string():
    version.app_version.cache_clear()
    import os

    old = os.environ.get(version.ENV_VERSION)
    if old is not None:
        del os.environ[version.ENV_VERSION]
    try:
        v = version.app_version()
        assert isinstance(v, str) and v  # git describe 或 "dev"，恆為非空字串
    finally:
        version.app_version.cache_clear()
        if old is not None:
            os.environ[version.ENV_VERSION] = old
