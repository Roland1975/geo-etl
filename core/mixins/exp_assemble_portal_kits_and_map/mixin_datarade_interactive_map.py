# core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_interactive_map.py

import html
import json
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import h3
import pyarrow.parquet as pq
import pyproj
from shapely.geometry import Polygon, shape
from shapely.ops import unary_union

from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_sql_basemap import MINIMAP_VIEWPORT
from core.mixins.exp_assemble_portal_kits_and_map.mixin_lots_interactive_svg import BANNED_VIOLET_HEX_CODES

INTERACTIVE_MAP_JS_FILENAME: str = "interactive_map.js"

_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_UNRESOLVED_PH_RE = re.compile(r"\{[A-Za-z0-9_]+\}")
_BRUSSELS_FORBIDDEN_RE = re.compile(r"\b(?:luxembourg|cross-border|sample_arlon_lux_border)\b", re.IGNORECASE)
_IDENT_RE = re.compile(r"^[A-Za-z0-9_]+$")


class DataradeInteractiveMapMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Interactive MapLibre GL JS widget with offline SVG fallback, exports & map_view overrides."""

    def build_interactive_map_css(self: Any) -> str:
        """1. Returns dark-theme CSS for .tbl-wrap, compact .sql-preview-tbl, .imap-* controls and @media print (0 zebra words, 0 violet)."""
        return "\n".join([
            ".tbl-wrap,.sql-preview-wrap{overflow-x:auto;width:100%;margin:10px 0;-webkit-overflow-scrolling:touch;}",
            ".sql-preview-tbl{width:100%;margin:0;font-size:11px;overflow:visible;}",
            ".sql-preview-tbl th,.sql-preview-tbl td{padding:4px 6px;white-space:nowrap;}",
            ".sql-preview-tbl tbody tr{cursor:pointer;}.sql-preview-tbl tbody tr.imap-row-active td{background:#164E63;color:var(--txt);}",
            ".imap-shell{margin-top:8px;}",
            ".imap-toolbar{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;font-size:12px;}",
            ".imap-status{color:var(--muted);font-size:11px;font-weight:600;}",
            ".imap-actions{display:flex;flex-wrap:wrap;gap:6px;align-items:center;}",
            ".imap-btn{background:var(--panel);color:var(--cyan);border:1px solid var(--border-hi);border-radius:6px;padding:3px 9px;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;text-decoration:none;}",
            ".imap-btn:hover{border-color:var(--cyan);color:var(--txt);text-decoration:none;}.imap-btn.is-active{background:#164E63;border-color:var(--cyan);color:var(--txt);}",
            ".imap-canvas{display:none;width:100%;height:460px;border-radius:6px;border:1px solid var(--border-hi);overflow:hidden;background:#E0F2FE;position:relative;}",
            ".sql-map.is-live-map > img{display:none;}.sql-map.is-live-map .imap-canvas{display:block;}",
            ".imap-marker{width:24px;height:24px;border-radius:999px;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;color:#FFFFFF;border:2px solid #FFFFFF;cursor:pointer;box-shadow:0 1px 4px rgba(15,23,42,.45);}",
            ".imap-marker-direct{background:#1E40AF;}.imap-marker-centroid{background:#0F766E;}.imap-marker.is-active{background:#F59E0B;color:#0F172A;transform:scale(1.18);z-index:5;}",
            ".imap-cmdbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-top:6px;padding:6px 8px;background:var(--panel);border:1px solid var(--border);border-radius:6px;font-size:11px;}",
            ".imap-bbox{color:var(--muted);white-space:nowrap;}.imap-cmd{flex:1 1 320px;color:var(--amber);overflow-x:auto;white-space:nowrap;}",
            "@media print{.tbl-wrap,.sql-preview-wrap{overflow:visible!important;}.sql-preview-tbl{table-layout:fixed;width:100%;font-size:9px;}.sql-preview-tbl th,.sql-preview-tbl td{padding:3px 4px;white-space:normal;word-break:break-word;overflow-wrap:anywhere;}.imap-shell,.imap-toolbar,.imap-canvas,.imap-cmdbar,.copy-sql-btn{display:none!important;}.sql-map > img,.sql-map.is-live-map > img{display:block!important;}}",
        ]) + "\n"

    def build_interactive_map_js(self: Any) -> str:
        """2. Returns pure ES5 interactive_map.js (0 backticks): dynamic MapLibre GL JS + offline SVG fallback + row sync + PNG/SVG export + make cmd."""
        return "\n".join([
            "(function(){'use strict';",
            "var shells=document.querySelectorAll('.imap-shell[data-imap]');if(!shells.length){return;}",
            "var ML_JS='https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js',ML_CSS='https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css';",
            "var STYLE_URL='https://tiles.openfreemap.org/styles/positron';",
            "function copyText(txt,btn){var done=function(){var old=btn.textContent;btn.textContent='Copied!';setTimeout(function(){btn.textContent=old;},1400);};var fb=function(){var a=document.createElement('textarea');a.value=txt;a.style.position='fixed';a.style.opacity='0';document.body.appendChild(a);a.select();try{document.execCommand('copy');}catch(_e){}document.body.removeChild(a);done();};if(navigator.clipboard&&navigator.clipboard.writeText){try{navigator.clipboard.writeText(txt).then(done,fb);}catch(_e){fb();}}else{fb();}}",
            "function triggerDl(href,fname){var a=document.createElement('a');a.href=href;a.download=fname;document.body.appendChild(a);a.click();document.body.removeChild(a);}",
            "function loadMl(cb){if(window.maplibregl){cb(true);return;}if(typeof navigator!=='undefined'&&navigator.onLine===false){cb(false);return;}var done=false,fin=function(ok){if(done){return;}done=true;clearTimeout(tm);cb(ok&&!!window.maplibregl);};var tm=setTimeout(function(){fin(false);},3500);var l=document.createElement('link');l.rel='stylesheet';l.href=ML_CSS;document.head.appendChild(l);var s=document.createElement('script');s.src=ML_JS;s.async=true;s.onload=function(){fin(true);};s.onerror=function(){fin(false);};document.head.appendChild(s);}",
            "function drawImgPng(imgEl,w,h,fn,svgHref){try{var c=document.createElement('canvas');c.width=w;c.height=h;var ctx=c.getContext('2d');if(!ctx){triggerDl(svgHref,fn.replace(/\\.png$/,'.svg'));return;}ctx.fillStyle='#F8FAFC';ctx.fillRect(0,0,w,h);var iw=imgEl.naturalWidth||1200,ih=imgEl.naturalHeight||560,sc=Math.min(w/iw,h/ih),dw=iw*sc,dh=ih*sc;ctx.drawImage(imgEl,(w-dw)*0.5,(h-dh)*0.5,dw,dh);triggerDl(c.toDataURL('image/png'),fn);}catch(_e){triggerDl(svgHref,fn.replace(/\\.png$/,'.svg'));}}",
            "function drawLivePng(mapObj,pts,w,h,fn,imgEl,svgHref){try{var src=mapObj.getCanvas(),c=document.createElement('canvas');c.width=w;c.height=h;var ctx=c.getContext('2d');if(!ctx){drawImgPng(imgEl,w,h,fn,svgHref);return;}ctx.fillStyle='#F8FAFC';ctx.fillRect(0,0,w,h);ctx.drawImage(src,0,0,w,h);var rw=src.clientWidth||1,rh=src.clientHeight||1;for(var i=0;i<pts.length;i++){var p=pts[i],pr=mapObj.project([p.lon,p.lat]),x=pr.x*(w/rw),y=pr.y*(h/rh);ctx.beginPath();ctx.arc(x,y,12,0,Math.PI*2);ctx.fillStyle=(p.kind==='centroid')?'#0F766E':'#1E40AF';ctx.fill();ctx.lineWidth=2;ctx.strokeStyle='#FFFFFF';ctx.stroke();ctx.fillStyle='#FFFFFF';ctx.font='bold 11px sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(String(p.rank),x,y);}triggerDl(c.toDataURL('image/png'),fn);}catch(_e){drawImgPng(imgEl,w,h,fn,svgHref);}}",
            "function initShell(shell,hasMl){",
            "  var cfg;try{cfg=JSON.parse(shell.getAttribute('data-imap')||'{}');}catch(_e){return;}",
            "  var fig=shell.closest('figure.sql-map');if(!fig){return;}",
            "  var imgEl=fig.querySelector('img'),card=fig.closest('.sql-alt,.sql-card');",
            "  var tbl=card?card.querySelector('table.sql-preview-tbl'):null,tbody=tbl?tbl.querySelector('tbody'):null;",
            "  var statusEl=shell.querySelector('.imap-status'),toggleBtn=shell.querySelector('[data-imap-act=\"toggle\"]');",
            "  var p12=shell.querySelector('[data-imap-act=\"png1200\"]'),p16=shell.querySelector('[data-imap-act=\"png1600\"]');",
            "  var copyBtn=shell.querySelector('[data-imap-act=\"copycmd\"]'),bboxEl=shell.querySelector('.imap-bbox'),cmdEl=shell.querySelector('.imap-cmd'),canvasEl=shell.querySelector('.imap-canvas');",
            "  var pts=Array.isArray(cfg.points)?cfg.points:[],markers=[],mapObj=null;",
            "  function selectIdx(idx){if(tbody){for(var r=0;r<tbody.rows.length;r++){tbody.rows[r].classList.toggle('imap-row-active',r===idx);}}for(var m=0;m<markers.length;m++){markers[m].classList.toggle('is-active',m===idx);}}",
            "  if(tbody){for(var ri=0;ri<tbody.rows.length;ri++){(function(rowIdx){tbody.rows[rowIdx].addEventListener('click',function(){selectIdx(rowIdx);if(mapObj&&pts[rowIdx]&&fig.classList.contains('is-live-map')){mapObj.easeTo({center:[pts[rowIdx].lon,pts[rowIdx].lat],zoom:Math.max(mapObj.getZoom(),14)});}});})(ri);}}",
            "  if(copyBtn&&cmdEl){copyBtn.addEventListener('click',function(){copyText(cmdEl.textContent||'',copyBtn);});}",
            "  function bindPng(btn,w,h){if(!btn){return;}btn.addEventListener('click',function(){var fn=cfg.route_id+'_'+cfg.query_key+'_'+w+'x'+h+'.png';if(mapObj&&fig.classList.contains('is-live-map')){drawLivePng(mapObj,pts,w,h,fn,imgEl,cfg.svg);}else if(imgEl){drawImgPng(imgEl,w,h,fn,cfg.svg);}});}",
            "  bindPng(p12,1200,560);bindPng(p16,1600,900);",
            "  if(!hasMl||!canvasEl||!pts.length){if(statusEl){statusEl.textContent='Static SVG fallback (offline)';}return;}",
            "  try{",
            "    var loaded=false;",
            "    fig.classList.add('is-live-map');",
            "    mapObj=new window.maplibregl.Map({container:canvasEl,style:STYLE_URL,center:[pts[0].lon,pts[0].lat],zoom:12,preserveDrawingBuffer:true});",
            "    mapObj.addControl(new window.maplibregl.NavigationControl({showCompass:false}),'top-right');",
            "    var b=new window.maplibregl.LngLatBounds();",
            "    for(var i=0;i<pts.length;i++){(function(idx){var p=pts[idx];b.extend([p.lon,p.lat]);var el=document.createElement('div');el.className='imap-marker '+(p.kind==='centroid'?'imap-marker-centroid':'imap-marker-direct');el.textContent=String(p.rank);el.title=p.label||('Location #'+p.rank);el.addEventListener('click',function(ev){ev.stopPropagation();selectIdx(idx);if(tbody&&tbody.rows[idx]){tbody.rows[idx].scrollIntoView({block:'nearest'});}});new window.maplibregl.Marker({element:el}).setLngLat([p.lon,p.lat]).setPopup(new window.maplibregl.Popup({offset:14}).setText(p.rank+'. '+(p.label||''))).addTo(mapObj);markers.push(el);})(i);}",
            "    var syncView=function(){if(!mapObj){return;}var mb=mapObj.getBounds(),bs=mb.getWest().toFixed(5)+','+mb.getSouth().toFixed(5)+','+mb.getEast().toFixed(5)+','+mb.getNorth().toFixed(5);if(bboxEl){bboxEl.textContent='BBOX: '+bs+' | z='+mapObj.getZoom().toFixed(2);}if(cmdEl){cmdEl.textContent='make exp-docs map_view=\"'+cfg.route_id+':'+cfg.query_key+':'+bs+'\"';}};",
            "    mapObj.on('load',function(){loaded=true;if(cfg.perimeter&&cfg.perimeter.type&&cfg.perimeter.coordinates){mapObj.addSource('territory-perimeter',{type:'geojson',data:{type:'Feature',properties:{},geometry:cfg.perimeter}});mapObj.addLayer({id:'territory-perimeter-fill',type:'fill',source:'territory-perimeter',paint:{'fill-color':'#93C5FD','fill-opacity':0.18}});mapObj.addLayer({id:'territory-perimeter-line',type:'line',source:'territory-perimeter',paint:{'line-color':'#2563EB','line-width':1.5,'line-opacity':0.55}});}if(pts.length>1){mapObj.fitBounds(b,{padding:48,maxZoom:15.5,duration:0});}else{mapObj.jumpTo({center:[pts[0].lon,pts[0].lat],zoom:14.5});}syncView();});",
            "    mapObj.on('error',function(){if(!loaded){fig.classList.remove('is-live-map');if(toggleBtn){toggleBtn.hidden=true;}if(statusEl){statusEl.textContent='Static SVG fallback (basemap unavailable)';}}});",
            "    mapObj.on('moveend',syncView);mapObj.on('zoomend',syncView);",
            "    if(statusEl){statusEl.textContent='Interactive MapLibre (OpenFreeMap / OSM)';}",
            "    if(toggleBtn){toggleBtn.hidden=false;toggleBtn.textContent='Static SVG';toggleBtn.addEventListener('click',function(){var live=fig.classList.toggle('is-live-map');toggleBtn.textContent=live?'Static SVG':'MapLibre';if(statusEl){statusEl.textContent=live?'Interactive MapLibre (OpenFreeMap / OSM)':'Static SVG (1200x560)';}if(live&&mapObj){mapObj.resize();}});}",
            "  }catch(_e){fig.classList.remove('is-live-map');if(statusEl){statusEl.textContent='Static SVG fallback (WebGL unavailable)';}}",
            "}",
            "loadMl(function(hasMl){for(var i=0;i<shells.length;i++){initShell(shells[i],hasMl);}});",
            "})();",
        ]) + "\n"

    def render_interactive_map_widget(
        self: Any, route_id: str, query_key: str, query_label: str,
        points: Sequence[Mapping[str, Any]], rel_svg: str, territory_slug: str = "",
        perimeter_geom: Optional[Any] = None,
    ) -> str:
        """3. Emits <figure class="sql-map"><img ...><div class="imap-shell" data-imap="...">...</div><figcaption>...</figcaption></figure>."""
        r_id, q_k, r_svg, q_lbl = str(route_id).strip(), str(query_key).strip(), str(rel_svg).strip(), str(query_label).strip()
        if not r_id or not q_k or not r_svg:
            raise ValueError("[REG-EXP-03] Missing route_id, query_key or rel_svg for interactive map widget.")
        pts_clean: List[Dict[str, Any]] = []
        for idx, pt in enumerate(list(points)[:10], start=1):
            lat_v = pt["lat"] if "lat" in pt else None
            lon_v = pt["lon"] if "lon" in pt else None
            if lat_v is None or lon_v is None or isinstance(lat_v, bool) or isinstance(lon_v, bool):
                continue
            f_lat, f_lon = float(lat_v), float(lon_v)
            if not (math.isfinite(f_lat) and math.isfinite(f_lon)) or not (-90.0 <= f_lat <= 90.0 and -180.0 <= f_lon <= 180.0):
                continue
            rk = int(pt["rank"]) if ("rank" in pt and pt["rank"] is not None) else idx
            mk = str(pt["kind"]).strip() if ("kind" in pt and pt["kind"] is not None) else "direct"
            lb = str(pt["label"]).replace("`", "").strip() if ("label" in pt and pt["label"] is not None) else f"Location #{rk}"
            pts_clean.append({"rank": rk, "lat": round(f_lat, 5), "lon": round(f_lon, 5), "kind": mk, "label": lb})
        if pts_clean:
            lons, lats = [p["lon"] for p in pts_clean], [p["lat"] for p in pts_clean]
            lo0, lo1, la0, la1 = min(lons), max(lons), min(lats), max(lats)
            dlon, dlat = max((lo1 - lo0) * 0.20, 0.008), max((la1 - la0) * 0.20, 0.005)
            bbox_s = f"{max(-180.0, lo0 - dlon):.5f},{max(-90.0, la0 - dlat):.5f},{min(180.0, lo1 + dlon):.5f},{min(90.0, la1 + dlat):.5f}"
        else:
            bbox_s = "4.33000,50.80000,4.39000,50.83000"
        perim_out: Optional[Dict[str, Any]] = None
        if perimeter_geom is not None:
            perim_cache: Dict[Any, Optional[Dict[str, Any]]] = self.__dict__.setdefault("_imap_perimeter_cache", {})
            c_key: Any = ("path", perimeter_geom.as_posix()) if isinstance(perimeter_geom, Path) else (("geom", str(territory_slug).strip(), id(perimeter_geom)) if isinstance(perimeter_geom, Mapping) else None)
            if c_key is not None and c_key in perim_cache:
                perim_out = perim_cache[c_key]
            elif c_key is not None:
                g_sh: Any = None
                if isinstance(perimeter_geom, Path) and perimeter_geom.is_file():
                    tbl_h9 = pq.read_table(perimeter_geom.as_posix(), columns=["h3_res9"])
                    h9_strs = sorted({(h3.int_to_str(int(v)) if isinstance(v, int) else str(v).strip()) for v in tbl_h9.column("h3_res9").to_pylist() if v is not None and not isinstance(v, bool)})
                    polys_h9: List[Polygon] = []
                    for h9s in h9_strs:
                        if h3.is_valid_cell(h9s):
                            ring = [(float(lon), float(lat)) for lat, lon in h3.cell_to_boundary(h9s)]
                            ring.append(ring[0])
                            polys_h9.append(Polygon(ring))
                    if polys_h9:
                        g_sh = unary_union(polys_h9)
                elif isinstance(perimeter_geom, Mapping) and "type" in perimeter_geom and "coordinates" in perimeter_geom:
                    g_sh = shape(perimeter_geom)
                if g_sh is not None and not g_sh.is_empty:
                    if not g_sh.is_valid:
                        g_sh = g_sh.buffer(0)
                    minx, miny, maxx, maxy = g_sh.bounds
                    span_deg = max(float(maxx) - float(minx), float(maxy) - float(miny))
                    g_simp = g_sh.simplify(max(0.0003, min(0.006, span_deg * 0.0015)), preserve_topology=True)
                    poly_parts = [g_simp] if g_simp.geom_type == "Polygon" else ([gp for gp in g_simp.geoms if gp.geom_type == "Polygon"] if g_simp.geom_type in ("MultiPolygon", "GeometryCollection") else [])
                    rings_all: List[List[List[List[float]]]] = []
                    for poly in poly_parts:
                        if poly.is_empty:
                            continue
                        ext_r = [[round(float(x), 5), round(float(y), 5)] for x, y in poly.exterior.coords]
                        if len(ext_r) < 4:
                            continue
                        p_rings: List[List[List[float]]] = [ext_r]
                        for hole in poly.interiors:
                            hr = [[round(float(x), 5), round(float(y), 5)] for x, y in hole.coords]
                            if len(hr) >= 4:
                                p_rings.append(hr)
                        rings_all.append(p_rings)
                    if len(rings_all) == 1:
                        perim_out = {"type": "Polygon", "coordinates": rings_all[0]}
                    elif len(rings_all) > 1:
                        perim_out = {"type": "MultiPolygon", "coordinates": rings_all}
                perim_cache[c_key] = perim_out
        cmd_s = f'make exp-docs map_view="{r_id}:{q_k}:{bbox_s}"'
        payload_obj: Dict[str, Any] = {"route_id": r_id, "query_key": q_k, "label": q_lbl.replace("`", ""), "svg": r_svg, "points": pts_clean}
        if perim_out is not None:
            payload_obj["perimeter"] = perim_out
        payload_json = json.dumps(payload_obj, ensure_ascii=True, separators=(",", ":"))
        esc_svg, esc_qk, esc_json = html.escape(r_svg, quote=True), html.escape(q_k, quote=True), html.escape(payload_json, quote=True)
        esc_dl, esc_bbox, esc_cmd = html.escape(f"{r_id}_{q_k}.svg", quote=True), html.escape(bbox_s), html.escape(cmd_s)
        out_html = (
            f'<figure class="sql-map"><img src="{esc_svg}" alt="Spatial preview - {esc_qk}" loading="lazy">'
            f'<div class="imap-shell" data-imap="{esc_json}">'
            f'<div class="imap-toolbar"><span class="imap-status">Static SVG (1200x560)</span>'
            f'<div class="imap-actions"><button type="button" class="imap-btn" data-imap-act="toggle" hidden>Static SVG</button>'
            f'<button type="button" class="imap-btn" data-imap-act="png1200">PNG 1200x560</button>'
            f'<button type="button" class="imap-btn" data-imap-act="png1600">PNG 1600x900</button>'
            f'<a class="imap-btn" href="{esc_svg}" download="{esc_dl}">SVG</a></div></div>'
            f'<div class="imap-canvas" aria-label="Interactive map - {esc_qk}"></div>'
            f'<div class="imap-cmdbar"><span class="imap-bbox">BBOX: {esc_bbox}</span>'
            f'<code class="imap-cmd">{esc_cmd}</code>'
            f'<button type="button" class="imap-btn" data-imap-act="copycmd">Copy cmd</button></div></div>'
            f'<figcaption>Spatial preview (OGC:CRS84) — <code>{esc_qk}</code></figcaption></figure>'
        )
        if _BANNED_CRS_RE.search(out_html) or _UNRESOLVED_PH_RE.search(out_html) or "`" in out_html or any(hx.upper() in out_html.upper() for hx in BANNED_VIOLET_HEX_CODES):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Hygiene violation in interactive map widget '{r_id}:{q_k}'.")
        if str(territory_slug).strip() == "sample_brussels_uccle" and _BRUSSELS_FORBIDDEN_RE.search(out_html):
            raise ValueError(f"[REG-EXP-03] Forbidden Luxembourg/Cross-Border leak in interactive map widget '{r_id}:{q_k}'.")
        return out_html

    def parse_map_view_overrides(
        self: Any, raw_spec: str, metric_crs: str,
    ) -> Dict[Tuple[str, str], Tuple[float, float, float, float]]:
        """4. Fail-Fast parses 'route_id:qid:min_lon,min_lat,max_lon,max_lat;...' (OGC:CRS84) into metric_crs viewport bounds (780/462 ratio)."""
        spec_s = str(raw_spec).strip().strip('"').strip("'")
        clean_crs = str(metric_crs).strip().strip('"').strip("'")
        if not clean_crs or _BANNED_CRS_RE.search(clean_crs):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] Invalid or banned metric_crs for map_view override: {metric_crs!r}.")
        if not spec_s:
            return {}
        if _BANNED_CRS_RE.search(spec_s):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in map_view override: {raw_spec!r}.")
        try:
            tf = pyproj.Transformer.from_crs("OGC:CRS84", clean_crs, always_xy=True)
        except Exception as exc:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Failed to initialize OGC:CRS84 -> '{clean_crs}' transformer: {exc}") from exc
        entries = [tok.strip() for tok in spec_s.split(";") if tok.strip()]
        if not entries:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Empty or malformed map_view override: {raw_spec!r}.")
        ar = float(MINIMAP_VIEWPORT[2]) / max(1.0, float(MINIMAP_VIEWPORT[3]))
        overrides: Dict[Tuple[str, str], Tuple[float, float, float, float]] = {}
        for item in entries:
            parts = item.split(":")
            if len(parts) != 3:
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid map_view item '{item}' (expected 'route_id:qid:min_lon,min_lat,max_lon,max_lat').")
            r_id, q_id, bbox_raw = (p.strip() for p in parts)
            if not _IDENT_RE.fullmatch(r_id) or not _IDENT_RE.fullmatch(q_id):
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid route_id/qid identifier in map_view item '{item}'.")
            if (r_id, q_id) in overrides:
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Duplicate map_view override key '{r_id}:{q_id}'.")
            coords_s = [c.strip() for c in bbox_raw.split(",")]
            if len(coords_s) != 4:
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid BBOX in map_view item '{item}' (expected 4 OGC:CRS84 floats).")
            try:
                lo0, la0, lo1, la1 = (float(c) for c in coords_s)
            except ValueError as exc:
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Non-numeric BBOX coordinate in map_view item '{item}': {exc}") from exc
            if not all(math.isfinite(v) for v in (lo0, la0, lo1, la1)) or not (-180.0 <= lo0 < lo1 <= 180.0) or not (-90.0 <= la0 < la1 <= 90.0):
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] Out-of-range OGC:CRS84 BBOX in map_view item '{item}'.")
            proj_pts = [tf.transform(cx, cy) for cx, cy in ((lo0, la0), (lo1, la0), (lo1, la1), (lo0, la1))]
            xs, ys = [float(p[0]) for p in proj_pts], [float(p[1]) for p in proj_pts]
            min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
            if not all(math.isfinite(v) for v in (min_x, max_x, min_y, max_y)) or max_x <= min_x or max_y <= min_y:
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Degenerate projected BBOX in map_view item '{item}'.")
            sx, sy = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
            if sx / sy < ar:
                mx_c, hx_c = (min_x + max_x) * 0.5, sy * ar * 0.5
                min_x, max_x = mx_c - hx_c, mx_c + hx_c
            else:
                my_c, hy_c = (min_y + max_y) * 0.5, (sx / ar) * 0.5
                min_y, max_y = my_c - hy_c, my_c + hy_c
            overrides[(r_id, q_id)] = (min_x, max_x, min_y, max_y)
        return overrides
