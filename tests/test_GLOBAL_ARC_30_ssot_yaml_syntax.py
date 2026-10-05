# tests/test_GLOBAL_ARC_30_ssot_yaml_syntax.py
# VERSION ID: 01
import pytest
import yaml
from pathlib import Path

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