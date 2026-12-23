# tools/base_tool.py
"""[ORCH-ARC-01] [ORCH-BATCH-01] Autonomous CLI base tool, build-id resolvers, and atomic IO helpers."""

from datetime import datetime
import hashlib, json, logging, os, re, subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

if TYPE_CHECKING:
    from config.settings import StrictConfig

logger = logging.getLogger(__name__)
BRUSSELS_TZ = ZoneInfo("Europe/Brussels")
_OPTION1_LOT_RE = re.compile(r"^b\d{1,5}-lot(\d+)(?:\.(\d+))?(?:__|$)")
_LEGACY_LOT_RE = re.compile(r"_lot(\d+)(?:\.(\d+))?$")
_GIT_BUILD_ID_RE = re.compile(
    r"^(?:\[[a-z0-9_-]+\]\s+)?(?:\[)?(b\d{1,5}-lot\d+\.\d+(?:__[a-z0-9_-]+__\d{8}T\d{6})?)(?:\])?(?:\s+\[[a-z0-9_-]+\])?(?::|\s|$)"
)


def now_brussels(ts: Optional[float] = None) -> datetime:
    """[ORCH-ARC-01] Returns current or epoch datetime in Europe/Brussels timezone."""
    return datetime.now(BRUSSELS_TZ) if ts is None else datetime.fromtimestamp(ts, tz=BRUSSELS_TZ)


def resolve_orchestrator_root(root_dir: Optional[Path] = None) -> Path:
    """[ORCH-ARC-01] Resolves the autonomous orchestrator root directory."""
    return Path(root_dir).resolve() if root_dir is not None else Path(__file__).resolve().parent.parent


def resolve_repo_root(orchestrator_root: Optional[Path] = None, repo_root_rel: str = "..") -> Path:
    """[ORCH-ARC-01] Resolves the parent monorepo root relative to orchestrator root."""
    return (resolve_orchestrator_root(orchestrator_root) / repo_root_rel).resolve()


def format_build_id(rank: int, major: int, minor: int = 0) -> str:
    """[ORCH-BATCH-01] Formats a canonical zero-padded Option-1 build_id (b{:04d}-lot{major}.{minor})."""
    for label, val in (("rank", rank), ("major", major), ("minor", minor)):
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise ValueError(f"[ORCH-BATCH-01] {label} must be a non-negative non-bool integer, got {val!r}.")
    return f"b{rank:04d}-lot{major}.{minor}"


def parse_lot_from_name(name: str) -> Optional[Tuple[int, int]]:
    """[ORCH-BATCH-01] Parses (major, minor) from Option-1 (bXXXX-lotY.Z__*) or legacy (*_lotY.Z) names."""
    if not isinstance(name, str) or not (clean := name.strip()):
        return None
    if (m_opt := _OPTION1_LOT_RE.match(clean)) is not None:
        return (int(m_opt.group(1)), int(m_opt.group(2) or 0))
    if (m_leg := _LEGACY_LOT_RE.search(clean)) is not None:
        return (int(m_leg.group(1)), int(m_leg.group(2) or 0))
    return None


def resolve_current_build_id(root_dir: Optional[Path] = None, batch_dir: Optional[Path] = None) -> str:
    """[ORCH-BATCH-01] Resolves build_id anchored on repo_root (env > batch_plan > queue > git > b0000-lot0.0)."""
    if env_bid := os.environ.get("GEO_ETL_BUILD_ID", "").strip():
        return env_bid
    base_root = Path(root_dir).resolve() if root_dir is not None else resolve_repo_root()
    if batch_dir is not None and (plan_path := Path(batch_dir) / "batch_plan.yaml").is_file():
        try:
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            if isinstance(plan, dict) and (plan_bid := str(plan.get("build_id") or "").strip()):
                return plan_bid
        except (OSError, yaml.YAMLError):
            pass
    if (q_path := base_root / "data/batches/batch_queue.parquet").is_file():
        try:
            rows: List[Dict[str, Any]] = pq.read_table(q_path).to_pylist()
            sorted_rows = sorted(
                rows,
                key=lambda r: (
                    float(r.get("queue_rank") or 0.0), int(r.get("lot") or 0),
                    int(r.get("lot_minor") or 0), str(r.get("queued_at") or ""), str(r.get("batch_id") or ""),
                ),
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
                if lot_num == 0 and (parsed_lot := parse_lot_from_name(str(row.get("batch_id") or ""))) is not None:
                    lot_num, lot_min = parsed_lot
                return format_build_id(rank, lot_num, lot_min)
        except (OSError, pa.ArrowInvalid, ValueError, KeyError, TypeError):
            pass
    try:
        proc = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=str(base_root), capture_output=True, text=True, timeout=5, check=False)
        if proc.returncode == 0 and (m_git := _GIT_BUILD_ID_RE.match(proc.stdout.strip())):
            return m_git.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return format_build_id(0, 0, 0)


def format_ascii_table(headers: Tuple[str, ...], rows: List[Tuple[str, ...]]) -> str:
    """[ORCH-ARC-01] Formats a validated aligned ASCII table from headers and string rows."""
    if not headers:
        raise ValueError("[ORCH-ARC-01] Table headers must not be empty.")
    col_count = len(headers)
    for idx, row in enumerate(rows):
        if len(row) != col_count:
            raise ValueError(f"[ORCH-ARC-01] Row {idx} width mismatch: expected {col_count}, got {len(row)}.")
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    lines = [sep, "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(col_count)) + " |", sep]
    lines.extend("| " + " | ".join(row[i].ljust(widths[i]) for i in range(col_count)) + " |" for row in rows)
    lines.append(sep)
    return "\n".join(lines)


def sha256_file(path: Path, chunk_size: int = 1048576) -> str:
    """[ORCH-ARC-01] Computes streamed SHA-256 hex digest of an existing file."""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"[ORCH-ARC-01] Cannot compute SHA-256 for missing file: '{target.as_posix()}'.")
    digest = hashlib.sha256()
    with target.open("rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_text(path: Path, content: str, rule_tag: str = "[ORCH-ARC-01]") -> None:
    """[ORCH-ARC-01] Atomically writes UTF-8 text via PID-scoped temp file and os.replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.tmp.{os.getpid()}"
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, target)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        logger.error(f"[ORCH-ARC-01] {rule_tag} Failed atomic write '{target}': {exc}")
        raise RuntimeError(f"[ORCH-ARC-01] {rule_tag} Failed atomic write '{target}': {exc}") from exc


def atomic_write_json(path: Path, payload: Any, rule_tag: str = "[ORCH-ARC-01]") -> None:
    """[ORCH-ARC-01] Atomically writes deterministic sorted-key JSON via atomic_write_text."""
    atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n", rule_tag=rule_tag)


def resolve_ssot_dir(root_dir: Optional[Path] = None, ssot_dir: Optional[Path] = None) -> Path:
    """[ORCH-ARC-01] Resolves the SSOT directory from explicit ssot_dir or orchestrator_root/docs/ssot."""
    if ssot_dir is not None:
        cand = Path(ssot_dir)
        if not cand.is_dir():
            raise FileNotFoundError(f"[ORCH-ARC-01] Explicit ssot_dir does not exist: '{cand.as_posix()}'.")
        nested = cand / "docs/ssot"
        return nested if nested.is_dir() else cand
    return resolve_orchestrator_root(root_dir) / "docs/ssot"


class BaseCLITool:
    """[ORCH-ARC-01] Base OOP CLI tool providing root resolution, lazy StrictConfig, and atomic IO."""

    def __init__(
        self,
        orchestrator_root: Optional[Path] = None,
        repo_root: Optional[Path] = None,
        config: Optional[Dict[str, Any]] = None,
        ssot_dir: Optional[Path] = None,
        root_dir: Optional[Path] = None,
    ) -> None:
        chosen_root = orchestrator_root if orchestrator_root is not None else root_dir
        self.orchestrator_root: Path = resolve_orchestrator_root(chosen_root)
        self.repo_root: Path = Path(repo_root).resolve() if repo_root is not None else resolve_repo_root(self.orchestrator_root)
        self.root_dir: Path = self.orchestrator_root
        if ssot_dir is not None:
            cand_ssot = Path(ssot_dir)
            if not cand_ssot.is_dir():
                raise FileNotFoundError(f"[ORCH-ARC-01] Explicit ssot_dir does not exist: '{cand_ssot.as_posix()}'.")
            self.ssot_dir: Optional[Path] = cand_ssot
        else:
            self.ssot_dir = None
        self._config: Optional["StrictConfig"] = None
        self._raw_config: Optional[Dict[str, Any]] = config

    @property
    def config(self) -> "StrictConfig":
        """[ORCH-ARC-01] Lazily loads and caches StrictConfig without top-level settings import."""
        if self._config is None:
            from config.settings import StrictConfig, load_config

            if self._raw_config is not None:
                src = self._raw_config
                self._config = src if isinstance(src, StrictConfig) else StrictConfig(src)
                self._raw_config = None
            else:
                self._config = load_config(self.orchestrator_root)
        return self._config

    @config.setter
    def config(self, value: Optional[Dict[str, Any]]) -> None:
        self._config = None
        self._raw_config = value

    def resolve_ssot_dir(self) -> Path:
        """[ORCH-ARC-01] Resolves the SSOT directory bound to this tool instance."""
        return resolve_ssot_dir(self.orchestrator_root, ssot_dir=self.ssot_dir)

    def get_current_build_id(self, batch_dir: Optional[Path] = None) -> str:
        """[ORCH-BATCH-01] Resolves the active build_id anchored on this tool's repo_root."""
        return resolve_current_build_id(self.repo_root, batch_dir=batch_dir)

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        """[ORCH-ARC-01] Default entry point overridden by concrete CLI tools."""
        return None

    @staticmethod
    def atomic_write_text(path: Path, content: str, rule_tag: str = "[ORCH-ARC-01]") -> None:
        """[ORCH-ARC-01] Static wrapper delegating to module-level atomic_write_text."""
        atomic_write_text(path, content, rule_tag=rule_tag)

    @staticmethod
    def atomic_write_json(path: Path, payload: Any, rule_tag: str = "[ORCH-ARC-01]") -> None:
        """[ORCH-ARC-01] Static wrapper delegating to module-level atomic_write_json."""
        atomic_write_json(path, payload, rule_tag=rule_tag)

    @staticmethod
    def sha256_file(path: Path, chunk_size: int = 1048576) -> str:
        """[ORCH-ARC-01] Static wrapper delegating to module-level sha256_file."""
        return sha256_file(path, chunk_size=chunk_size)
