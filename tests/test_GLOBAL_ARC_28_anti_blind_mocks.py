# tests/test_GLOBAL_ARC_28_anti_blind_mocks.py
# VERSION ID: TST53
import pytest
import re
from pathlib import Path

def test_GLOBAL_ARC_28_strict_mock_compliance() -> None:
    """
    [GLOBAL-ARC-28] SSOT-Driven Mocks Enforcement (Meta-Test).
    Scans all test files dynamically to ensure developers (or AI) do not bypass the 
    ContractMockBuilder by writing raw SQL table creations or direct COPY SELECTs.
    """
    tests_dir = Path("tests")
    
    # [BUGFIX] Regex durcie : intercepte TOUT "CREATE TABLE" ou "CREATE TEMP TABLE", 
    # peu importe le nom de la table (plus de faille via "test_...").
    forbidden_patterns = [
        re.compile(r"CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?TABLE\s+", re.IGNORECASE),
        re.compile(r"COPY\s*\(\s*SELECT", re.IGNORECASE)
    ]
    
    # utils_mock.py is the Factory. test_GLOBAL_ARC_14 is whitelisted because it 
    # explicitly clones a valid ContractMockBuilder table to test the Empty State.
    allowed_files = {"utils_mock.py", "test_GLOBAL_ARC_14_empty_states.py", "test_GLOBAL_ARC_28_anti_blind_mocks.py"}
    
    violations = []
    
    for py_file in tests_dir.rglob("*.py"):
        if py_file.name in allowed_files:
            continue
            
        lines = py_file.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            # Ignore comments
            if line.strip().startswith("#"):
                continue
                
            for pattern in forbidden_patterns:
                if pattern.search(line):
                    violations.append(f"{py_file.name} (Ligne {i+1}): {line.strip()}")
                    
    if violations:
        violation_str = "\n".join(violations)
        pytest.fail(f"[GLOBAL-ARC-28] Blind Mock Violation!\n"
                    f"Raw SQL mock generation detected. You MUST use ContractMockBuilder to inherit the YAML SSOT.\n"
                    f"Violations found in:\n{violation_str}")