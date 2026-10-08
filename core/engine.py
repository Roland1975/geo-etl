# core/engine.py
# VERSION ID: 02
import duckdb
import shutil
import logging
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger(__name__)

# Cache global pour éviter les requêtes HTTP répétées vers le repo DuckDB
_SPATIAL_INSTALLED = False

def get_duckdb_connection(config: Dict[str, Any], context_id: str = "main") -> duckdb.DuckDBPyConnection:
    """
    [GLOBAL-ARC-1] Engine Factory: Fournit une connexion DuckDB configurée selon le settings.ini.
    Gère dynamiquement le basculement entre le In-Memory pur et le Spill-to-Disk (Out-of-Core).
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
            mem_limit = str(config["engine.max_memory"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict Config Enforcement: Missing disk configuration: {e}")
            raise
        
        # Isolation absolue : Chaque contexte (ou thread) reçoit son propre dossier de Swap
        thread_temp_dir = base_temp_dir / context_id
        thread_temp_dir.mkdir(parents=True, exist_ok=True)
        
        # Configuration active du moteur DuckDB
        conn.execute(f"PRAGMA temp_directory='{thread_temp_dir.as_posix()}'")
        conn.execute(f"PRAGMA memory_limit='{mem_limit}'")
        # [FIX] Out of Memory Exception on massive geometries
        conn.execute("PRAGMA preserve_insertion_order=false")
        # [FIX] Active le déversement sur le disque des grands objets
        conn.execute("PRAGMA threads=1") 
        
    # [OPTIMISATION PERFS] On n'installe l'extension qu'une seule fois par exécution globale
    if not _SPATIAL_INSTALLED:
        conn.execute("INSTALL spatial;")
        _SPATIAL_INSTALLED = True
        
    # Le chargement en mémoire est nécessaire à chaque nouvelle connexion, mais est instantané
    conn.execute("LOAD spatial;")
    
    return conn

def clean_temp_spill(config: Dict[str, Any]) -> None:
    """Nettoie les dossiers de swap après une exécution réussie ou échouée."""
    try:
        mode = str(config["engine.mode"]).lower()
        if mode == "disk":
            base_temp_dir = Path(str(config["engine.temp_dir"]))
            if base_temp_dir.exists():
                shutil.rmtree(base_temp_dir, ignore_errors=True)
    except KeyError:
        # [GLOBAL-ARC-27] Résilience du nettoyeur. S'il manque la clé, on ignore le nettoyage 
        # pour laisser l'erreur originelle remonter (Fail-Fast Bubbling) sans la masquer.
        pass