import os
from pathlib import Path

import pytest

from xpath_checker import fsutil


def test_write_creates_parents_and_uses_lf_line_endings(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "file.txt"

    fsutil.write_text_atomic(path, "one\ntwo")

    assert path.read_bytes() == b"one\ntwo"


def test_failed_replace_keeps_the_old_file_and_removes_the_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "target.txt"
    path.write_text("old", encoding="utf-8")

    def fail_replace(source: object, destination: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(fsutil.os, "replace", fail_replace)

    with pytest.raises(OSError, match="disk full"):
        fsutil.write_text_atomic(path, "new")

    assert path.read_text(encoding="utf-8") == "old"
    assert not list(tmp_path.glob(".*.tmp"))


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions only")
def test_new_files_are_readable_and_existing_modes_are_preserved(tmp_path: Path) -> None:
    path = tmp_path / "file.txt"

    fsutil.write_text_atomic(path, "first")
    assert path.stat().st_mode & 0o044 == 0o044

    os.chmod(path, 0o600)
    fsutil.write_text_atomic(path, "second")
    assert path.stat().st_mode & 0o777 == 0o600
