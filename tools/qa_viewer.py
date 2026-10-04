# tools/qa_viewer.py
# VERSION ID: 02

import argparse
import json
import urllib.parse
import webbrowser
import sys

try:
    import h3
except ImportError:
    print("❌ Error: 'h3' package is required for QA Viewer.")
    sys.exit(1)

def h3_to_geojson(h3_id: str) -> dict:
    """
    [TOOL-DEVEX-02] Translates an H3 identifier (BIGINT or HEX string) into a valid GeoJSON FeatureCollection.
    """
    if h3_id.isdigit():
        hex_str = hex(int(h3_id))[2:]
    else:
        hex_str = h3_id.lower()
        if hex_str.startswith('0x'):
            hex_str = hex_str[2:]
    
    try:
        boundary = h3.cell_to_boundary(hex_str) if hasattr(h3, 'cell_to_boundary') else h3.h3_to_geo_boundary(hex_str)
    except Exception as e:
        print(f"❌ Error generating H3 boundary for {hex_str}: {e}")
        sys.exit(1)
        
    coords = [[lng, lat] for lat, lng in boundary]
    if coords[0] != coords[-1]:
        coords.append(coords[0])
        
    return {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"h3_index": hex_str},
            "geometry": {
                "type": "Polygon",
                "coordinates": [coords]
            }
        }]
    }

def open_geojson_io(geojson_dict: dict) -> None:
    """
    [TOOL-DEVEX-02] Encodes the GeoJSON dictionary and opens it dynamically in geojson.io.
    """
    json_str = json.dumps(geojson_dict, separators=(',', ':'))
    encoded = urllib.parse.quote(json_str)
    url = f"http://geojson.io/#data=data:application/json,{encoded}"
    print(f"🌐 Opening geojson.io with generated payload...")
    webbrowser.open(url)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="DevEx CLI: QA Viewer for H3 & GeoJSON debugging")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--h3', type=str, help="H3 cell index (Integer or Hex string)")
    group.add_argument('--geojson', type=str, help="Raw minified GeoJSON string")
    
    args = parser.parse_args()
    
    if args.h3:
        payload = h3_to_geojson(args.h3)
        open_geojson_io(payload)
    elif args.geojson:
        try:
            payload = json.loads(args.geojson)
            open_geojson_io(payload)
        except json.JSONDecodeError as e:
            print(f"❌ Invalid GeoJSON string provided: {e}")
            sys.exit(1)