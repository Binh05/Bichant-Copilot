import asyncio
import os
import stat
from pathlib import Path

import pytest

from app.core.exceptions import AppException, ErrorCode
from app.platform.storage.local import (
    LocalFileStorage,
    is_owned_directory,
    is_private_file,
    is_private_mode,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"payload"
posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")


def storage_for(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path / "root")


def make_stat(mode: int, uid: int = 1000) -> os.stat_result:
    return os.stat_result((mode, 1, 1, 1, uid, 1000, 0, 0, 0, 0))


def enforce_posix_rules_with_foreign_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.platform.storage.local._ENFORCE_POSIX_PERMISSIONS", True)
    monkeypatch.setattr(os, "geteuid", lambda: 4242, raising=False)
    monkeypatch.setattr(os, "fchmod", lambda *_: None, raising=False)


def test_private_mode_accepts_only_owner_only_modes() -> None:
    assert is_private_mode(make_stat(stat.S_IFDIR | 0o700))
    assert is_private_mode(make_stat(stat.S_IFREG | 0o600))
    assert not is_private_mode(make_stat(stat.S_IFDIR | 0o750))
    assert not is_private_mode(make_stat(stat.S_IFREG | 0o604))
    assert not is_private_mode(make_stat(stat.S_IFREG | 0o660))


def test_ownership_helpers_reject_foreign_owner_and_wrong_type() -> None:
    assert is_owned_directory(make_stat(stat.S_IFDIR | 0o700, uid=7), 7)
    assert not is_owned_directory(make_stat(stat.S_IFDIR | 0o700, uid=8), 7)
    assert not is_owned_directory(make_stat(stat.S_IFREG | 0o700, uid=7), 7)
    assert is_private_file(make_stat(stat.S_IFREG | 0o600, uid=7), 7)
    assert not is_private_file(make_stat(stat.S_IFREG | 0o600, uid=8), 7)
    assert not is_private_file(make_stat(stat.S_IFREG | 0o640, uid=7), 7)
    assert not is_private_file(make_stat(stat.S_IFLNK | 0o600, uid=7), 7)


def test_binary_payload_round_trips_without_newline_translation(tmp_path: Path) -> None:
    storage = storage_for(tmp_path)
    payload = b"\x89PNG\r\n\x1a\n\r\n\n\x00\r" * 64

    key = asyncio.run(storage.put("evidence", payload, "png"))

    assert (tmp_path / "root" / key).read_bytes() == payload
    assert asyncio.run(storage.read(key)) == payload


@posix_only
def test_root_prefix_directory_and_files_are_owner_only(tmp_path: Path) -> None:
    storage = storage_for(tmp_path)

    key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))

    root = tmp_path / "root"
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert stat.S_IMODE((root / "evidence").stat().st_mode) == 0o700
    assert stat.S_IMODE((root / key).stat().st_mode) == 0o600


@posix_only
def test_permissive_existing_root_is_tightened_before_writing(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    os.chmod(root, 0o755)

    asyncio.run(LocalFileStorage(root).put("evidence", PNG_BYTES, "png"))

    assert stat.S_IMODE(root.stat().st_mode) == 0o700


@posix_only
def test_group_readable_object_is_refused_on_read(tmp_path: Path) -> None:
    storage = storage_for(tmp_path)
    key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    os.chmod(tmp_path / "root" / key, 0o640)

    with pytest.raises(AppException) as captured:
        asyncio.run(storage.read(key))

    assert captured.value.code == ErrorCode.STORAGE_UNAVAILABLE


@posix_only
def test_symlinked_object_is_refused_on_read(tmp_path: Path) -> None:
    storage = storage_for(tmp_path)
    key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG_BYTES)
    os.chmod(outside, 0o600)
    target = tmp_path / "root" / key
    target.unlink()
    target.symlink_to(outside)

    with pytest.raises(AppException) as captured:
        asyncio.run(storage.read(key))

    assert captured.value.code == ErrorCode.STORAGE_UNAVAILABLE


def test_write_fails_closed_when_root_is_not_owned_by_the_service_user(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enforce_posix_rules_with_foreign_owner(monkeypatch)

    with pytest.raises(AppException) as captured:
        asyncio.run(storage_for(tmp_path).put("evidence", PNG_BYTES, "png"))

    assert captured.value.code == ErrorCode.STORAGE_UNAVAILABLE
    assert [path for path in (tmp_path / "root").rglob("*") if path.is_file()] == []


def test_read_fails_closed_when_root_is_not_owned_by_the_service_user(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = storage_for(tmp_path)
    key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    enforce_posix_rules_with_foreign_owner(monkeypatch)

    with pytest.raises(AppException) as captured:
        asyncio.run(storage.read(key))

    assert captured.value.code == ErrorCode.STORAGE_UNAVAILABLE
    assert key not in str(captured.value.details)


def test_delete_still_works_when_permission_checks_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = storage_for(tmp_path)
    key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    enforce_posix_rules_with_foreign_owner(monkeypatch)

    asyncio.run(storage.delete(key))

    assert not (tmp_path / "root" / key).exists()
