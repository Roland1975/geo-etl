# tools/qa_viewer.py

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
import urllib.parse
import webbrowser

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool

try:
    import h3 as _h3_mod
except ImportError:
    _h3_mod = None
h3: Any = _h3_mod


def h3_to_geojson(h3_id: str) -> Dict[str, Any]:
    """
    [TOOL-DEVEX-02] & [GLOBAL-ARC-27] Translates an H3 identifier (BIGINT or HEX string) into a valid GeoJSON FeatureCollection.
    """
    if h3 is None:
        raise ImportError("[TOOL-DEVEX-02] [GLOBAL-ARC-27] 'h3' package is required for QA Viewer.")
    if not h3_id or not h3_id.strip():
        raise ValueError("[TOOL-DEVEX-02] [GLOBAL-ARC-27] Empty H3 index provided.")
    clean_id = h3_id.strip()
    if clean_id.isdigit():
        hex_str = hex(int(clean_id))[2:]
    else:
        hex_str = clean_id.lower()
        if hex_str.startswith("0x"):
            hex_str = hex_str[2:]

    try:
        boundary = h3.cell_to_boundary(hex_str) if hasattr(h3, "cell_to_boundary") else h3.h3_to_geo_boundary(hex_str)
    except Exception as e:
        raise ValueError(f"[TOOL-DEVEX-02] [GLOBAL-ARC-27] Invalid H3 index '{h3_id}': {e}") from e

    coords = [[lng, lat] for lat, lng in boundary]
    if coords[0] != coords[-1]:
        coords.append(coords[0])

    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"h3_index": hex_str},
                "geometry": {"type": "Polygon", "coordinates": [coords]},
            }
        ],
    }


def parse_geojson_payload(raw_geojson: str) -> Dict[str, Any]:
    """
    [TOOL-DEVEX-02] & [GLOBAL-ARC-27] Parses and validates a raw GeoJSON string in Fail-Fast mode.
    """
    if not raw_geojson or not raw_geojson.strip():
        raise ValueError("[TOOL-DEVEX-02] [GLOBAL-ARC-27] Invalid GeoJSON payload: empty input.")
    try:
        parsed = json.loads(raw_geojson)
    except json.JSONDecodeError as e:
        raise ValueError(f"[TOOL-DEVEX-02] [GLOBAL-ARC-27] Invalid GeoJSON payload: {e}") from e
    if not isinstance(parsed, dict) or not parsed or "type" not in parsed:
        raise ValueError("[TOOL-DEVEX-02] [GLOBAL-ARC-27] Invalid GeoJSON payload: missing 'type' key in root object.")
    return parsed


def open_geojson_io(geojson_dict: Dict[str, Any]) -> None:
    """
    [TOOL-DEVEX-02] Encodes the GeoJSON dictionary and opens it dynamically in geojson.io.
    """
    json_str = json.dumps(geojson_dict, separators=(",", ":"))
    encoded = urllib.parse.quote(json_str)
    url = f"http://geojson.io/#data=data:application/json,{encoded}"
    print("🌐 Opening geojson.io with generated payload...")
    webbrowser.open(url)


class QaViewerTool(BaseCLITool):
    """[TOOL-DEVEX-02] & [GLOBAL-ARC-27] OOP QA Viewer CLI for H3 and GeoJSON payloads."""

    def execute(
        self,
        h3_id: Optional[str] = None,
        raw_geojson: Optional[str] = None,
        open_browser: bool = True,
    ) -> Dict[str, Any]:
        if h3_id is not None:
            payload = h3_to_geojson(h3_id)
        elif raw_geojson is not None:
            payload = parse_geojson_payload(raw_geojson)
        else:
            raise ValueError("[TOOL-DEVEX-02] [GLOBAL-ARC-27] Either h3_id or raw_geojson must be provided.")
        if open_browser:
            open_geojson_io(payload)
        return payload


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="DevEx CLI: QA Viewer for H3 & GeoJSON debugging")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--h3", type=str, help="H3 cell index (Integer or Hex string)")
    group.add_argument("--geojson", type=str, help="Raw minified GeoJSON string")
    args = parser.parse_args(argv)
    try:
        QaViewerTool().execute(h3_id=args.h3, raw_geojson=args.geojson, open_browser=True)
    except (ValueError, ImportError) as e:
        print(f"❌ {e}")
        return 1
    return 0


__all__ = ["QaViewerTool", "h3_to_geojson", "parse_geojson_payload", "open_geojson_io", "main"]


if __name__ == "__main__":
    sys.exit(main())