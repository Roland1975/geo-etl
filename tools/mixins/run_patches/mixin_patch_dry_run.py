# tools/mixins/run_patches/mixin_patch_dry_run.py
# VERSION ID: 02

from pathlib import Path
import subprocess
from typing import Any, Dict, List, Optional, Tuple


class PatchDryRunMixin:
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-27] Queries active Git branch and executes a 100% in-memory
    Dry-Run verifying unique patch occurrences before any disk write.
    """

    @staticmethod
    def get_active_git_branch(root_dir: Path) -> str:
        """1. Returns the active Git branch name without mutating or switching branches."""
        if not (root_dir / ".git").exists():
            return "no-git"
        res_cur = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=root_dir.as_posix(),
            capture_output=True,
            text=True,
            check=False,
        )
        return res_cur.stdout.strip() if res_cur.returncode == 0 and res_cur.stdout.strip() else "unknown"

    @staticmethod
    def simulate_operations_in_memory(
        root_dir: Path, operations: List[Dict[str, Any]]
    ) -> Tuple[Dict[str, Optional[str]], List[str], List[str]]:
        """
        1. Simulates write, patch, and delete_file operations in a virtual_fs dict.
        2. Enforces text.count(old) == 1 for every patch operation (Fail-Fast ValueError).
        3. Tracks pre-existing modified/deleted files vs newly created files for rollback.
        """
        virtual_fs: Dict[str, Optional[str]] = {}
        existing_touched: List[str] = []
        created_new: List[str] = []

        for idx, op in enumerate(operations):
            op_type = str(op["type"]).strip()
            rel_path = str(op["path"]).strip().lstrip("/")
            disk_path = root_dir / rel_path

            if rel_path not in virtual_fs:
                if disk_path.exists() and disk_path.is_file():
                    virtual_fs[rel_path] = disk_path.read_text(encoding="utf-8")
                    existing_touched.append(rel_path)
                else:
                    virtual_fs[rel_path] = None
                    if op_type != "delete_file":
                        created_new.append(rel_path)

            cur_content = virtual_fs[rel_path]
            if op_type == "write":
                if "content" not in op or not isinstance(op["content"], str):
                    raise ValueError(f"[GLOBAL-ARC-27] Op #{idx} ('write' on {rel_path}) missing str 'content'.")
                virtual_fs[rel_path] = op["content"]
            elif op_type == "patch":
                if cur_content is None:
                    raise FileNotFoundError(
                        f"[GLOBAL-ARC-27] Op #{idx} ('patch' on {rel_path}) failed: target file does not exist."
                    )
                old_block = op.get("old")
                new_block = op.get("new")
                if not isinstance(old_block, str) or not old_block or not isinstance(new_block, str):
                    raise ValueError(f"[GLOBAL-ARC-27] Op #{idx} ('patch' on {rel_path}) requires valid 'old'/'new'.")
                occ = cur_content.count(old_block)
                if occ != 1:
                    raise ValueError(
                        f"[GLOBAL-ARC-27] Patch Dry-Run Failed on '{rel_path}' (op #{idx}): "
                        f"expected 1 occurrence of old block, found {occ}."
                    )
                virtual_fs[rel_path] = cur_content.replace(old_block, new_block, 1)
            elif op_type == "delete_file":
                virtual_fs[rel_path] = None
            else:
                raise ValueError(f"[GLOBAL-ARC-27] Unknown operation type '{op_type}' on '{rel_path}'.")

        return virtual_fs, existing_touched, created_new
