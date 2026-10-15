# tests/global_arc/test_GLOBAL_ARC_25_ini_format.py
# VERSION ID: 08
import pytest
from pathlib import Path
from config.settings import load_config

def test_GLOBAL_ARC_25_ini_inline_comments_parsing(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-25] Strict Configuration Enforcement.
    Validates that inline comments (; or #) are correctly parsed and stripped
    from INI values by the load_config dictionary factory without corrupting data types.
    """
    ini_file = tmp_path / "00_test_comments.ini"
    
    ini_content = """[step_test]
# Ligne de commentaire complète
enabled = True ; Paramètre activé avec espace
is_valid = False#Paramètre désactivé collé au dièse
max_threads = 8 ; Résolution à 8 threads
resolutions = [8, 9, 10] ; Tableau avec commentaire
name = "Uccle" # Commentaire après guillemets
"""
    ini_file.write_text(ini_content, encoding="utf-8")
    
    # By passing an absolute path to ini_dir_name, pathlib.Path(__file__).parent / abs_path
    # evaluates directly to abs_path, bypassing the default 'config/ini' lookup.
    config = load_config(ini_dir_name=tmp_path.as_posix())
    
    # Assertions on Boolean parsing
    assert config["step_test.enabled"] is True, "Inline comment disrupted True boolean parsing."
    assert config["step_test.is_valid"] is False, "Inline comment disrupted False boolean parsing (no space)."
    
    # Assertions on Integer parsing
    assert config["step_test.max_threads"] == 8, "Inline comment disrupted Integer parsing."
    
    # Assertions on List (ast.literal_eval) parsing
    assert config["step_test.resolutions"] == [8, 9, 10], "Inline comment disrupted List parsing."
    
    # Assertions on String parsing
    assert config["step_test.name"] == "Uccle", "Inline comment disrupted String parsing."