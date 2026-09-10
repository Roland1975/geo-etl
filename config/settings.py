# config/settings.py
import os
import configparser
import ast

# [GLOBAL-ARC-12] Single source of truth for the 15 Overture Maps v1.18 schemas
OVERTURE_SCHEMAS = [
    "addresses_address", "base_bathymetry", "base_infrastructure",
    "base_land", "base_land_cover", "base_land_use", "base_water",
    "buildings_building", "buildings_building_part",
    "divisions_division", "divisions_division_area", "divisions_division_boundary",
    "places_place", "transportation_connector", "transportation_segment"
]

def load_config(ini_file_name="settings.ini") -> dict:
    """
    [GLOBAL-CFG-1] Dynamically loads the INI file and maps it to a flat dot-notation dictionary.
    """
    config_path = os.path.join(os.path.dirname(__file__), ini_file_name)
    
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"Missing configuration file: {config_path}")

    parser = configparser.ConfigParser()
    parser.read(config_path, encoding='utf-8')

    config_dict = {}

    for section in parser.sections():
        for key, value in parser.items(section):
            flat_key = f"{section}.{key}"
            val_str = value.strip()
            
            if val_str.lower() == 'true':
                parsed_val = True
            elif val_str.lower() == 'false':
                parsed_val = False
            else:
                try:
                    parsed_val = ast.literal_eval(val_str)
                except (ValueError, SyntaxError):
                    parsed_val = val_str
            
            config_dict[flat_key] = parsed_val

    return config_dict

CONFIG = load_config()