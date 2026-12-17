# core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_interactive_map.py

import html
import json
import math
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyproj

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
            ".imap-stage{display:none;grid-template-columns:minmax(0,2.1fr) minmax(240px,1fr);gap:10px;align-items:stretch;}",
            ".imap-canvas{display:none;width:100%;height:460px;border-radius:6px;border:1px solid var(--border-hi);overflow:hidden;background:#E0F2FE;position:relative;}",
            ".sql-map.is-live-map > img{display:none;}.sql-map.is-live-map .imap-stage{display:grid;}.sql-map.is-live-map .imap-canvas{display:block;}",
            ".imap-side{display:flex;flex-direction:column;height:460px;background:#FFFFFF;color:#0F172A;border:1px solid #CBD5E1;border-radius:6px;overflow:hidden;}",
            ".imap-side-hdr{padding:10px 12px;font-size:12px;font-weight:700;color:#0F172A;background:#F8FAFC;border-bottom:1px solid #E2E8F0;}",
            ".imap-side-list{list-style:none;margin:0;padding:6px;overflow-y:auto;flex:1 1 auto;display:flex;flex-direction:column;gap:4px;}",
            ".imap-side-item{display:flex;align-items:flex-start;gap:8px;padding:6px 8px;border-radius:6px;border:1px solid transparent;cursor:pointer;font-size:11.5px;line-height:1.35;color:#334155;}",
            ".imap-side-item:hover{background:#F1F5F9;border-color:#CBD5E1;}.imap-side-item.is-active{background:#DBEAFE;border-color:#F59E0B;color:#0F172A;font-weight:600;}",
            ".imap-side-rk{flex:0 0 20px;height:20px;border-radius:999px;background:#1E40AF;color:#FFFFFF;display:inline-flex;align-items:center;justify-content:center;font-size:10px;font-weight:700;margin-top:1px;}",
            ".imap-side-item.is-active .imap-side-rk{background:#F59E0B;color:#0F172A;}.imap-side-lbl{flex:1 1 auto;word-break:break-word;}.imap-side-empty{padding:10px 8px;font-size:11.5px;color:#64748B;}",
            ".imap-marker{width:24px;height:24px;border-radius:999px;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;color:#FFFFFF;border:2px solid #FFFFFF;cursor:pointer;box-shadow:0 1px 4px rgba(15,23,42,.45);}",
            ".imap-marker-direct{background:#1E40AF;}.imap-marker-centroid{background:#0F766E;}.imap-marker.is-active{background:#F59E0B;color:#0F172A;transform:scale(1.18);z-index:5;}",
            ".imap-cmdbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-top:6px;padding:6px 8px;background:var(--panel);border:1px solid var(--border);border-radius:6px;font-size:11px;}",
            ".imap-bbox{color:var(--muted);white-space:nowrap;}.imap-cmd{flex:1 1 320px;color:var(--amber);overflow-x:auto;white-space:nowrap;}",
            "@media (max-width:860px){.sql-map.is-live-map .imap-stage{grid-template-columns:1fr;}.imap-canvas{height:360px;}.imap-side{height:auto;max-height:260px;}}",
            "@media print{.tbl-wrap,.sql-preview-wrap{overflow:visible!important;}.sql-preview-tbl{table-layout:fixed;width:100%;font-size:9px;}.sql-preview-tbl th,.sql-preview-tbl td{padding:3px 4px;white-space:normal;word-break:break-word;overflow-wrap:anywhere;}.imap-shell,.imap-toolbar,.imap-stage,.imap-canvas,.imap-side,.imap-cmdbar,.copy-sql-btn{display:none!important;}.sql-map > img,.sql-map.is-live-map > img{display:block!important;}}",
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
            "function extendGeomBounds(b,geom){if(!geom||!geom.type||!geom.coordinates){return false;}var ok=false,i,j,k,c;if(geom.type==='Polygon'){for(i=0;i<geom.coordinates.length;i++){for(j=0;j<geom.coordinates[i].length;j++){c=geom.coordinates[i][j];if(c&&c.length>=2){b.extend([c[0],c[1]]);ok=true;}}}}else if(geom.type==='MultiPolygon'){for(i=0;i<geom.coordinates.length;i++){for(j=0;j<geom.coordinates[i].length;j++){for(k=0;k<geom.coordinates[i][j].length;k++){c=geom.coordinates[i][j][k];if(c&&c.length>=2){b.extend([c[0],c[1]]);ok=true;}}}}}return ok;}",
            "function wrapCanvasLines(ctx,txt,maxW,maxL){var words=String(txt||'').split(/\\s+/),lines=[],cur='';for(var i=0;i<words.length;i++){var w=words[i];if(!w){continue;}var nxt=cur?(cur+' '+w):w;if(ctx.measureText(nxt).width<=maxW||!cur){cur=nxt;}else if(lines.length+1<maxL){lines.push(cur);cur=w;}else{cur=nxt;}}if(cur){lines.push(cur);}return lines.length?lines:[''];}",
            "function drawLivePng(mapObj,cfg,w,h,fn,imgEl,svgHref){try{var src=mapObj.getCanvas(),c=document.createElement('canvas');c.width=w;c.height=h;var ctx=c.getContext('2d');if(!ctx){drawImgPng(imgEl,w,h,fn,svgHref);return;}var sc=w/1200,pad=Math.round(16*sc),topY=Math.round(82*sc),bodyH=h-topY-pad,mx=pad,mw=Math.round(w*0.65),rx=mx+mw+pad,rw2=w-rx-pad,pts=Array.isArray(cfg.points)?cfg.points:[];ctx.fillStyle='#F8FAFC';ctx.fillRect(0,0,w,h);ctx.fillStyle='#1E40AF';ctx.fillRect(0,0,w,Math.round(8*sc));ctx.fillStyle='#0F172A';ctx.font='700 '+Math.round(14*sc)+'px sans-serif';ctx.textAlign='left';ctx.textBaseline='alphabetic';ctx.fillText(String(cfg.header||cfg.route_id||''),pad,Math.round(28*sc));ctx.fillStyle='#334155';ctx.font=Math.round(13*sc)+'px sans-serif';var qL=wrapCanvasLines(ctx,cfg.label||'',w-pad*2,2);for(var qi=0;qi<qL.length;qi++){ctx.fillText(qL[qi],pad,Math.round((48+qi*17)*sc));}ctx.save();ctx.beginPath();ctx.rect(mx,topY,mw,bodyH);ctx.clip();ctx.fillStyle='#E0F2FE';ctx.fillRect(mx,topY,mw,bodyH);var cw=src.clientWidth||1,ch=src.clientHeight||1,ms=Math.max(mw/cw,bodyH/ch),dx=mx+(mw-cw*ms)*0.5,dy=topY+(bodyH-ch*ms)*0.5;ctx.drawImage(src,dx,dy,cw*ms,ch*ms);for(var i=0;i<pts.length;i++){var p=pts[i],pr=mapObj.project([p.lon,p.lat]),px=dx+pr.x*ms,py=dy+pr.y*ms,rad=Math.max(8,Math.round((13-(i*6/9))*sc));ctx.beginPath();ctx.arc(px,py,rad,0,Math.PI*2);ctx.fillStyle=(p.kind==='centroid')?'#0F766E':'#1E40AF';ctx.fill();ctx.lineWidth=Math.max(1.5,1.8*sc);ctx.strokeStyle='#FFFFFF';ctx.stroke();ctx.fillStyle='#FFFFFF';ctx.font='700 '+Math.round(9.5*sc)+'px sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(String(p.rank),px,py);}ctx.restore();ctx.strokeStyle='#CBD5E1';ctx.lineWidth=1.2;ctx.strokeRect(mx,topY,mw,bodyH);ctx.fillStyle='#FFFFFF';ctx.fillRect(rx,topY,rw2,bodyH);ctx.strokeRect(rx,topY,rw2,bodyH);ctx.fillStyle='#0F172A';ctx.font='700 '+Math.round(12*sc)+'px sans-serif';ctx.textAlign='left';ctx.textBaseline='alphabetic';ctx.fillText('Top Preview Locations',rx+Math.round(14*sc),topY+Math.round(26*sc));ctx.font=Math.round(10*sc)+'px sans-serif';if(!pts.length){ctx.fillStyle='#64748B';ctx.fillText('Footprint-only preview (0 pts)',rx+Math.round(14*sc),topY+Math.round(50*sc));}else{ctx.fillStyle='#334155';var stepY=Math.max(Math.round(24*sc),Math.floor((bodyH-Math.round(44*sc))/10));for(var ti=0;ti<Math.min(10,pts.length);ti++){var ls=wrapCanvasLines(ctx,pts[ti].rank+'. '+(pts[ti].label||''),rw2-Math.round(28*sc),2),by=topY+Math.round(50*sc)+ti*stepY;ctx.fillText(ls[0],rx+Math.round(14*sc),by);if(ls.length>1){ctx.fillText(ls[1],rx+Math.round(24*sc),by+Math.round(13*sc));}}}triggerDl(c.toDataURL('image/png'),fn);}catch(_e){drawImgPng(imgEl,w,h,fn,svgHref);}}",
            "function initShell(shell,hasMl){",
            "  var cfg;try{cfg=JSON.parse(shell.getAttribute('data-imap')||'{}');}catch(_e){return;}",
            "  var fig=shell.closest('figure.sql-map');if(!fig){return;}",
            "  var imgEl=fig.querySelector('img'),card=fig.closest('.sql-alt,.sql-card');",
            "  var tbl=card?card.querySelector('table.sql-preview-tbl'):null,tbody=tbl?tbl.querySelector('tbody'):null;",
            "  var statusEl=shell.querySelector('.imap-status'),toggleBtn=shell.querySelector('[data-imap-act=\"toggle\"]');",
            "  var p12=shell.querySelector('[data-imap-act=\"png1200\"]'),p16=shell.querySelector('[data-imap-act=\"png1600\"]');",
            "  var copyBtn=shell.querySelector('[data-imap-act=\"copycmd\"]'),bboxEl=shell.querySelector('.imap-bbox'),cmdEl=shell.querySelector('.imap-cmd'),canvasEl=shell.querySelector('.imap-canvas');",
            "  var sideItems=shell.querySelectorAll('.imap-side-item'),pts=Array.isArray(cfg.points)?cfg.points:[],markers=[],mapObj=null;",
            "  function selectIdx(idx){if(tbody){for(var r=0;r<tbody.rows.length;r++){tbody.rows[r].classList.toggle('imap-row-active',r===idx);}}for(var m=0;m<markers.length;m++){markers[m].classList.toggle('is-active',m===idx);}for(var s=0;s<sideItems.length;s++){sideItems[s].classList.toggle('is-active',s===idx);}}",
            "  function focusIdx(idx){selectIdx(idx);if(mapObj&&pts[idx]&&fig.classList.contains('is-live-map')){mapObj.easeTo({center:[pts[idx].lon,pts[idx].lat],zoom:Math.max(mapObj.getZoom(),14)});}}",
            "  if(tbody){for(var ri=0;ri<tbody.rows.length;ri++){(function(rowIdx){tbody.rows[rowIdx].addEventListener('click',function(){focusIdx(rowIdx);if(sideItems[rowIdx]){sideItems[rowIdx].scrollIntoView({block:'nearest'});}});})(ri);}}",
            "  for(var si=0;si<sideItems.length;si++){(function(itemIdx){sideItems[itemIdx].addEventListener('click',function(){focusIdx(itemIdx);if(tbody&&tbody.rows[itemIdx]){tbody.rows[itemIdx].scrollIntoView({block:'nearest'});}});})(si);}",
            "  if(copyBtn&&cmdEl){copyBtn.addEventListener('click',function(){copyText(cmdEl.textContent||'',copyBtn);});}",
            "  function bindPng(btn,w,h){if(!btn){return;}btn.addEventListener('click',function(){var fn=cfg.route_id+'_'+cfg.query_key+'_'+w+'x'+h+'.png';if(mapObj&&fig.classList.contains('is-live-map')){drawLivePng(mapObj,cfg,w,h,fn,imgEl,cfg.svg);}else if(imgEl){drawImgPng(imgEl,w,h,fn,cfg.svg);}});}",
            "  bindPng(p12,1200,560);bindPng(p16,1600,900);",
            "  if(!hasMl||!canvasEl||(!pts.length&&!(cfg.perimeter&&cfg.perimeter.coordinates))){if(statusEl){statusEl.textContent='Static SVG fallback (offline)';}return;}",
            "  try{",
            "    var loaded=false,b=new window.maplibregl.LngLatBounds(),hasPerim=extendGeomBounds(b,cfg.perimeter);",
            "    for(var pi=0;pi<pts.length;pi++){b.extend([pts[pi].lon,pts[pi].lat]);}",
            "    var ctr=pts.length?[pts[0].lon,pts[0].lat]:(b.isEmpty()?[4.355,50.815]:[b.getCenter().lng,b.getCenter().lat]);",
            "    fig.classList.add('is-live-map');",
            "    mapObj=new window.maplibregl.Map({container:canvasEl,style:STYLE_URL,center:ctr,zoom:12,preserveDrawingBuffer:true});",
            "    mapObj.addControl(new window.maplibregl.NavigationControl({showCompass:false}),'top-right');",
            "    for(var i=0;i<pts.length;i++){(function(idx){var p=pts[idx],el=document.createElement('div');el.className='imap-marker '+(p.kind==='centroid'?'imap-marker-centroid':'imap-marker-direct');el.textContent=String(p.rank);el.title=p.label||('Location #'+p.rank);el.addEventListener('click',function(ev){ev.stopPropagation();selectIdx(idx);if(tbody&&tbody.rows[idx]){tbody.rows[idx].scrollIntoView({block:'nearest'});}if(sideItems[idx]){sideItems[idx].scrollIntoView({block:'nearest'});}});new window.maplibregl.Marker({element:el}).setLngLat([p.lon,p.lat]).setPopup(new window.maplibregl.Popup({offset:14}).setText(p.rank+'. '+(p.label||''))).addTo(mapObj);markers.push(el);})(i);}",
            "    var syncView=function(){if(!mapObj){return;}var mb=mapObj.getBounds(),bs=mb.getWest().toFixed(5)+','+mb.getSouth().toFixed(5)+','+mb.getEast().toFixed(5)+','+mb.getNorth().toFixed(5);if(bboxEl){bboxEl.textContent='BBOX: '+bs+' | z='+mapObj.getZoom().toFixed(2);}if(cmdEl){cmdEl.textContent='make exp-docs map_view=\"'+cfg.route_id+':'+cfg.query_key+':'+bs+'\"';}};",
            "    mapObj.on('load',function(){loaded=true;if(cfg.perimeter&&cfg.perimeter.type&&cfg.perimeter.coordinates){mapObj.addSource('territory-perimeter',{type:'geojson',data:{type:'Feature',properties:{},geometry:cfg.perimeter}});mapObj.addLayer({id:'territory-perimeter-fill',type:'fill',source:'territory-perimeter',paint:{'fill-color':'#93C5FD','fill-opacity':0.18}});mapObj.addLayer({id:'territory-perimeter-line',type:'line',source:'territory-perimeter',paint:{'line-color':'#2563EB','line-width':1.5,'line-opacity':0.55}});}if(!b.isEmpty()&&(hasPerim||pts.length>1)){mapObj.fitBounds(b,{padding:36,maxZoom:15.5,duration:0});}else if(pts.length===1){mapObj.jumpTo({center:[pts[0].lon,pts[0].lat],zoom:14.5});}syncView();});",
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
        perim_out: Optional[Dict[str, Any]] = None
        if isinstance(perimeter_geom, Mapping) and "type" in perimeter_geom and "coordinates" in perimeter_geom:
            perim_cache: Dict[Any, Optional[Dict[str, Any]]] = self.__dict__.setdefault("_imap_perimeter_cache", {})
            c_key = ("geom", str(territory_slug).strip(), id(perimeter_geom))
            if c_key in perim_cache:
                perim_out = perim_cache[c_key]
            else:
                g_type, g_coords = str(perimeter_geom["type"]), perimeter_geom["coordinates"]
                raw_polys = [g_coords] if g_type == "Polygon" else (list(g_coords) if g_type == "MultiPolygon" else [])
                ext_rings: List[List[List[float]]] = []
                for poly_c in raw_polys:
                    if not poly_c or not isinstance(poly_c[0], Sequence):
                        continue
                    ext_r = [[round(float(pt[0]), 5), round(float(pt[1]), 5)] for pt in poly_c[0] if isinstance(pt, Sequence) and len(pt) >= 2 and math.isfinite(float(pt[0])) and math.isfinite(float(pt[1]))]
                    if ext_r and ext_r[0] != ext_r[-1]:
                        ext_r.append(ext_r[0])
                    if len(ext_r) >= 4:
                        ext_rings.append(ext_r)
                if len(ext_rings) == 1:
                    perim_out = {"type": "Polygon", "coordinates": [ext_rings[0]]}
                elif len(ext_rings) > 1:
                    perim_out = {"type": "MultiPolygon", "coordinates": [[r] for r in ext_rings]}
                perim_cache[c_key] = perim_out
        u_lons: List[float] = [p["lon"] for p in pts_clean]
        u_lats: List[float] = [p["lat"] for p in pts_clean]
        if perim_out is not None:
            p_rgs = perim_out["coordinates"] if perim_out["type"] == "Polygon" else [rg for pl in perim_out["coordinates"] for rg in pl]
            u_lons.extend(float(c[0]) for rg in p_rgs for c in rg)
            u_lats.extend(float(c[1]) for rg in p_rgs for c in rg)
        if u_lons and u_lats:
            lo0, lo1, la0, la1 = min(u_lons), max(u_lons), min(u_lats), max(u_lats)
            dlon, dlat = max((lo1 - lo0) * 0.12, 0.008), max((la1 - la0) * 0.12, 0.005)
            bbox_s = f"{max(-180.0, lo0 - dlon):.5f},{max(-90.0, la0 - dlat):.5f},{min(180.0, lo1 + dlon):.5f},{min(90.0, la1 + dlat):.5f}"
        else:
            bbox_s = "4.33000,50.80000,4.39000,50.83000"
        cmd_s = f'make exp-docs map_view="{r_id}:{q_k}:{bbox_s}"'
        hdr_lbl = f"{r_id} - Quick Alternative" if q_k.endswith("_alt") else r_id
        payload_obj: Dict[str, Any] = {"route_id": r_id, "query_key": q_k, "header": hdr_lbl, "label": q_lbl.replace("`", ""), "svg": r_svg, "points": pts_clean}
        if perim_out is not None:
            payload_obj["perimeter"] = perim_out
        payload_json = json.dumps(payload_obj, ensure_ascii=True, separators=(",", ":"))
        esc_svg, esc_qk, esc_json = html.escape(r_svg, quote=True), html.escape(q_k, quote=True), html.escape(payload_json, quote=True)
        esc_dl, esc_bbox, esc_cmd = html.escape(f"{r_id}_{q_k}.svg", quote=True), html.escape(bbox_s), html.escape(cmd_s)
        side_items = "".join(f'<li class="imap-side-item" data-idx="{si}"><span class="imap-side-rk">{int(p["rank"])}</span><span class="imap-side-lbl">{html.escape(str(p["label"]))}</span></li>' for si, p in enumerate(pts_clean)) or '<li class="imap-side-empty">Footprint-only preview (0 pts)</li>'
        out_html = (
            f'<figure class="sql-map"><img src="{esc_svg}" alt="Spatial preview - {esc_qk}" loading="lazy">'
            f'<div class="imap-shell" data-imap="{esc_json}">'
            f'<div class="imap-toolbar"><span class="imap-status">Static SVG (1200x560)</span>'
            f'<div class="imap-actions"><button type="button" class="imap-btn" data-imap-act="toggle" hidden>Static SVG</button>'
            f'<button type="button" class="imap-btn" data-imap-act="png1200">PNG 1200x560</button>'
            f'<button type="button" class="imap-btn" data-imap-act="png1600">PNG 1600x900</button>'
            f'<a class="imap-btn" href="{esc_svg}" download="{esc_dl}">SVG</a></div></div>'
            f'<div class="imap-stage"><div class="imap-canvas" aria-label="Interactive map - {esc_qk}"></div>'
            f'<aside class="imap-side" aria-label="Top Preview Locations"><div class="imap-side-hdr">Top Preview Locations</div><ol class="imap-side-list">{side_items}</ol></aside></div>'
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
