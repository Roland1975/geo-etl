# tests/global_arc/test_GLOBAL_ARC_25_ini_format.py
# VERSION ID: 09

import pytest
from pathlib import Path
from config.settings import load_config


def _has_inline_comment(line: str) -> bool:
    """
    Detects unquoted ';' or '#' characters on non-comment INI lines.
    """
    in_single = False
    in_double = False
    for ch in line:
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch in (";", "#") and not in_single and not in_double:
            return True
    return False


def test_GLOBAL_ARC_25_ini_inline_comments_parsing(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-25] Strict Configuration Enforcement.
    Validates that inline comments (; or #) are correctly parsed and stripped
    from INI values by the load_config dictionary factory without corrupting data types.
    """
    ini_file = tmp_path / "00_test_comments.ini"

    ini_content = """[stage_test]
# Full comment line
enabled = True ; Activated parameter with space
is_valid = False#Deactivated parameter attached to hash
max_threads = 8 ; Resolution with 8 threads
resolutions = [8, 9, 10] ; Array with comment
name = "Uccle" # Comment after quotes
"""
    ini_file.write_text(ini_content, encoding="utf-8")

    config = load_config(ini_dir_name=tmp_path.as_posix())

    assert config["stage_test.enabled"] is True, "Inline comment disrupted True boolean parsing."
    assert config["stage_test.is_valid"] is False, "Inline comment disrupted False boolean parsing (no space)."
    assert config["stage_test.max_threads"] == 8, "Inline comment disrupted Integer parsing."
    assert config["stage_test.resolutions"] == [8, 9, 10], "Inline comment disrupted List parsing."
    assert config["stage_test.name"] == "Uccle", "Inline comment disrupted String parsing."


def test_GLOBAL_ARC_25_physical_ini_no_inline_comments() -> None:
    """
    [GLOBAL-ARC-25] Physical INI Integrity (NO_INLINE_COMMENTS_INI).
    Scans all config/ini/*.ini files to ensure no inline comments (; or #) exist on declaration or value lines.
    """
    ini_dir = Path("config/ini")
    ini_files = sorted(ini_dir.glob("*.ini"))
    assert len(ini_files) > 0, "No INI files found in config/ini/."

    violations = []
    for ini_file in ini_files:
        for line_no, raw_line in enumerate(ini_file.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith(";") or stripped.startswith("#"):
                continue
            if _has_inline_comment(stripped):
                violations.append(f"{ini_file.as_posix()}:{line_no}: {stripped}")

    if violations:
        pytest.fail(
            "[GLOBAL-ARC-25] Inline comment violation detected in physical INI files:\n"
            + "\n".join(violations)
        )