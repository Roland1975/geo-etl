# tools/patch_namespaces.py
import os
from pathlib import Path

mapping = {
    "step_0.": "alias_mapping.",
    "step_1.": "alias_indexing.",
    "step_2.": "alias_filtering.",
    "step_3.": "alias_feature_store.",
    "step_4.": "alias_routing.",
    "step_5.": "alias_metrics.",
    "step_6.": "alias_topology.",
    "step_99.": "alias_qa."
}

print("🔍 Hunting for legacy 'step_X.' namespaces in codebase...")
for directory in ["core", "executors", "steps"]:
    dir_path = Path(directory)
    if not dir_path.exists():
        continue
    for path in dir_path.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        original = text
        for old, new in mapping.items():
            # Specifically targeting dictionary lookups (e.g., config["step_4.key"])
            text = text.replace(f'"{old}', f'"{new}')
            text = text.replace(f"'{old}", f"'{new}")
        if text != original:
            path.write_text(text, encoding="utf-8")
            print(f"✅ Patched: {path.as_posix()}")
print("🚀 All legacy namespaces successfully migrated to DAG aliases!")