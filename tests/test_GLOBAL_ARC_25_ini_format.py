# tests/test_GLOBAL_ARC_25_ini_format.py
# VERSION ID: 02
import pytest
from pathlib import Path

def test_GLOBAL_ARC_25_no_inline_comments() -> None:
    """
    [GLOBAL-ARC-25] Strict INI Formatting (Anti-Inline Comments).
    Meta-test checking all physical INI files to ensure no comments are placed
    on the same line as a configuration variable.
    """
    ini_dir = Path("config/ini")
    if not ini_dir.exists():
        return
        
    violations = []
    
    for ini_file in ini_dir.glob("*.ini"):
        lines = ini_file.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            # Bypass full-line comments and empty lines
            if not line.strip() or line.strip().startswith(";") or line.strip().startswith("#"):
                continue
                
            # If the line defines a parameter (contains '=')
            if "=" in line:
                key, val = line.split("=", 1)
                
                # Check for inline comments in the value part.
                # Exception: JSON strings containing URL ports (e.g. http://mock:80) or hex codes are safe, 
                # but standard INI values shouldn't use ; or #
                if ";" in val or "#" in val:
                    # Ignore pure JSON dictionaries or lists which might legally contain # (e.g. hex colors)
                    if not val.strip().startswith("{") and not val.strip().startswith("["):
                        violations.append(f"{ini_file.name} (Ligne {i+1}): {line.strip()}")

    if violations:
        violation_str = "\n".join(violations)
        pytest.fail(f"[GLOBAL-ARC-25] INI Formatting Violation!\n"
                    f"Inline comments are strictly forbidden to prevent parsing collisions.\n"
                    f"Move the comments to the line above the parameter.\n"
                    f"Violations found in:\n{violation_str}")