# config/settings.py
import os
import configparser
import ast

def load_config(ini_file_name="settings.ini") -> dict:
    """
    [GLOBAL-CFG-1] Dynamically loads the INI file and maps it to a flat dot-notation dictionary.
    This guarantees 100% backward compatibility with the ETL pipeline without modifying main.py.
    """
    config_path = os.path.join(os.path.dirname(__file__), ini_file_name)
    
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"Missing configuration file: {config_path}")

    parser = configparser.ConfigParser()
    parser.read(config_path, encoding='utf-8')

    config_dict = {}

    for section in parser.sections():
        for key, value in parser.items(section):
            # Create the flat key, e.g., "step_1.enabled"
            flat_key = f"{section}.{key}"
            val_str = value.strip()
            
            # Type Inference (Booleans, Floats, Ints, Lists)
            if val_str.lower() == 'true':
                parsed_val = True
            elif val_str.lower() == 'false':
                parsed_val = False
            else:
                try:
                    # Safely evaluates strings like "[8, 9, 10]" into Python lists or "5.0" to floats
                    parsed_val = ast.literal_eval(val_str)
                except (ValueError, SyntaxError):
                    # If it's just a normal text string (like "data/runs")
                    parsed_val = val_str
            
            config_dict[flat_key] = parsed_val

    return config_dict

# The pipeline simply imports this CONFIG object as before
CONFIG = load_config()