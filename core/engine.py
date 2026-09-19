# VERSION ID: ENG27
import duckdb
import shutil
from pathlib import Path
from typing import Dict, Any

def get_duckdb_connection(config: Dict[str, Any], context_id: str = "main") -> duckdb.DuckDBPyConnection:
    """
    [GLOBAL-ARC-1] Engine Factory: Fournit une connexion DuckDB configurée selon le settings.ini.
    Gère dynamiquement le basculement entre le In-Memory pur et le Spill-to-Disk (Out-of-Core).
    """
    conn = duckdb.connect(':memory:')
    
    mode = str(config.get("engine.mode", "memory")).lower()
    
    if mode == "disk":
        base_temp_dir = Path(str(config.get("engine.temp_dir", "data/temp_spill")))
        mem_limit = str(config.get("engine.max_memory", "16GB"))
        
        # Isolation absolue : Chaque contexte (ou thread) reçoit son propre dossier de Swap
        # Cela évite les conflits d'E/S quand 12 threads déchargent sur le disque en même temps.
        thread_temp_dir = base_temp_dir / context_id
        thread_temp_dir.mkdir(parents=True, exist_ok=True)
        
        # Configuration active du moteur DuckDB
        conn.execute(f"PRAGMA temp_directory='{thread_temp_dir.as_posix()}'")
        conn.execute(f"PRAGMA memory_limit='{mem_limit}'")
        # [FIX] Out of Memory Exception on massive geometries
        # Empêche DuckDB de conserver les résultats ordonnés, ce qui libère massivement la RAM
        conn.execute("PRAGMA preserve_insertion_order=false")
        # [FIX] Active le déversement sur le disque des grands objets (GEOMETRY, JSON) pour respecter la limite
        conn.execute("PRAGMA threads=1") 
        
    # Chargement global de l'extension spatiale
    conn.execute("INSTALL spatial; LOAD spatial;")
    
    return conn

def clean_temp_spill(config: Dict[str, Any]) -> None:
    """Nettoie les dossiers de swap après une exécution réussie."""
    if str(config.get("engine.mode", "memory")).lower() == "disk":
        base_temp_dir = Path(str(config.get("engine.temp_dir", "data/temp_spill")))
        if base_temp_dir.exists():
            shutil.rmtree(base_temp_dir, ignore_errors=True)