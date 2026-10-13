# core/engine.py
# VERSION ID: 07
import duckdb
import shutil
import logging
import threading
import time
from pathlib import Path
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

# [GLOBAL-ARC-23] Thread-safe lock for DuckDB extensions installation
_SPATIAL_INSTALLED = False
_EXTENSION_LOCK = threading.Lock()

class ConnectionTracker:
    """
    [GLOBAL-ARC-23] Singleton tracking active DuckDB connections to detect memory leaks.
    """
    _instance: Optional["ConnectionTracker"] = None
    _creation_lock = threading.Lock()
    
    active_connections: Dict[str, float]
    _conn_lock: threading.Lock

    def __new__(cls) -> "ConnectionTracker":
        with cls._creation_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance.active_connections = {}
                cls._instance._conn_lock = threading.Lock()
        return cls._instance

    def register(self, context_id: str) -> None:
        with self._conn_lock:
            self.active_connections[context_id] = time.time()

    def unregister(self, context_id: str) -> None:
        with self._conn_lock:
            if context_id in self.active_connections:
                del self.active_connections[context_id]

    def audit_connections(self) -> None:
        """Called at the end of the DAG to report any unclosed instances."""
        with self._conn_lock:
            if self.active_connections:
                logger.error(f"[GLOBAL-ARC-23] 🚨 ZOMBIE CONNECTIONS DETECTED (Memory Leak Risk): {list(self.active_connections.keys())}")
            else:
                logger.info("[GLOBAL-ARC-23] Connection Tracker: All DuckDB connections safely closed.")

class TrackedDuckDBConnection:
    """
    [GLOBAL-ARC-23] Wrapper to guarantee connection tracking on close().
    Delegates all other calls natively to the underlying DuckDBPyConnection.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, context_id: str):
        self._conn = conn
        self._context_id = context_id
        ConnectionTracker().register(self._context_id)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)

    def close(self) -> None:
        try:
            self._conn.close()
        finally:
            ConnectionTracker().unregister(self._context_id)

    # Explicit Mypy support for common DuckDB methods to avoid false positive typing errors
    def execute(self, *args: Any, **kwargs: Any) -> Any:
        return self._conn.execute(*args, **kwargs)
        
    def sql(self, *args: Any, **kwargs: Any) -> Any:
        return self._conn.sql(*args, **kwargs)

def get_duckdb_connection(config: Dict[str, Any], context_id: str = "main") -> duckdb.DuckDBPyConnection:
    """
    [GLOBAL-ARC-1] Engine Factory: Fournit une connexion DuckDB configurée selon le settings.ini.
    Gère dynamiquement le basculement entre le In-Memory pur et le Spill-to-Disk (Out-of-Core).
    [GLOBAL-ARC-23] Les connexions sont désormais encapsulées pour traquer les fuites mémoires.
    """
    global _SPATIAL_INSTALLED
    conn = duckdb.connect(':memory:')
    
    try:
        mode = str(config["engine.mode"]).lower()
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict Config Enforcement: Missing engine.mode: {e}")
        raise

    if mode == "disk":
        try:
            base_temp_dir = Path(str(config["engine.temp_dir"]))
            
            # [GLOBAL-ARC-42] Asymétrie des Plafonds Mémoire
            if "worker" in context_id.lower():
                mem_limit = str(config["engine.max_memory_per_thread"])
            else:
                mem_limit = str(config["engine.max_memory_global"])
                
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict Config Enforcement: Missing disk configuration: {e}")
            raise
        
        # Isolation absolue : Chaque contexte (ou thread) reçoit son propre dossier de Swap
        thread_temp_dir = base_temp_dir / context_id
        thread_temp_dir.mkdir(parents=True, exist_ok=True)
        
        # Configuration active du moteur DuckDB
        conn.execute(f"PRAGMA temp_directory='{thread_temp_dir.as_posix()}'")
        conn.execute(f"PRAGMA memory_limit='{mem_limit}'")
        conn.execute("PRAGMA preserve_insertion_order=false")
        conn.execute("PRAGMA threads=1") 
        
    # Thread-safe extension installation block
    with _EXTENSION_LOCK:
        if not _SPATIAL_INSTALLED:
            conn.execute("INSTALL spatial;")
            _SPATIAL_INSTALLED = True
            
    conn.execute("LOAD spatial;")
    
    # We return the Tracker wrapper. Mypy typing is explicitly ignored to satisfy the return signature.
    return TrackedDuckDBConnection(conn, context_id) # type: ignore

def clean_temp_spill(config: Dict[str, Any]) -> None:
    """Nettoie les dossiers de swap après une exécution réussie ou échouée."""
    try:
        mode = str(config["engine.mode"]).lower()
        if mode == "disk":
            base_temp_dir = Path(str(config["engine.temp_dir"]))
            if base_temp_dir.exists():
                shutil.rmtree(base_temp_dir, ignore_errors=True)
    except KeyError:
        pass