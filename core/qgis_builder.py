# core/qgis_builder.py
# VERSION ID: 02
import os
import xml.etree.ElementTree as ET
import hashlib
from pathlib import Path
from typing import Optional, Tuple

class QGISBuilder:
    """
    [UI-QGIS-01] Distributed QGIS Workspace builder engine.
    Handles pure XML ElementTree construction and style routing logic.
    """
    
    LAMBERT_2008_WKT = 'PROJCRS["BD72 / Belgian Lambert 2008",BASEGEOGCRS["BD72",DATUM["Reseau National Belge 1972",ELLIPSOID["International 1924",6378388,297,LENGTHUNIT["metre",1]]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4272]],CONVERSION["Belgian Lambert 2008",METHOD["Lambert Conic Conformal (2SP)",ID["EPSG",9802]],PARAMETER["Latitude of false origin",50.797815,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8821]],PARAMETER["Longitude of false origin",4.35921583333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8822]],PARAMETER["Latitude of 1st standard parallel",49.8333333333333,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8823]],PARAMETER["Latitude of 2nd standard parallel",51.1666666666667,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8824]],PARAMETER["Easting at false origin",649328,LENGTHUNIT["metre",1],ID["EPSG",8826]],PARAMETER["Northing at false origin",665262,LENGTHUNIT["metre",1],ID["EPSG",8827]]],CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",1]],AXIS["northing (Y)",north,ORDER[2],LENGTHUNIT["metre",1]],USAGE[SCOPE["Engineering survey, topographic mapping."],AREA["Belgium - onshore."],BBOX[49.5,2.5,51.51,6.4]],ID["EPSG",3812]]'
    LAMBERT_2008_PROJ4 = '+proj=lcc +lat_1=49.8333333333333 +lat_2=51.1666666666667 +lat_0=50.797815 +lon_0=4.35921583333333 +x_0=649328 +y_0=665262 +ellps=intl +towgs84=-106.8686,52.2978,-103.7239,0.3366,-0.457,1.8422,-1.2747 +units=m +no_defs'
    EPSG_3857_WKT = 'PROJCRS["WGS 84 / Pseudo-Mercator",BASEGEOGCRS["WGS 84",DATUM["World Geodetic System 1984",ELLIPSOID["WGS 84",6378137,298.257223563,LENGTHUNIT["metre",1]]],PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4326]],CONVERSION["Popular Visualisation Pseudo-Mercator",METHOD["Popular Visualisation Pseudo Mercator",ID["EPSG",1024]],PARAMETER["Latitude of natural origin",0,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8801]],PARAMETER["Longitude of natural origin",0,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8802]],PARAMETER["False easting",0,LENGTHUNIT["metre",1],ID["EPSG",8806]],PARAMETER["False northing",0,LENGTHUNIT["metre",1],ID["EPSG",8807]]],CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",1]],AXIS["northing (Y)",north,ORDER[2],LENGTHUNIT["metre",1]],USAGE[SCOPE["Web mapping and visualisation."],AREA["World between 85.06°S and 85.06°N."],BBOX[-85.06,-180,85.06,180]],ID["EPSG",3857]]'

    @classmethod
    def build_crs_element(cls, parent: ET.Element, epsg: int = 3812, is_project: bool = False) -> None:
        if is_project:
            spatialrefsys = ET.SubElement(parent, 'spatialrefsys', nativeFormat="Wkt")
        else:
            srs = ET.SubElement(parent, 'srs')
            spatialrefsys = ET.SubElement(srs, 'spatialrefsys', nativeFormat="Wkt")
            
        if epsg == 3812:
            ET.SubElement(spatialrefsys, 'wkt').text = cls.LAMBERT_2008_WKT
            ET.SubElement(spatialrefsys, 'proj4').text = cls.LAMBERT_2008_PROJ4
            ET.SubElement(spatialrefsys, 'srid').text = "3812"
            ET.SubElement(spatialrefsys, 'authid').text = "EPSG:3812"
        elif epsg == 3857:
            ET.SubElement(spatialrefsys, 'wkt').text = cls.EPSG_3857_WKT
            ET.SubElement(spatialrefsys, 'proj4').text = "+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 +x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +wktext +no_defs"
            ET.SubElement(spatialrefsys, 'srid').text = "3857"
            ET.SubElement(spatialrefsys, 'authid').text = "EPSG:3857"

    @classmethod
    def build_renderer_element(cls, maplayer: ET.Element, color_mode: str, geom_type: str, semantic_val: Optional[str] = None) -> None:
        if color_mode == "grid": color = "255,180,50"
        elif color_mode == "auto": color = "30,120,250"
        elif color_mode == "bicycle": color = "230,100,50"
        elif color_mode == "pedestrian": color = "50,200,100"
        elif color_mode == "transit": color = "168,85,247"
        elif color_mode == "valhalla": color = "150,150,150"
        elif color_mode == "hull": color = "30,200,100"
        elif semantic_val:
            hash_val = int(hashlib.md5(semantic_val.encode('utf-8')).hexdigest(), 16)
            color = f"{50 + (hash_val & 0xFF) % 150},{50 + ((hash_val >> 8) & 0xFF) % 150},{50 + ((hash_val >> 16) & 0xFF) % 150}"
        else:
            if geom_type == "Point": color = "220,100,50"
            elif geom_type == "Line": color = "50,150,220"
            else: color = "50,200,100"

        renderer = ET.SubElement(maplayer, 'renderer-v2', type="singleSymbol", symbollevels="0", forceraster="0", enableorderby="0")
        symbols = ET.SubElement(renderer, 'symbols')
        
        if color_mode == "valhalla":
            alpha = "0.2"
        elif color_mode == "grid" or color_mode == "hull":
            alpha = "0.4"
        else:
            alpha = "0.8"
        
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
            
            if color_mode == "valhalla":
                ET.SubElement(layer, 'prop', k="outline_color", v="100,100,100,255")
                ET.SubElement(layer, 'prop', k="outline_style", v="dash")
                ET.SubElement(layer, 'prop', k="outline_width", v="0.4")
                ET.SubElement(layer, 'prop', k="style", v="solid")
            elif color_mode == "hull":
                ET.SubElement(layer, 'prop', k="outline_color", v=f"{color},255")
                ET.SubElement(layer, 'prop', k="outline_width", v="0.6")
                ET.SubElement(layer, 'prop', k="style", v="no")
            else:
                ET.SubElement(layer, 'prop', k="outline_color", v="30,30,30,255")
                ET.SubElement(layer, 'prop', k="outline_width", v="0.5" if color_mode == "grid" else "0.2")
                ET.SubElement(layer, 'prop', k="style", v="no" if color_mode == "grid" else "solid")
            
        ET.SubElement(maplayer, 'blendMode').text = "0"

    @classmethod
    def create_minimal_qgis_tree(cls) -> Tuple[ET.Element, ET.Element, ET.Element]:
        qgis = ET.Element('qgis', version="3.40.7-Bratislava")
        project_crs = ET.SubElement(qgis, 'projectCrs')
        cls.build_crs_element(project_crs, epsg=3812, is_project=True)
        projectlayers = ET.SubElement(qgis, 'projectlayers')
        
        # [UI-QGIS-04] Strict UX Anti-Crash State
        layer_tree_root = ET.SubElement(qgis, 'layer-tree-group', name="", expanded="0", checked="Qt::Unchecked")
        
        properties = ET.SubElement(qgis, 'properties')
        spatial_ref_sys = ET.SubElement(properties, 'SpatialRefSys')
        ET.SubElement(spatial_ref_sys, 'ProjectCrs', type="QString").text = "EPSG:3812"
        ET.SubElement(spatial_ref_sys, 'ProjectCRSID', type="int").text = "3812"
        ET.SubElement(spatial_ref_sys, 'ProjectCRSProj4String', type="QString").text = cls.LAMBERT_2008_PROJ4
        ET.SubElement(spatial_ref_sys, 'ProjectionsEnabled', type="int").text = "1"
        
        return qgis, projectlayers, layer_tree_root

    @classmethod
    def add_osm_layer(cls, projectlayers: ET.Element, layer_tree_root: ET.Element) -> None:
        layer_id = "osm_base_layer_1"
        ET.SubElement(layer_tree_root, 'layer-tree-layer', name="OpenStreetMap", id=layer_id, expanded="0", checked="Qt::Checked", providerKey="wms")
        
        maplayer = ET.SubElement(projectlayers, 'maplayer', type="raster", hasScaleBasedVisibilityFlag="0")
        ET.SubElement(maplayer, 'id').text = layer_id
        ET.SubElement(maplayer, 'layername').text = "OpenStreetMap"
        cls.build_crs_element(maplayer, epsg=3857, is_project=False)
        ET.SubElement(maplayer, 'provider').text = "wms"
        ET.SubElement(maplayer, 'datasource').text = "type=xyz&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png&zmax=19&zmin=0"
        
        pipe = ET.SubElement(maplayer, 'pipe')
        ET.SubElement(pipe, 'rasterrenderer', type="singlebandcolordata", opacity="1", alphaBand="-1", band="1")

    @classmethod
    def add_labeling(cls, maplayer: ET.Element, field_name: str) -> None:
        labeling = ET.SubElement(maplayer, 'labeling', type="simple")
        settings = ET.SubElement(labeling, 'settings', calloutType="simple")
        text_style = ET.SubElement(settings, 'text-style', fieldName=field_name, fontSize="8", textColor="0,0,0,255", isExpression="0")
        ET.SubElement(text_style, 'text-buffer', bufferDraw="1", bufferColor="255,255,255,255", bufferSize="0.8", bufferOpacity="0.8")

    @classmethod
    def add_layer(cls, projectlayers: ET.Element, parent_group: ET.Element, layer_name: str, file_path: Path, subset_string: str, current_out_dir: Path, h3_resolution: int, geom_type: str = "Polygon", color_mode: str = "feature", semantic_val: Optional[str] = None, label_field: Optional[str] = None) -> None:
        layer_id = f"lyr_{hash(layer_name + subset_string + str(file_path))}".replace('-', 'M')
        
        # [UI-QGIS-04] Default Unchecked
        ET.SubElement(parent_group, 'layer-tree-layer', name=layer_name, id=layer_id, expanded="0", checked="Qt::Checked" if color_mode=="grid" else "Qt::Unchecked", providerKey="ogr")
        
        maplayer = ET.SubElement(projectlayers, 'maplayer', type="vector", geometry=geom_type)
        ET.SubElement(maplayer, 'id').text = layer_id
        ET.SubElement(maplayer, 'layername').text = layer_name
        cls.build_crs_element(maplayer, epsg=3812, is_project=False)
        cls.build_renderer_element(maplayer, color_mode, geom_type, semantic_val)
        
        rel_path = os.path.relpath(str(file_path), str(current_out_dir)).replace('\\', '/')
        ET.SubElement(maplayer, 'datasource').text = f"{rel_path}|subset={subset_string}"
        ET.SubElement(maplayer, 'provider').text = "ogr"
        ET.SubElement(maplayer, 'subsetString').text = subset_string
        
        if label_field:
            cls.add_labeling(maplayer, label_field)
        else:
            field_name = "h3_index" if color_mode == "grid" else f"h3_res{h3_resolution}_str"
            cls.add_labeling(maplayer, field_name)