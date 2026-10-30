# tools/mixins/toggle_aliases/mixin_alias_parser.py
# VERSION ID: 01

from typing import Any, List, Set, Tuple


class AliasParserMixin:
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-31] Combinatory DAG stage selector parser mixin."""

    @staticmethod
    def _normalize_execution_order(execution_order: List[Any]) -> List[Tuple[int, str]]:
        return [
            (int(entry["idx"]), str(entry["id"])) if isinstance(entry, dict) else (pos, str(entry))
            for pos, entry in enumerate(execution_order)
        ]

    @classmethod
    def parse_aliases(cls, aliases_str: str, execution_order: List[Any]) -> Set[str]:
        normalized = cls._normalize_execution_order(execution_order)
        idx_to_id = {idx: dag_id for idx, dag_id in normalized}
        valid_ids = {dag_id for _, dag_id in normalized}
        active: Set[str] = set()

        for raw_part in aliases_str.split(","):
            part = raw_part.strip()
            if not part:
                continue
            if "-" in part and all(tok.strip().isdigit() for tok in part.split("-", 1)):
                start_str, end_str = part.split("-", 1)
                start, end = int(start_str.strip()), int(end_str.strip())
                active.update(dag_id for idx, dag_id in normalized if start <= idx <= end)
            elif part.isdigit():
                target_idx = int(part)
                if target_idx in idx_to_id:
                    active.add(idx_to_id[target_idx])
            elif part in valid_ids:
                active.add(part)
            else:
                print(f"⚠️ Warning: Stage '{part}' not found in DAG execution_order.")
        return active