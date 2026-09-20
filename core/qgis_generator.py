# core/qgis_generator.py
# VERSION ID: QGS31
import duckdb
import os
import xml.etree.ElementTree as ET
import json
from pathlib import Path
from typing import List, Tuple, Dict
import logging

logger = logging.getLogger(__name__)

class QGISWorkspaceGenerator:
    """
    [UI-QGIS-01] Distributed QGIS Workspace generation engine.
    """
    
    LAMBERT_2008_WKT = 'PROJCRS["BD72 / Belgian Lambert 2008",BASEGEOGCRS["BD72",DATUM["Reseau National Belge 1972",ELLIPSOID["International 1924",6378388,297,LENGTHUNIT["metre",1]]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4272]],CONVERSION["Belgian Lambert 2008",METHOD["Lambert Conic Conformal (2SP)",ID["EPSG",9802]],PARAMETER["Latitude of false origin",50.797815,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8821]],PARAMETER["Longitude of false origin",4.35921583333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8822]],PARAMETER["Latitude of 1st standard parallel",49.8333333333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8823]],PARAMETER["Latitude of 2nd standard parallel",51.1666666666667,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8824]],PARAMETER["Easting at false origin",649328,LENGTHUNIT["metre",1],ID["EPSG",8826]],PARAMETER["Northing at false origin",665262,LENGTHUNIT["metre",1],ID["EPSG",8827]]],CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",1]],AXIS["northing (Y)",north,ORDER[2],LENGTHUNIT["metre",1]],USAGE[SCOPE["Engineering survey, topographic mapping."],AREA["Belgium - onshore."],BBOX[49.5,2.5,51.51,6.4]],ID["EPSG",3812]]'
    LAMBERT_2008_PROJ4 = '+proj=lcc +lat_1=49.8333333333333 +lat_2=51.1666666666667 +lat_0=50.797815 +lon_0=4.35921583333333 +x_0=649328 +y_0=665262 +ellps=intl +towgs84=-106.8686,52.2978,-103.7239,0.3366,-0.457,1.8422,-1.2747 +units=m +no_defs'

    def __init__(self, conn: duckdb.DuckDBPyConnection, step4_dir: Path, toi_name: str, costing_models: List[str], contours: List[int], h3_resolution: int):
        self.conn = conn
        self.step4_dir = step4_dir
        self.toi_name = toi_name
        self.costing_models = costing_models
        self.contours = contours
        self.h3_resolution = h3_resolution

    def _build_crs_element(self, parent: ET.Element, is_project: bool = False) -> None:
        if is_project:
            spatialrefsys = ET.SubElement(parent, 'spatialrefsys', nativeFormat="Wkt")
        else:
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
        except Exception as e:
            logger.warning(f"Failed to parse subtype from misc json: {e}")
            return "unknown"

    def _create_minimal_qgis_tree(self) -> Tuple[ET.Element, ET.Element, ET.Element]:
        qgis = ET.Element('qgis', version="3.40.7-Bratislava")
        
        project_crs = ET.SubElement(qgis, 'projectCrs')
        self._build_crs_element(project_crs, is_project=True)
        
        projectlayers = ET.SubElement(qgis, 'projectlayers')
        layer_tree_root = ET.SubElement(qgis, 'layer-tree-group', name="", expanded="0", checked="Qt::Unchecked")
        
        properties = ET.SubElement(qgis, 'properties')
        spatial_ref_sys = ET.SubElement(properties, 'SpatialRefSys')
        ET.SubElement(spatial_ref_sys, 'ProjectCrs', type="QString").text = "EPSG:3812"
        ET.SubElement(spatial_ref_sys, 'ProjectCRSID', type="int").text = "3812"
        ET.SubElement(spatial_ref_sys, 'ProjectCRSProj4String', type="QString").text = self.LAMBERT_2008_PROJ4
        ET.SubElement(spatial_ref_sys, 'ProjectionsEnabled', type="int").text = "1"
        
        return qgis, projectlayers, layer_tree_root

    def generate_workspaces(self, source_expression: str, output_dir: Path) -> int:
        h3_col = f"h3_res{self.h3_resolution}"
        query_h3 = f"""
            SELECT DISTINCT unnest({h3_col}) as h3_cell 
            FROM {source_expression}
            WHERE {h3_col} IS NOT NULL
        """
        try:
            h3_cells = [row[0] for row in self.conn.execute(query_h3).fetchall()]
        except duckdb.BinderException as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to query H3 indices from source expression: {e}")
            raise e

        output_dir.mkdir(parents=True, exist_ok=True)
        files_generated = 0

        for h3_cell in h3_cells:
            qgis, projectlayers, layer_tree_root = self._create_minimal_qgis_tree()
            
            query_pois = f"""
                SELECT id, theme, type, to_json(misc) as misc_json
                FROM {source_expression}
                WHERE list_contains({h3_col}, {h3_cell})
            """
            pois = self.conn.execute(query_pois).fetchall()

            themes: Dict[str, List[str]] = {}
            for poi_id, theme, feat_type, misc_json in pois:
                subtype = self._extract_subtype(misc_json)
                theme_key = f"{theme}_{feat_type}_{subtype}"
                if theme_key not in themes:
                    themes[theme_key] = []
                themes[theme_key].append(poi_id)

            for theme_key, poi_ids in themes.items():
                theme_group = ET.SubElement(layer_tree_root, 'layer-tree-group', name=theme_key, expanded="0", checked="Qt::Unchecked")
                
                for poi_id in poi_ids:
                    poi_group = ET.SubElement(theme_group, 'layer-tree-group', name=f"POI: {poi_id}", expanded="0", checked="Qt::Unchecked")
                    
                    for mode in self.costing_models:
                        for contour in self.contours:
                            layer_id = f"{mode}_{contour}_{poi_id}_{h3_cell}"
                            layer_name = f"{mode.capitalize()} {contour} min"
                            
                            target_parquet = self.step4_dir / f"isochrones_{mode}_{self.toi_name}.parquet"
                            parquet_path = os.path.relpath(str(target_parquet), str(output_dir)).replace('\\', '/')
                            
                            ogr_datasource_uri = f"{parquet_path}|subset=\"id\" = '{poi_id}' AND \"contour\" = {contour}"
                            
                            ET.SubElement(poi_group, 'layer-tree-layer', name=layer_name, id=layer_id, expanded="0", checked="Qt::Unchecked", providerKey="ogr")
                            
                            maplayer = ET.SubElement(projectlayers, 'maplayer', type="vector", geometry="Polygon")
                            ET.SubElement(maplayer, 'id').text = layer_id
                            ET.SubElement(maplayer, 'layername').text = layer_name
                            
                            self._build_crs_element(maplayer, is_project=False)
                            self._build_renderer_element(maplayer, mode)
                            
                            ET.SubElement(maplayer, 'datasource').text = ogr_datasource_uri
                            ET.SubElement(maplayer, 'provider').text = "ogr"
                            ET.SubElement(maplayer, 'subsetString').text = f"\"id\" = '{poi_id}' AND \"contour\" = {contour}"

            tree = ET.ElementTree(qgis)
            out_path = output_dir / f"workspace_h3_res{self.h3_resolution}_{h3_cell}.qgs"
            tree.write(str(out_path), encoding="utf-8", xml_declaration=True)
            files_generated += 1

        return files_generated