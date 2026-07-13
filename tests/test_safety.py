from pathlib import Path

import pytest

from cleanapp.safety import UnsafePathError, validate_deletion


@pytest.mark.parametrize("value", ["/", "/System", "/usr", "/Applications", "~", "~/.config"])
def test_protected_paths_are_rejected(value: str) -> None:
    with pytest.raises(UnsafePathError):
        validate_deletion(Path(value))


def test_specific_user_path_is_allowed(tmp_path: Path) -> None:
    assert validate_deletion(tmp_path / "app-data") == (tmp_path / "app-data").resolve()


def test_wildcards_are_rejected_at_deletion_boundary() -> None:
    with pytest.raises(UnsafePathError):
        validate_deletion(Path("~/Library/Caches/vendor.*"))


def test_symlink_path_is_not_replaced_with_target(tmp_path: Path) -> None:
    target = tmp_path / "target.txt"
    target.write_text("safe", encoding="utf-8")
    link = tmp_path / "link.txt"
    link.symlink_to(target)
    assert validate_deletion(link) == link.absolute()
