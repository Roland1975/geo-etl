# core/qgis_generator.py
# VERSION ID: QGS37
import duckdb
import os
import xml.etree.ElementTree as ET
import json
import hashlib
from pathlib import Path
from typing import List, Tuple, Dict, Set, Optional
import logging

logger = logging.getLogger(__name__)

class QGISWorkspaceGenerator:
    """
    [UI-QGIS-01] Distributed QGIS Workspace generation engine.
    [UI-QGIS-07] Parametric Audit Tree generation (Spatial, Schema, Semantic).
    [UI-QGIS-08] Greedy Set Cover optimization (Details, Overview).
    [UI-QGIS-10] Fragmentation Audit (Step 3).
    [UI-QGIS-11] Routing Audit (Step 4).
    """
    
    LAMBERT_2008_WKT = 'PROJCRS["BD72 / Belgian Lambert 2008",BASEGEOGCRS["BD72",DATUM["Reseau National Belge 1972",ELLIPSOID["International 1924",6378388,297,LENGTHUNIT["metre",1]]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4272]],CONVERSION["Belgian Lambert 2008",METHOD["Lambert Conic Conformal (2SP)",ID["EPSG",9802]],PARAMETER["Latitude of false origin",50.797815,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8821]],PARAMETER["Longitude of false origin",4.35921583333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8822]],PARAMETER["Latitude of 1st standard parallel",49.8333333333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8823]],PARAMETER["Latitude of 2nd standard parallel",51.1666666666667,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8824]],PARAMETER["Easting at false origin",649328,LENGTHUNIT["metre",1],ID["EPSG",8826]],PARAMETER["Northing at false origin",665262,LENGTHUNIT["metre",1],ID["EPSG",8827]]],CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",1]],AXIS["northing (Y)",north,ORDER[2],LENGTHUNIT["metre",1]],USAGE[SCOPE["Engineering survey, topographic mapping."],AREA["Belgium - onshore."],BBOX[49.5,2.5,51.51,6.4]],ID["EPSG",3812]]'
    LAMBERT_2008_PROJ4 = '+proj=lcc +lat_1=49.8333333333333 +lat_2=51.1666666666667 +lat_0=50.797815 +lon_0=4.35921583333333 +x_0=649328 +y_0=665262 +ellps=intl +towgs84=-106.8686,52.2978,-103.7239,0.3366,-0.457,1.8422,-1.2747 +units=m +no_defs'

    EPSG_3857_WKT = 'PROJCRS["WGS 84 / Pseudo-Mercator",BASEGEOGCRS["WGS 84",DATUM["World Geodetic System 1984",ELLIPSOID["WGS 84",6378137,298.257223563,LENGTHUNIT["metre",1]]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4326]],CONVERSION["Popular Visualisation Pseudo-Mercator",METHOD["Popular Visualisation Pseudo Mercator",ID["EPSG",1024]],PARAMETER["Latitude of natural origin",0,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8801]],PARAMETER["Longitude of natural origin",0,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8802]],PARAMETER["False easting",0,LENGTHUNIT["metre",1],ID["EPSG",8806]],PARAMETER["False northing",0,LENGTHUNIT["metre",1],ID["EPSG",8807]]],CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",1]],AXIS["northing (Y)",north,ORDER[2],LENGTHUNIT["metre",1]],USAGE[SCOPE["Web mapping and visualisation."],AREA["World between 85.06°S and 85.06°N."],BBOX[-85.06,-180,85.06,180]],ID["EPSG",3857]]'

    def __init__(self, conn: duckdb.DuckDBPyConnection, step4_dir: Path, toi_name: str, costing_models: List[str], contours: List[int], h3_resolution: int):
        self.conn = conn
        self.step4_dir = step4_dir
        self.toi_name = toi_name
        self.costing_models = costing_models
        self.contours = contours
        self.h3_resolution = h3_resolution
        self.current_out_dir: Optional[Path] = None

    def _build_crs_element(self, parent: ET.Element, epsg: int = 3812, is_project: bool = False) -> None:
        if is_project:
            spatialrefsys = ET.SubElement(parent, 'spatialrefsys', nativeFormat="Wkt")
        else:
            srs = ET.SubElement(parent, 'srs')
            spatialrefsys = ET.SubElement(srs, 'spatialrefsys', nativeFormat="Wkt")
            
        if epsg == 3812:
            ET.SubElement(spatialrefsys, 'wkt').text = self.LAMBERT_2008_WKT
            ET.SubElement(spatialrefsys, 'proj4').text = self.LAMBERT_2008_PROJ4
            ET.SubElement(spatialrefsys, 'srid').text = "3812"
            ET.SubElement(spatialrefsys, 'authid').text = "EPSG:3812"
        elif epsg == 3857:
            ET.SubElement(spatialrefsys, 'wkt').text = self.EPSG_3857_WKT
            ET.SubElement(spatialrefsys, 'proj4').text = "+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 +x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +wktext +no_defs"
            ET.SubElement(spatialrefsys, 'srid').text = "3857"
            ET.SubElement(spatialrefsys, 'authid').text = "EPSG:3857"

    def _build_renderer_element(self, maplayer: ET.Element, color_mode: str, geom_type: str, semantic_val: Optional[str] = None) -> None:
        if color_mode == "grid": color = "255,180,50"
        elif color_mode == "auto": color = "30,120,250"
        elif color_mode == "bicycle": color = "230,100,50"
        elif color_mode == "pedestrian": color = "50,200,100"
        elif semantic_val:
            hash_val = int(hashlib.md5(semantic_val.encode('utf-8')).hexdigest(), 16)
            color = f"{50 + (hash_val & 0xFF) % 150},{50 + ((hash_val >> 8) & 0xFF) % 150},{50 + ((hash_val >> 16) & 0xFF) % 150}"
        else:
            if geom_type == "Point": color = "220,100,50"
            elif geom_type == "Line": color = "50,150,220"
            else: color = "50,200,100"

        renderer = ET.SubElement(maplayer, 'renderer-v2', type="singleSymbol", symbollevels="0", forceraster="0", enableorderby="0")
        symbols = ET.SubElement(renderer, 'symbols')
        alpha = "0.3" if color_mode == "grid" else "0.8"
        
        if geom_type == "Point":
            symbol = ET.SubElement(symbols, 'symbol', alpha=alpha, type="marker", name="0", clip_to_extent="1", force_rhr="0")
            layer = ET.SubElement(symbol, 'layer', {"class": "SimpleMarker", "enabled": "1", "locked": "0", "pass": "0"})
            ET.SubElement(layer, 'prop', k="color", v=f"{color},255")
            ET.SubElement(layer, 'prop', k="name", v="circle")
            ET.SubElement(layer, 'prop', k="outline_color", v="30,30,30,255")
            ET.SubElement(layer, 'prop', k="size", v="2.5")
        elif geom_type == "Line":
            symbol = ET.SubElement(symbols, 'symbol', alpha=alpha, type="line", name="0", clip_to_extent="1", force_rhr="0")
            layer = ET.SubElement(symbol, 'layer', {"class": "SimpleLine", "enabled": "1", "locked": "0", "pass": "0"})
            ET.SubElement(layer, 'prop', k="line_color", v=f"{color},255")
            ET.SubElement(layer, 'prop', k="line_width", v="0.8")
        else:
            symbol = ET.SubElement(symbols, 'symbol', alpha=alpha, type="fill", name="0", clip_to_extent="1", force_rhr="0")
            layer = ET.SubElement(symbol, 'layer', {"class": "SimpleFill", "enabled": "1", "locked": "0", "pass": "0"})
            ET.SubElement(layer, 'prop', k="color", v=f"{color},255")
            ET.SubElement(layer, 'prop', k="outline_color", v="30,30,30,255")
            ET.SubElement(layer, 'prop', k="outline_width", v="0.5" if color_mode == "grid" else "0.2")
            ET.SubElement(layer, 'prop', k="style", v="no" if color_mode == "grid" else "solid")
            
        ET.SubElement(maplayer, 'blendMode').text = "0"

    def _create_minimal_qgis_tree(self) -> Tuple[ET.Element, ET.Element, ET.Element]:
        qgis = ET.Element('qgis', version="3.40.7-Bratislava")
        project_crs = ET.SubElement(qgis, 'projectCrs')
        self._build_crs_element(project_crs, epsg=3812, is_project=True)
        projectlayers = ET.SubElement(qgis, 'projectlayers')
        # [UI-QGIS-04] Strict UX Anti-Crash State
        layer_tree_root = ET.SubElement(qgis, 'layer-tree-group', name="", expanded="0", checked="Qt::Unchecked")
        
        properties = ET.SubElement(qgis, 'properties')
        spatial_ref_sys = ET.SubElement(properties, 'SpatialRefSys')
        ET.SubElement(spatial_ref_sys, 'ProjectCrs', type="QString").text = "EPSG:3812"
        ET.SubElement(spatial_ref_sys, 'ProjectCRSID', type="int").text = "3812"
        ET.SubElement(spatial_ref_sys, 'ProjectCRSProj4String', type="QString").text = self.LAMBERT_2008_PROJ4
        ET.SubElement(spatial_ref_sys, 'ProjectionsEnabled', type="int").text = "1"
        return qgis, projectlayers, layer_tree_root

    def _add_osm_layer(self, projectlayers: ET.Element, layer_tree_root: ET.Element) -> None:
        layer_id = "osm_base_layer_1"
        ET.SubElement(layer_tree_root, 'layer-tree-layer', name="OpenStreetMap", id=layer_id, expanded="0", checked="Qt::Checked", providerKey="wms")
        
        maplayer = ET.SubElement(projectlayers, 'maplayer', type="raster", hasScaleBasedVisibilityFlag="0")
        ET.SubElement(maplayer, 'id').text = layer_id
        ET.SubElement(maplayer, 'layername').text = "OpenStreetMap"
        self._build_crs_element(maplayer, epsg=3857, is_project=False)
        ET.SubElement(maplayer, 'provider').text = "wms"
        ET.SubElement(maplayer, 'datasource').text = "type=xyz&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png&zmax=19&zmin=0"
        
        pipe = ET.SubElement(maplayer, 'pipe')
        ET.SubElement(pipe, 'rasterrenderer', type="singlebandcolordata", opacity="1", alphaBand="-1", band="1")

    def _add_labeling(self, maplayer: ET.Element, field_name: str) -> None:
        labeling = ET.SubElement(maplayer, 'labeling', type="simple")
        settings = ET.SubElement(labeling, 'settings', calloutType="simple")
        text_style = ET.SubElement(settings, 'text-style', fieldName=field_name, fontSize="8", textColor="0,0,0,255", isExpression="0")
        ET.SubElement(text_style, 'text-buffer', bufferDraw="1", bufferColor="255,255,255,255", bufferSize="0.8", bufferOpacity="0.8")

    def _add_layer(self, projectlayers: ET.Element, parent_group: ET.Element, layer_name: str, file_path: Path, subset_string: str, geom_type: str = "Polygon", color_mode: str = "feature", semantic_val: Optional[str] = None, label_field: Optional[str] = None) -> None:
        layer_id = f"lyr_{hash(layer_name + subset_string + str(file_path))}".replace('-', 'M')
        # [UI-QGIS-04] Default Unchecked
        ET.SubElement(parent_group, 'layer-tree-layer', name=layer_name, id=layer_id, expanded="0", checked="Qt::Checked" if color_mode=="grid" else "Qt::Unchecked", providerKey="ogr")
        
        maplayer = ET.SubElement(projectlayers, 'maplayer', type="vector", geometry=geom_type)
        ET.SubElement(maplayer, 'id').text = layer_id
        ET.SubElement(maplayer, 'layername').text = layer_name
        self._build_crs_element(maplayer, epsg=3812, is_project=False)
        self._build_renderer_element(maplayer, color_mode, geom_type, semantic_val)
        
        if not self.current_out_dir: raise ValueError("current_out_dir is missing.")
        rel_path = os.path.relpath(str(file_path), str(self.current_out_dir)).replace('\\', '/')
        ET.SubElement(maplayer, 'datasource').text = f"{rel_path}|subset={subset_string}"
        ET.SubElement(maplayer, 'provider').text = "ogr"
        ET.SubElement(maplayer, 'subsetString').text = subset_string
        
        if label_field:
            self._add_labeling(maplayer, label_field)
        else:
            field_name = "h3_index" if color_mode == "grid" else f"h3_res{self.h3_resolution}_str"
            self._add_labeling(maplayer, field_name)

    def _generate_h3_grid(self, h3_cells: List[int], out_parquet: Path) -> None:
        def _h3_cell_to_boundary_wkt_udf_qgis(h3_index_int: Optional[int]) -> Optional[str]:
            if h3_index_int is None: return None
            try:
                import h3
                h_str = hex(h3_index_int)[2:] 
                boundary = h3.cell_to_boundary(h_str) if hasattr(h3, 'cell_to_boundary') else h3.h3_to_geo_boundary(h_str)
                coords_list = [f"{pt[1]} {pt[0]}" for pt in boundary]
                if coords_list[0] != coords_list[-1]: coords_list.append(coords_list[0])
                return f"POLYGON(({', '.join(coords_list)}))"
            except Exception as e:
                logger.error(f"UDF Error in H3 QGIS grid generation: {e}")
                raise e

        try:
            self.conn.create_function("h3_cell_to_boundary_wkt_udf_qgis", _h3_cell_to_boundary_wkt_udf_qgis, [int], str, null_handling="special") # type: ignore
        except duckdb.NotImplementedException:
            pass # [GLOBAL-ARC-29] Safe idempotence. Function is already registered.

        cells_str = ", ".join(map(str, h3_cells))
        query = f"""
            CREATE TEMP TABLE tmp_h3_grid AS 
            SELECT CAST(h3_index AS VARCHAR) as h3_index, ST_Transform(ST_GeomFromText(h3_cell_to_boundary_wkt_udf_qgis(h3_index)), 'OGC:CRS84', 'EPSG:3812') AS geometry
            FROM (SELECT unnest([{cells_str}]) AS h3_index)
        """
        self.conn.execute(query)
        self.conn.execute(f"COPY tmp_h3_grid TO '{out_parquet.as_posix()}' (FORMAT PARQUET)")
        self.conn.execute("DROP TABLE tmp_h3_grid")

    def _compute_cover_centers(self, cells: Set[int], ring_size: int) -> List[int]:
        import h3
        remaining = set(cells)
        centers = []
        for cell in sorted(list(cells)):
            if cell not in remaining: continue
            centers.append(cell)
            hex_str = hex(cell)[2:]
            ring_hexes = h3.grid_disk(hex_str, ring_size) if hasattr(h3, 'grid_disk') else h3.k_ring(hex_str, ring_size)
            for r in ring_hexes:
                remaining.discard(int(r, 16))
        return centers
        
    def _extract_subtype(self, misc_json_str: str) -> str:
        if not misc_json_str: return "unknown"
        try:
            misc = json.loads(misc_json_str)
            if 'subtype' in misc and misc['subtype']: return str(misc['subtype']).replace(' ', '_').lower()
            if 'class' in misc and misc['class']: return str(misc['class']).replace(' ', '_').lower()
            if 'categories' in misc and misc['categories'] and 'primary' in misc['categories']: return str(misc['categories']['primary']).replace(' ', '_').lower()
            return "unknown"
        except Exception:
            return "unknown"

    def generate_audit_workspaces(self, step_dir: Path, step_id: str) -> int:
        """[UI-QGIS-07] Master Audit generation (Steps 1 & 2)"""
        parquet_files = list(step_dir.glob("*.parquet"))
        if not parquet_files: return 0
            
        h3_col = f"h3_res{self.h3_resolution}"
        all_h3_cells: Set[int] = set()
        file_h3_map: Dict[str, List[int]] = {}
        file_disc_h3_map: Dict[str, Dict[str, List[int]]] = {}

        for pq in parquet_files:
            try:
                rows = self.conn.execute(f"SELECT DISTINCT unnest({h3_col}) AS h3_val, to_json(misc) as misc_json FROM read_parquet('{pq.as_posix()}') WHERE {h3_col} IS NOT NULL").fetchall()
                pq_h3 = set()
                pq_disc: Dict[str, List[int]] = {}
                for h3_val, misc_json in rows:
                    disc = self._extract_subtype(misc_json)
                    pq_h3.add(h3_val)
                    if disc not in pq_disc: pq_disc[disc] = []
                    if h3_val not in pq_disc[disc]: pq_disc[disc].append(h3_val)
                    all_h3_cells.add(h3_val)
                file_h3_map[pq.name] = sorted(list(pq_h3))
                file_disc_h3_map[pq.name] = pq_disc
            except duckdb.Error as e:
                # [GLOBAL-ARC-27] Strict Exception Bubbling
                logger.error(f"[GLOBAL-ARC-27] Failed to query {pq.name} for QGIS audit: {e}")
                raise e

        if not all_h3_cells: return 0

        workspaces_dir = step_dir / "workspaces"
        grid_parquet = workspaces_dir / f"h3_grid_res{self.h3_resolution}.parquet"
        
        workspaces_dir.mkdir(parents=True, exist_ok=True)
        self._generate_h3_grid(list(all_h3_cells), grid_parquet)

        def _group(parent: ET.Element, name: str) -> ET.Element:
            return ET.SubElement(parent, 'layer-tree-group', name=name, expanded="0", checked="Qt::Unchecked")

        def _get_geom(fname: str) -> str:
            if any(x in fname for x in ["addresses", "places", "connector"]): return "Point"
            if any(x in fname for x in ["segment", "boundary"]): return "Line"
            return "Polygon"

        import h3
        files_generated = 0

        toi_dir = workspaces_dir / "toi"
        toi_dir.mkdir(parents=True, exist_ok=True)
        self.current_out_dir = toi_dir
        
        toi_centers = self._compute_cover_centers(all_h3_cells, 5)
        for center_cell in toi_centers:
            hex_str = hex(center_cell)[2:]
            ring_hexes = h3.grid_disk(hex_str, 5) if hasattr(h3, 'grid_disk') else h3.k_ring(hex_str, 5)
            active_cells = sorted([int(h, 16) for h in ring_hexes if int(h, 16) in all_h3_cells])
            if not active_cells: continue
            
            grid_filter = "h3_index IN (" + ",".join(f"'{c}'" for c in active_cells) + ")"
            
            q_toi, p_toi, r_toi = self._create_minimal_qgis_tree()
            grp_toi = _group(r_toi, f"TOI Skeleton (Center: {center_cell} - Ring 5)")
            self._add_layer(p_toi, grp_toi, f"H3 K-Ring 5 Grid", grid_parquet, grid_filter, "Polygon", "grid")
            self._add_osm_layer(p_toi, r_toi)
            
            ET.ElementTree(q_toi).write(str(toi_dir / f"toi_skeleton_res{self.h3_resolution}_{center_cell}.qgs"), encoding="utf-8", xml_declaration=True)
            files_generated += 1

        modes = [("details", sorted(list(all_h3_cells)), 2), ("overview", self._compute_cover_centers(all_h3_cells, 2), 2)]

        for mode, center_list, ring_size in modes:
            for center_cell in center_list:
                hex_str = hex(center_cell)[2:]
                ring_hexes = h3.grid_disk(hex_str, ring_size) if hasattr(h3, 'grid_disk') else h3.k_ring(hex_str, ring_size)
                active_cells = sorted([int(h, 16) for h in ring_hexes if int(h, 16) in all_h3_cells])
                if not active_cells: continue
                
                grid_filter = "h3_index IN (" + ",".join(f"'{c}'" for c in active_cells) + ")"
                
                axis1_dir = workspaces_dir / mode / "axis_spatial"
                axis1_dir.mkdir(parents=True, exist_ok=True)
                self.current_out_dir = axis1_dir
                q1, p1, r1 = self._create_minimal_qgis_tree()
                grp1 = _group(r1, f"Spatial-First (Center: {center_cell} - Ring {ring_size})")
                self._add_layer(p1, grp1, "H3 K-Ring 2 Grid", grid_parquet, grid_filter, "Polygon", "grid")
                for h3_val in active_cells:
                    hg = _group(grp1, f"res_{self.h3_resolution}_{h3_val}")
                    for pq in parquet_files:
                        if h3_val in file_h3_map.get(pq.name, []):
                            self._add_layer(p1, hg, pq.stem, pq, f"\"{h3_col}_str\" LIKE '%{h3_val}%'", _get_geom(pq.name), "feature")
                self._add_osm_layer(p1, r1)
                ET.ElementTree(q1).write(str(axis1_dir / f"spatial_res{self.h3_resolution}_{center_cell}.qgs"), encoding="utf-8", xml_declaration=True)
                files_generated += 1
                
                axis2_dir = workspaces_dir / mode / "axis_schema"
                axis2_dir.mkdir(parents=True, exist_ok=True)
                self.current_out_dir = axis2_dir
                q2, p2, r2 = self._create_minimal_qgis_tree()
                grp2 = _group(r2, f"Schema-First (Center: {center_cell} - Ring {ring_size})")
                self._add_layer(p2, grp2, "H3 K-Ring 2 Grid", grid_parquet, grid_filter, "Polygon", "grid")
                for pq in parquet_files:
                    valid_cells = [c for c in active_cells if c in file_h3_map.get(pq.name, [])]
                    if not valid_cells: continue
                    pg = _group(grp2, pq.stem)
                    for h3_val in valid_cells:
                        hg = _group(pg, f"res_{self.h3_resolution}_{h3_val}")
                        self._add_layer(p2, hg, pq.stem, pq, f"\"{h3_col}_str\" LIKE '%{h3_val}%'", _get_geom(pq.name), "feature")
                self._add_osm_layer(p2, r2)
                ET.ElementTree(q2).write(str(axis2_dir / f"schema_res{self.h3_resolution}_{center_cell}.qgs"), encoding="utf-8", xml_declaration=True)
                files_generated += 1
                
                axis3_dir = workspaces_dir / mode / "axis_semantic"
                axis3_dir.mkdir(parents=True, exist_ok=True)
                self.current_out_dir = axis3_dir
                q3, p3, r3 = self._create_minimal_qgis_tree()
                grp3 = _group(r3, f"Semantic-First (Center: {center_cell} - Ring {ring_size})")
                self._add_layer(p3, grp3, "H3 K-Ring 2 Grid", grid_parquet, grid_filter, "Polygon", "grid")
                for pq in parquet_files:
                    disc_map = file_disc_h3_map.get(pq.name, {})
                    if not disc_map: continue
                    has_data = any(c in active_cells for cells in disc_map.values() for c in cells)
                    if not has_data: continue
                    
                    pg = _group(grp3, pq.stem)
                    for disc in sorted(disc_map.keys()):
                        valid_cells = [c for c in active_cells if c in disc_map[disc]]
                        if not valid_cells: continue
                        dg = _group(pg, disc)
                        for h3_val in valid_cells:
                            hg = _group(dg, f"res_{self.h3_resolution}_{h3_val}")
                            self._add_layer(p3, hg, pq.stem, pq, f"\"{h3_col}_str\" LIKE '%{h3_val}%' AND \"qgis_misc_str\" LIKE '%{disc}%'", _get_geom(pq.name), "feature", semantic_val=disc)
                self._add_osm_layer(p3, r3)
                ET.ElementTree(q3).write(str(axis3_dir / f"semantic_res{self.h3_resolution}_{center_cell}.qgs"), encoding="utf-8", xml_declaration=True)
                files_generated += 1

        return files_generated

    def generate_fragmentation_workspaces(self, step3_dir: Path, step_id: str = "step_3") -> int:
        """[UI-QGIS-10] Fragmentation Audit generation (Set Cover)."""
        parquet_files = list(step3_dir.glob("*_clipped.parquet"))
        if not parquet_files: return 0
        
        all_h3_cells: Set[int] = set()
        file_h3_map: Dict[str, List[int]] = {}
        
        for pq in parquet_files:
            try:
                rows = self.conn.execute(f"SELECT DISTINCT h3_index FROM read_parquet('{pq.as_posix()}') WHERE h3_index IS NOT NULL").fetchall()
                pq_h3 = [r[0] for r in rows]
                file_h3_map[pq.name] = pq_h3
                all_h3_cells.update(pq_h3)
            except duckdb.Error as e:
                # [GLOBAL-ARC-27] Strict Exception Bubbling
                logger.error(f"[GLOBAL-ARC-27] Failed to query {pq.name} for Fragmentation Audit: {e}")
                raise e
                
        if not all_h3_cells: return 0
        
        workspaces_dir = step3_dir / "workspaces"
        workspaces_dir.mkdir(parents=True, exist_ok=True)
        
        grid_parquet = workspaces_dir / f"h3_grid_fragmentation.parquet"
        self._generate_h3_grid(list(all_h3_cells), grid_parquet)
        
        modes = [
            ("details", sorted(list(all_h3_cells)), 2),
            ("overview", self._compute_cover_centers(all_h3_cells, 2), 2)
        ]
        
        files_generated = 0
        for mode, center_list, ring_size in modes:
            mode_dir = workspaces_dir / mode / "axis_fragmentation"
            mode_dir.mkdir(parents=True, exist_ok=True)
            self.current_out_dir = mode_dir
            
            for center_cell in center_list:
                hex_str = hex(center_cell)[2:]
                import h3
                ring_hexes = h3.grid_disk(hex_str, ring_size) if hasattr(h3, 'grid_disk') else h3.k_ring(hex_str, ring_size)
                active_cells = sorted([int(h, 16) for h in ring_hexes if int(h, 16) in all_h3_cells])
                if not active_cells: continue
                
                grid_filter = "h3_index IN (" + ",".join(f"'{c}'" for c in active_cells) + ")"
                
                q, p, r = self._create_minimal_qgis_tree()
                grp = ET.SubElement(r, 'layer-tree-group', name=f"Fragmentation View (Center: {center_cell} - Ring {ring_size})", expanded="0", checked="Qt::Unchecked")
                
                self._add_layer(p, grp, "H3 K-Ring 2 Grid", grid_parquet, grid_filter, "Polygon", "grid")
                
                for pq in parquet_files:
                    valid_cells = [c for c in active_cells if c in file_h3_map.get(pq.name, [])]
                    if not valid_cells: continue
                    pg = ET.SubElement(grp, 'layer-tree-group', name=pq.stem, expanded="0", checked="Qt::Unchecked")
                    for h3_val in valid_cells:
                        hg = ET.SubElement(pg, 'layer-tree-group', name=f"frag_{h3_val}", expanded="0", checked="Qt::Unchecked")
                        self._add_layer(p, hg, pq.stem, pq, f"\"h3_index_str\" = '{h3_val}'", "Polygon", "feature", label_field="h3_index_str")
                        
                self._add_osm_layer(p, r)
                ET.ElementTree(q).write(str(mode_dir / f"fragmentation_{center_cell}.qgs"), encoding="utf-8", xml_declaration=True)
                files_generated += 1
                
        return files_generated

    def generate_routing_workspaces(self, step4_dir: Path) -> int:
        """[UI-QGIS-11] Routing Audit generation (Set Cover utilizing Macro Cells)."""
        parquet_files = list(step4_dir.glob("isochrones_*.parquet"))
        if not parquet_files: return 0
        
        all_macro_cells: Set[int] = set()
        file_macro_map: Dict[str, List[int]] = {}
        
        for pq in parquet_files:
            try:
                rows = self.conn.execute(f"SELECT DISTINCT h3_macro FROM read_parquet('{pq.as_posix()}') WHERE h3_macro IS NOT NULL").fetchall()
                pq_macro = [r[0] for r in rows]
                file_macro_map[pq.name] = pq_macro
                all_macro_cells.update(pq_macro)
            except duckdb.Error as e:
                # [GLOBAL-ARC-27] Strict Exception Bubbling
                logger.error(f"[GLOBAL-ARC-27] Failed to query {pq.name} for Routing Audit: {e}")
                raise e
                
        if not all_macro_cells: return 0
        
        workspaces_dir = step4_dir / "workspaces"
        workspaces_dir.mkdir(parents=True, exist_ok=True)
        
        grid_parquet = workspaces_dir / f"h3_grid_routing.parquet"
        self._generate_h3_grid(list(all_macro_cells), grid_parquet)
        
        modes = [
            ("details", sorted(list(all_macro_cells)), 1),
            ("overview", self._compute_cover_centers(all_macro_cells, 1), 1)
        ]
        
        files_generated = 0
        for mode, center_list, ring_size in modes:
            mode_dir = workspaces_dir / mode / "axis_routing"
            mode_dir.mkdir(parents=True, exist_ok=True)
            self.current_out_dir = mode_dir
            
            for center_cell in center_list:
                hex_str = hex(center_cell)[2:]
                import h3
                ring_hexes = h3.grid_disk(hex_str, ring_size) if hasattr(h3, 'grid_disk') else h3.k_ring(hex_str, ring_size)
                active_cells = sorted([int(h, 16) for h in ring_hexes if int(h, 16) in all_macro_cells])
                if not active_cells: continue
                
                grid_filter = "h3_index IN (" + ",".join(f"'{c}'" for c in active_cells) + ")"
                
                q, p, r = self._create_minimal_qgis_tree()
                grp = ET.SubElement(r, 'layer-tree-group', name=f"Routing View (Macro Center: {center_cell} - Ring {ring_size})", expanded="0", checked="Qt::Unchecked")
                
                self._add_layer(p, grp, "H3 K-Ring Grid", grid_parquet, grid_filter, "Polygon", "grid")
                
                for active_macro in active_cells:
                    macro_grp = ET.SubElement(grp, 'layer-tree-group', name=f"Macro {active_macro}", expanded="0", checked="Qt::Unchecked")
                    
                    for mode_name in self.costing_models:
                        mode_grp = ET.SubElement(macro_grp, 'layer-tree-group', name=mode_name.capitalize(), expanded="0", checked="Qt::Unchecked")
                        for contour in self.contours:
                            contour_grp = ET.SubElement(mode_grp, 'layer-tree-group', name=f"{contour} min", expanded="0", checked="Qt::Unchecked")
                            
                            for pq in parquet_files:
                                if active_macro not in file_macro_map.get(pq.name, []): continue
                                if f"_{mode_name}_" not in pq.name: continue
                                
                                subset_str = f"\"h3_macro_str\" = '{active_macro}' AND \"contour\" = {contour}"
                                self._add_layer(p, contour_grp, f"Isochrones {contour}m", pq, subset_str, "Polygon", mode_name, label_field="id")
                                
                self._add_osm_layer(p, r)
                ET.ElementTree(q).write(str(mode_dir / f"routing_{center_cell}.qgs"), encoding="utf-8", xml_declaration=True)
                files_generated += 1
                
        return files_generated