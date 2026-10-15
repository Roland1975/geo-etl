# tests/global_arc/test_GLOBAL_ARC_30_ssot_yaml_syntax.py
# VERSION ID: 02

import pytest
import yaml
from pathlib import Path
from steps.utils_audit import _sanitize_for_yaml

def test_GLOBAL_ARC_30_yaml_syntax_integrity() -> None:
    """
    [GLOBAL-ARC-30] Contract-Driven Runtime (Meta-Test).
    Vérifie que TOUS les fichiers YAML (SSOT, Specs, Pipelines) du projet
    sont syntaxiquement valides et peuvent être ingérés par `yaml.safe_load`.
    Prévient les crashs fatals (ex: yaml.scanner.ScannerError) dus à des 
    guillemets non fermés ou des blocs multilignes mal formatés.
    """
    yaml_dirs = [Path("config/contracts"), Path("docs")]
    
    yaml_files = []
    for d in yaml_dirs:
        if d.exists():
            yaml_files.extend(list(d.rglob("*.yaml")))
            
    assert len(yaml_files) > 0, "Aucun fichier YAML trouvé pour l'audit."
    
    violations = []
    for yf in yaml_files:
        try:
            with open(yf, 'r', encoding='utf-8') as f:
                yaml.safe_load(f)
        except Exception as e:
            violations.append(f"- {yf.as_posix()}:\n  {str(e).strip()}")
            
    if violations:
        violation_str = "\n\n".join(violations)
        pytest.fail(f"[GLOBAL-ARC-30] Violation de syntaxe YAML détectée !\n"
                    f"Les fichiers suivants sont corrompus et feront crasher la pipeline :\n"
                    f"{violation_str}")

def test_GLOBAL_ARC_30_yaml_sanitization_integrity() -> None:
    """
    [GLOBAL-ARC-30] Serialization Vulnerability Shield.
    Tests the recursive sanitizer to ensure DuckDB/NumPy native types 
    (like unexpected tuples, sets, or custom scalars) are safely cast to 
    standard Python primitives before the yaml.dump execution.
    """
    class MockDuckDBScalar:
        def item(self):
            return 42

    raw_duckdb_extract = {
        "tuple_key": (1, 2, 3),
        "set_key": {"alpha", "beta"},
        "nested_struct": [
            {"custom_scalar": MockDuckDBScalar()}, 
            (4.5, 6.7)
        ]
    }

    sanitized = _sanitize_for_yaml(raw_duckdb_extract)

    # 1. Structural assertions
    assert isinstance(sanitized["tuple_key"], list), "Tuples must be cast to lists."
    assert isinstance(sanitized["set_key"], list), "Sets must be cast to lists."
    assert isinstance(sanitized["nested_struct"][0]["custom_scalar"], int), "Scalars must be cast to primitives via .item()."
    assert sanitized["nested_struct"][0]["custom_scalar"] == 42
    assert isinstance(sanitized["nested_struct"][1], list), "Nested tuples must be cast to lists."

    # 2. Serialization execution validation
    try:
        yaml_str = yaml.dump(sanitized)
        assert "42" in yaml_str, "YAML dump failed to capture the extracted scalar value."
    except Exception as e:
        pytest.fail(f"[GLOBAL-ARC-30] YAML Serialization Vulnerability triggered despite sanitization: {e}")