# tools/base_tool.py

from datetime import datetime
import hashlib, json, logging, os, re, subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from config.settings import CONFIG, StrictConfig

logger = logging.getLogger(__name__)
BRUSSELS_TZ = ZoneInfo("Europe/Brussels")
_DOC_VER_RE = re.compile(r"^v\d+\.\d+$")
_GIT_BUILD_ID_RE = re.compile(r"^(?:\[)?(b\d+-lot\d+\.\d+)(?:\])?(?::|\s|$)")
_LOT_SUFFIX_RE = re.compile(r"_lot(\d+)(?:\.(\d+))?$")


def now_brussels(ts: Optional[float] = None) -> datetime:
    """[GLOBAL-ARC-46] [GLOBAL-ARC-31] Returns current or epoch datetime in Europe/Brussels (CET/CEST)."""
    return datetime.now(BRUSSELS_TZ) if ts is None else datetime.fromtimestamp(ts, tz=BRUSSELS_TZ)


def format_ascii_table(headers: Tuple[str, ...], rows: List[Tuple[str, ...]]) -> str:
    """[GLOBAL-ARC-31] Formats an aligned ASCII table from column headers and string rows."""
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    lines = [sep, "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |", sep]
    lines.extend("| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))) + " |" for row in rows)
    lines.append(sep)
    return "\n".join(lines)


def get_latest_doc_version(docs_dir: Path = Path("docs")) -> str:
    """[GLOBAL-ARC-31] Resolves the active documentation version directory ('ssot' or latest vX.Y)."""
    if not docs_dir.exists():
        return "v0.00"
    if (docs_dir / "ssot").is_dir():
        return "ssot"
    versions = sorted(
        [d.name for d in docs_dir.iterdir() if d.is_dir() and _DOC_VER_RE.match(d.name)],
        key=lambda v: [int(x) for x in v.lstrip("v").split(".")],
    )
    return versions[-1] if versions else "v0.00"


def resolve_ssot_dir(root_dir: Path = Path(".")) -> Path:
    """[GLOBAL-ARC-31] Resolves the SSOT documentation directory under root_dir/docs."""
    docs_dir = Path(root_dir) / "docs"
    ssot_dir = docs_dir / "ssot"
    if ssot_dir.is_dir():
        return ssot_dir
    if docs_dir.is_dir():
        versions = sorted(
            [d.name for d in docs_dir.iterdir() if d.is_dir() and _DOC_VER_RE.match(d.name)],
            key=lambda v: [int(x) for x in v.lstrip("v").split(".")],
        )
        if versions:
            return docs_dir / versions[-1]
    return ssot_dir


def resolve_current_build_id(root_dir: Path = Path("."), batch_dir: Optional[Path] = None) -> str:
    """[GLOBAL-ARC-31] [TOOL-DEVEX-07] Resolves current build_id (env > batch_plan > queue > git > b0-lot0.0)."""
    env_bid = os.environ.get("GEO_ETL_BUILD_ID", "").strip()
    if env_bid:
        return env_bid
    if batch_dir is not None:
        plan_path = Path(batch_dir) / "batch_plan.yaml"
        if plan_path.is_file():
            try:
                plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
                if isinstance(plan, dict) and (plan_bid := str(plan.get("build_id") or "").strip()):
                    return plan_bid
            except (OSError, yaml.YAMLError):
                pass
    q_path = Path(root_dir) / "data/batches/batch_queue.parquet"
    if q_path.is_file():
        try:
            rows: List[Dict[str, Any]] = pq.read_table(q_path).to_pylist()
            sorted_rows = sorted(
                rows,
                key=lambda r: (float(r.get("queue_rank") or 0.0), int(r.get("lot") or 0), int(r.get("lot_minor") or 0), str(r.get("queued_at") or ""), str(r.get("batch_id") or "")),
            )
            selected: Optional[Tuple[int, Dict[str, Any]]] = None
            if batch_dir is not None:
                b_name = Path(batch_dir).name
                selected = next(((idx, r) for idx, r in enumerate(sorted_rows, start=1) if str(r.get("batch_id") or "") == b_name), None)
            if selected is None:
                running = [(i, r) for i, r in enumerate(sorted_rows, start=1) if str(r.get("status") or "") == "RUNNING"]
                done = [(i, r) for i, r in enumerate(sorted_rows, start=1) if str(r.get("status") or "") == "DONE"]
                selected = running[-1] if running else (done[-1] if done else None)
            if selected is not None:
                rank, row = selected
                if existing_bid := str(row.get("build_id") or "").strip():
                    return existing_bid
                lot_raw, minor_raw = row.get("lot"), row.get("lot_minor")
                lot_num = int(lot_raw) if lot_raw is not None and str(lot_raw).strip() != "" else 0
                lot_min = int(minor_raw) if minor_raw is not None and str(minor_raw).strip() != "" else 0
                if lot_num == 0 and (m_lot := _LOT_SUFFIX_RE.search(str(row.get("batch_id") or ""))):
                    lot_num, lot_min = int(m_lot.group(1)), int(m_lot.group(2) or 0)
                return f"b{rank}-lot{lot_num}.{lot_min}"
        except (OSError, pa.ArrowInvalid, ValueError, KeyError, TypeError):
            pass
    try:
        proc = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=str(root_dir), capture_output=True, text=True, timeout=5, check=False)
        if proc.returncode == 0 and (m_git := _GIT_BUILD_ID_RE.match(proc.stdout.strip())):
            return m_git.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return "b0-lot0.0"


class BaseCLITool:
    """
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [TOOL-DEVEX-01], [TOOL-DEVEX-02], [TOOL-DEVEX-03], [TOOL-DEVEX-04], [TOOL-DEVEX-05],
    [TOOL-DEVEX-06], [TOOL-DEVEX-07], [TOOL-DEVEX-08], [TOOL-DEVEX-09], [TOOL-DEVEX-10], [TOOL-DEVEX-11], [TOOL-DEVEX-12],
    [TOOL-DEVEX-13], [TOOL-DEVEX-14], [TOOL-DEVEX-15] & [TOOL-DEVEX-16]
    Base OOP CLI Tool centralizing root directory resolution, StrictConfig binding, doc version discovery, and atomic IO/SHA-256 helpers.
    """
    def __init__(
        self,
        root_dir: Path = Path("."),
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.root_dir: Path = root_dir
        self.config: StrictConfig = (
            config
            if isinstance(config, StrictConfig)
            else StrictConfig(config if config is not None else CONFIG)
        )

    def get_latest_version(self) -> str:
        return get_latest_doc_version(self.root_dir / "docs")

    def resolve_ssot_dir(self) -> Path:
        return resolve_ssot_dir(self.root_dir)

    def get_current_build_id(self, batch_dir: Optional[Path] = None) -> str:
        return resolve_current_build_id(self.root_dir, batch_dir=batch_dir)

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        return None

    @staticmethod
    def atomic_write_text(path: Path, content: str, rule_tag: str = "[GLOBAL-ARC-31]") -> None:
        """[GLOBAL-ARC-31] [GLOBAL-ARC-27] Atomically writes UTF-8 text via pid-scoped temp file and os.replace."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / f".{path.name}.tmp.{os.getpid()}"
        try:
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, path)
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            logger.error(f"{rule_tag} [GLOBAL-ARC-27] Failed atomic write {path}: {exc}")
            raise RuntimeError(f"{rule_tag} [GLOBAL-ARC-27] Failed atomic write {path}: {exc}") from exc

    @classmethod
    def atomic_write_json(cls, path: Path, payload: Any, rule_tag: str = "[GLOBAL-ARC-31]") -> None:
        """[GLOBAL-ARC-31] [GLOBAL-ARC-27] Atomically writes deterministic sorted-key JSON via atomic_write_text."""
        cls.atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n", rule_tag=rule_tag)

    @staticmethod
    def sha256_file(path: Path, chunk_size: int = 1048576) -> str:
        """[GLOBAL-ARC-31] Computes streamed SHA-256 hex digest of a binary file."""
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(chunk_size), b""):
                h.update(chunk)
        return h.hexdigest()