# config/settings.py

# [GLOBAL-CFG-1] [GLOBAL-CFG-2] Configuration file for the ETL Pipeline
# Flat dictionary design with dot notation to avoid nested JSON-like structures
CONFIG = {
    # --- GLOBAL ---
    "global.export_parquet": True,
    "global.output_base_dir": "data/runs",
    "global.filter_script_path": "core/filters.py",
    # [GLOBAL-DEF-TOI] Dynamic Bounding Box & Name for Uccle, Brussels, Belgium (WGS84 EPSG:4326)
    # "global.toi_name": "uccle_all",
    # "global.toi": [4.3100, 50.7700, 4.4000, 50.8300],
    # "global.toi_name": "uccle_center",
    # "global.toi": [4.3400, 50.7900, 4.3700, 50.8100],
    "global.toi_name": "uccle_churchill",
    "global.toi": [4.3400, 50.8080, 4.3750, 50.8180],
    
    # --- STEP 0 (Raw Network Download) ---
    # [GLOBAL-CFG-2] Granular activation for Step 0
    "step_0.enabled": True,
    # [REG-DL-01] Thematic inputs selection for download execution
    "step_0.transportation": True,
    "step_0.buildings": False,
    "step_0.places": False,
    
    # --- STEP 1 (Spatial & Semantic Processing) ---
    # [GLOBAL-CFG-2] Granular activation for Step 1
    "step_1.enabled": True,
    
    # [REG-GEN-SRC-01] Data Routing Strategy
    "step_1.load_step_0_current_run": True,
    "step_1.in_fallback_dir": "data/in/step_0_stable",
    
    # [REG-GEN-SRC-01] Thematic inputs selection for processing
    "step_1.transportation": True,
    "step_1.buildings": False,
    "step_1.places": False,
    
    # [REG-PLC-QUAL-01] Global confidence threshold to exclude doubtful features
    "step_1.confidence": 0.70,
    
    # [REG-PLC-SEM-01] Strict In-Memory semantic filtering (Default: ["*"] for all)
    "step_1.buildings_categories": ["*"],
    "step_1.transportation_categories": ["*"],
    "step_1.places_categories": [
        "restaurant", "cafe", "bakery", "fast_food",
        "supermarket", "convenience_store", "clothing_store",
        "hospital", "pharmacy", "clinic", "dentist",
        "bank", "hair_salon", "school"
    ]
}