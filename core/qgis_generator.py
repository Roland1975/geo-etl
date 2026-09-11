# core/qgis_generator.py
import duckdb
import os
import xml.etree.ElementTree as ET
import json
from typing import List
import logging

logger = logging.getLogger(__name__)

class QGISWorkspaceGenerator:
    """
    [UI-QGIS-01] Distributed QGIS Workspace generation engine.
    Answers the need to natively provide pre-configured workspaces directly from DuckDB.
    """
    
    # [GLOBAL-ARC-10] Hardcoded Mathematical CRS Definitions to strictly silence QGIS prompts
    LAMBERT_2008_WKT = 'PROJCRS["BD72 / Belgian Lambert 2008",BASEGEOGCRS["BD72",DATUM["Reseau National Belge 1972",ELLIPSOID["International 1924",6378388,297,LENGTHUNIT["metre",1]]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4272]],CONVERSION["Belgian Lambert 2008",METHOD["Lambert Conic Conformal (2SP)",ID["EPSG",9802]],PARAMETER["Latitude of false origin",50.797815,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8821]],PARAMETER["Longitude of false origin",4.35921583333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8822]],PARAMETER["Latitude of 1st standard parallel",49.8333333333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8823]],PARAMETER["Latitude of 2nd standard parallel",51.1666666666667,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8824]],PARAMETER["Easting at false origin",649328,LENGTHUNIT["metre",1],ID["EPSG",8826]],PARAMETER["Northing at false origin",665262,LENGTHUNIT["metre",1],ID["EPSG",8827]]],CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",1]],AXIS["northing (Y)",north,ORDER[2],LENGTHUNIT["metre",1]],USAGE[SCOPE["Engineering survey, topographic mapping."],AREA["Belgium - onshore."],BBOX[49.5,2.5,51.51,6.4]],ID["EPSG",3812]]'
    LAMBERT_2008_PROJ4 = '+proj=lcc +lat_1=49.8333333333333 +lat_2=51.1666666666667 +lat_0=50.797815 +lon_0=4.35921583333333 +x_0=649328 +y_0=665262 +ellps=intl +towgs84=-106.8686,52.2978,-103.7239,0.3366,-0.457,1.8422,-1.2747 +units=m +no_defs'

    def __init__(self, conn: duckdb.DuckDBPyConnection, step4_dir: str, toi_name: str, costing_models: List[str], contours: List[int]):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Bind DuckDB connection, Valhalla parameters, and target contours.
        """
        # 1. Bind DuckDB connection, Valhalla parameters, and target contours.
        self.conn = conn
        self.step4_dir = step4_dir
        self.toi_name = toi_name
        self.costing_models = costing_models
        self.contours = contours

    def _build_crs_element(self, parent: ET.Element, is_project: bool = False) -> None:
        """Helper method to inject the strict QGIS 3.x Spatial Reference System architecture."""
        if is_project:
            spatialrefsys = ET.SubElement(parent, 'spatialrefsys', nativeFormat="Wkt")
        else:
            # QGIS exige <srs> (et non <crs>) pour les couches MapLayer
            srs = ET.SubElement(parent, 'srs')
            spatialrefsys = ET.SubElement(srs, 'spatialrefsys', nativeFormat="Wkt")
            
        ET.SubElement(spatialrefsys, 'wkt').text = self.LAMBERT_2008_WKT
        ET.SubElement(spatialrefsys, 'proj4').text = self.LAMBERT_2008_PROJ4
        ET.SubElement(spatialrefsys, 'srid').text = "3812"
        ET.SubElement(spatialrefsys, 'authid').text = "EPSG:3812"
        ET.SubElement(spatialrefsys, 'description').text = "BD72 / Belgian Lambert 2008"
        ET.SubElement(spatialrefsys, 'projectionacronym').text = "lcc"
        ET.SubElement(spatialrefsys, 'ellipsoidacronym').text = "EPSG:7022"
        ET.SubElement(spatialrefsys, 'geographicflag').text = "false"

    def _build_renderer_element(self, maplayer: ET.Element, mode: str) -> None:
        """Injects a standard renderer with slight transparency for discrete layer visualization."""
        colors = {
            "auto": "220,50,50",         
            "bicycle": "50,150,220",     
            "pedestrian": "150,50,200"   
        }
        color = colors.get(mode.lower(), "130,50,200")
        
        renderer = ET.SubElement(maplayer, 'renderer-v2', type="singleSymbol", symbollevels="0", forceraster="0", enableorderby="0")
        symbols = ET.SubElement(renderer, 'symbols')
        
        symbol = ET.SubElement(symbols, 'symbol', alpha="0.6", type="fill", name="0", clip_to_extent="1", force_rhr="0")
        layer = ET.SubElement(symbol, 'layer', {"class": "SimpleFill", "enabled": "1", "locked": "0", "pass": "0"})
        
        ET.SubElement(layer, 'prop', k="color", v=f"{color},255")
        ET.SubElement(layer, 'prop', k="outline_color", v="30,30,30,255")
        ET.SubElement(layer, 'prop', k="outline_style", v="solid")
        ET.SubElement(layer, 'prop', k="outline_width", v="0.2")
        ET.SubElement(layer, 'prop', k="style", v="solid")
        
        ET.SubElement(maplayer, 'blendMode').text = "0"

    def _extract_subtype(self, misc_json_str: str) -> str:
        """
        [UI-QGIS-02] Robust fallback logic to extract Overture's specific category hierarchy dynamically.
        """
        if not misc_json_str:
            return "unknown"
        try:
            misc = json.loads(misc_json_str)
            if 'subtype' in misc and misc['subtype']:
                return str(misc['subtype']).replace(' ', '_').lower()
            if 'class' in misc and misc['class']:
                return str(misc['class']).replace(' ', '_').lower()
            if 'categories' in misc and misc['categories'] and 'primary' in misc['categories']:
                return str(misc['categories']['primary']).replace(' ', '_').lower()
            return "unknown"
        except Exception:
            return "unknown"

    def _create_minimal_qgis_tree(self) -> tuple:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Initialize root QGIS XML element mapping to the stable local version schema.
        2. Enforce the Project-level Coordinate Reference System (EPSG:3812) at the root level.
        3. Setup physical map layers container (projectlayers).
        4. Setup layer tree root applying UX anti-crash defaults.
        5. Inject QGIS Canvas Properties to force the UI to EPSG:3812 and enable OTF reprojection automatically.
        6. Return the tuple of foundational XML elements.
        """
        # 1. Initialize root QGIS XML element mapping to the stable local version schema.
        qgis = ET.Element('qgis', version="3.40.7-Bratislava")
        
        # 2. Enforce the Project-level Coordinate Reference System (EPSG:3812) at the root level.
        project_crs = ET.SubElement(qgis, 'projectCrs')
        self._build_crs_element(project_crs, is_project=True)
        
        # 3. Setup physical map layers container (projectlayers).
        projectlayers = ET.SubElement(qgis, 'projectlayers')
        
        # 4. Setup layer tree root applying UX anti-crash defaults.
        layer_tree_root = ET.SubElement(qgis, 'layer-tree-group', name="", expanded="0", checked="Qt::Unchecked")
        
        # 5. Inject QGIS Canvas Properties to force the UI to EPSG:3812 and enable OTF reprojection automatically.
        properties = ET.SubElement(qgis, 'properties')
        spatial_ref_sys = ET.SubElement(properties, 'SpatialRefSys')
        ET.SubElement(spatial_ref_sys, 'ProjectCrs', type="QString").text = "EPSG:3812"
        ET.SubElement(spatial_ref_sys, 'ProjectCRSID', type="int").text = "3812"
        ET.SubElement(spatial_ref_sys, 'ProjectCRSProj4String', type="QString").text = self.LAMBERT_2008_PROJ4
        ET.SubElement(spatial_ref_sys, 'ProjectionsEnabled', type="int").text = "1"
        
        # 6. Return the tuple of foundational XML elements.
        return qgis, projectlayers, layer_tree_root

    def generate_workspaces(self, source_expression: str, output_dir: str) -> int:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Query distinct H3 cells (Resolution 8) from the provided Step 2 dataset expression.
        2. Iterate through each identified H3 cell to initialize a standalone QGIS XML document.
        3. Extract POIs intersecting the cell, injecting to_json(misc) for dynamic subtype fallback parsing.
        4. Group extracted POIs strictly by Theme, Type, and extracted Subtype to form deep UI tree architecture.
        5. Nest Layer Tree Groups recursively for Theme_Subtype -> POI, strictly applying expanded=0 constraints.
        6. Append distinct analytical layers (Mode x Contour) injecting explicit OGR subsetStrings.
        7. Serialize and output the robust standalone .qgs XML file to the local disk.
        """
        # 1. Query distinct H3 cells (Resolution 8) from the provided Step 2 dataset expression.
        # [UI-QGIS-01] Targeting resolution 8 for neighborhood-level workspace mapping
        query_h3 = f"""
            SELECT DISTINCT unnest(h3_res8) as h3_cell 
            FROM {source_expression}
            WHERE h3_res8 IS NOT NULL
        """
        try:
            h3_cells = [row[0] for row in self.conn.execute(query_h3).fetchall()]
        except duckdb.BinderException as e:
            logger.error(f"Failed to query H3 indices from source expression: {e}")
            return 0

        os.makedirs(output_dir, exist_ok=True)
        files_generated = 0

        # 2. Iterate through each identified H3 cell to initialize a standalone QGIS XML document.
        for h3_cell in h3_cells:
            qgis, projectlayers, layer_tree_root = self._create_minimal_qgis_tree()
            
            # 3. Extract POIs intersecting the cell, injecting to_json(misc) for dynamic subtype fallback parsing.
            query_pois = f"""
                SELECT id, theme, type, to_json(misc) as misc_json
                FROM {source_expression}
                WHERE list_contains(h3_res8, {h3_cell})
            """
            pois = self.conn.execute(query_pois).fetchall()

            # 4. Group extracted POIs strictly by Theme, Type, and extracted Subtype to form deep UI tree architecture.
            themes = {}
            for poi_id, theme, feat_type, misc_json in pois:
                subtype = self._extract_subtype(misc_json)
                theme_key = f"{theme}_{feat_type}_{subtype}"
                if theme_key not in themes:
                    themes[theme_key] = []
                themes[theme_key].append(poi_id)

            for theme_key, poi_ids in themes.items():
                
                # 5. Nest Layer Tree Groups recursively for Theme_Subtype -> POI, strictly applying expanded=0 constraints.
                theme_group = ET.SubElement(layer_tree_root, 'layer-tree-group', name=theme_key, expanded="0", checked="Qt::Unchecked")
                
                for poi_id in poi_ids:
                    poi_group = ET.SubElement(theme_group, 'layer-tree-group', name=f"POI: {poi_id}", expanded="0", checked="Qt::Unchecked")
                    
                    # 6. Append distinct analytical layers (Mode x Contour) injecting explicit OGR subsetStrings.
                    # [UI-QGIS-03] Generates 9 distinct analytical layers per POI, abandoning multiplexing overlaps.
                    for mode in self.costing_models:
                        for contour in self.contours:
                            layer_id = f"{mode}_{contour}_{poi_id}_{h3_cell}"
                            layer_name = f"{mode.capitalize()} {contour} min"
                            
                            target_parquet = os.path.join(self.step4_dir, f"isochrones_{mode}_{self.toi_name}.parquet")
                            parquet_path = os.path.relpath(target_parquet, output_dir).replace('\\', '/')
                            
                            # OGR Filter isolating the explicit POI and specific Temporal Contour analytically
                            ogr_datasource_uri = f"{parquet_path}|subset=\"id\" = '{poi_id}' AND \"contour\" = {contour}"
                            
                            # Architecture: Tree Node (UI)
                            ET.SubElement(poi_group, 'layer-tree-layer', name=layer_name, id=layer_id, expanded="0", checked="Qt::Unchecked", providerKey="ogr")
                            
                            # Architecture: Physical Map Layer
                            maplayer = ET.SubElement(projectlayers, 'maplayer', type="vector", geometry="Polygon")
                            ET.SubElement(maplayer, 'id').text = layer_id
                            ET.SubElement(maplayer, 'layername').text = layer_name
                            
                            self._build_crs_element(maplayer, is_project=False)
                            self._build_renderer_element(maplayer, mode)
                            
                            ET.SubElement(maplayer, 'datasource').text = ogr_datasource_uri
                            ET.SubElement(maplayer, 'provider').text = "ogr"
                            
                            # Maintaining subsetString fallback
                            ET.SubElement(maplayer, 'subsetString').text = f"\"id\" = '{poi_id}' AND \"contour\" = {contour}"

            # 7. Serialize and output the robust standalone .qgs XML file to the local disk.
            tree = ET.ElementTree(qgis)
            out_path = os.path.join(output_dir, f"workspace_h3_{h3_cell}.qgs")
            tree.write(out_path, encoding="utf-8", xml_declaration=True)
            files_generated += 1

        return files_generated