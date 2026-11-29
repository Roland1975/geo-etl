# tools/mixins/capsule_widget/mixin_widget_html.py

import json
import os
from pathlib import Path
import re
from typing import Any, List, Mapping

_URL_SCHEME_RE = re.compile(r"https?://", re.IGNORECASE)


class WidgetHtmlRendererMixin:
    """
    [TOOL-DEVEX-06] & [GLOBAL-ARC-27] Renders the standalone offline dark-mode HTML5/SVG/JS explorer
    (zero external URLs via svg.namespaceURI + JSON sanitization, atomic os.replace write).
    """

    def _build_widget_css(self: Any) -> str:
        """1. Returns dark-mode CSS styling for split SVG map + right inspector panel."""
        parts: List[str] = [
            "*{box-sizing:border-box;margin:0;padding:0}",
            "body{font-family:system-ui,-apple-system,sans-serif;background:#0d1117;color:#c9d1d9;height:100vh;display:flex;flex-direction:column;overflow:hidden}",
            "header{background:#161b22;border-bottom:1px solid #30363d;padding:8px 14px;display:flex;align-items:center;gap:12px;flex-wrap:wrap;font-size:13px}",
            "header h1{font-size:15px;color:#58a6ff;font-weight:600}",
            ".badge{background:#21262d;border:1px solid #30363d;border-radius:4px;padding:2px 7px;font-size:11px;color:#8b949e}",
            ".toolbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-left:auto}",
            ".toolbar label{font-size:12px;display:inline-flex;align-items:center;gap:4px;cursor:pointer}",
            "select,input,button{background:#0d1117;color:#c9d1d9;border:1px solid #30363d;border-radius:4px;padding:3px 7px;font-size:12px}",
            "button{cursor:pointer;background:#21262d}button:hover{border-color:#58a6ff}",
            ".main{flex:1;display:flex;min-height:0}",
            ".map-pane{flex:1;position:relative;background:#090d13;overflow:hidden}",
            "#map-svg{width:100%;height:100%;cursor:grab;display:block}#map-svg:active{cursor:grabbing}",
            ".legend{position:absolute;bottom:10px;left:10px;background:#161b22e6;border:1px solid #30363d;padding:6px 10px;border-radius:6px;font-size:11px}",
            ".side{width:460px;max-width:48vw;background:#161b22;border-left:1px solid #30363d;display:flex;flex-direction:column;min-height:0}",
            ".tabs{display:flex;border-bottom:1px solid #30363d}",
            ".tab-btn{flex:1;border:none;border-radius:0;padding:8px;background:#161b22;color:#8b949e;font-weight:600}",
            ".tab-btn.active{color:#58a6ff;border-bottom:2px solid #58a6ff;background:#0d1117}",
            ".tab-body{flex:1;overflow:auto;padding:10px;font-size:12px;display:none}.tab-body.active{display:block}",
            ".card{background:#0d1117;border:1px solid #30363d;border-radius:6px;padding:8px;margin-bottom:8px}",
            ".card h3{font-size:12px;color:#58a6ff;margin-bottom:6px}",
            "table{width:100%;border-collapse:collapse;font-size:11px}th,td{border-bottom:1px solid #21262d;padding:3px 5px;text-align:left}",
            "th{color:#8b949e;position:sticky;top:0;background:#161b22}.ok{color:#3fb950}.warn{color:#d29922}.err{color:#f85149}",
            ".facets{display:grid;grid-template-columns:1fr 1fr;gap:5px;margin-bottom:8px}",
        ]
        return "\n".join(parts)

    def _build_initial_svg_markup(self: Any, payload: Mapping[str, Any]) -> str:
        """2. Builds HTML5 layout with map SVG layer groups and onion-peel SVG (zero xmlns URLs)."""
        meta = payload["meta"]
        vb = payload["viewbox"]
        vb_str = f"{vb[0]} {vb[1]} {vb[2]} {vb[3]}"
        parts: List[str] = [
            "<header>",
            f"<h1>Capsule Widget — {meta['run_id']}</h1>",
            f"<span class='badge'>{meta['metric_crs']}</span>",
            f"<span class='badge'>Focus: {meta['focus_r12_hex']}</span>",
            "<div class='toolbar'>",
            "<label><input type='checkbox' data-layer='layer-admin-l4' checked>L4</label>",
            "<label><input type='checkbox' data-layer='layer-admin-l5' checked>L5</label>",
            "<label><input type='checkbox' data-layer='layer-roads' checked>Roads</label>",
            "<label><input type='checkbox' data-layer='layer-h3-res9' checked>H3 R9</label>",
            "<label><input type='checkbox' data-layer='layer-h3-res12' checked>H3 R12</label>",
            "<label><input type='checkbox' data-layer='layer-poles' checked>Poles</label>",
            "<label><input type='checkbox' data-layer='layer-targets'>Targets</label>",
            "<select id='var-picker'></select>",
            "<button id='btn-reset' type='button'>Reset View</button>",
            "</div></header>",
            "<div class='main'><div class='map-pane'>",
            f"<svg id='map-svg' viewBox='{vb_str}' preserveAspectRatio='xMidYMid meet'>",
            "<g id='layer-admin-l4'></g><g id='layer-admin-l5'></g><g id='layer-roads'></g>",
            "<g id='layer-h3-res9'></g><g id='layer-h3-res12'></g><g id='layer-poles'></g><g id='layer-targets'></g>",
            "</svg><div class='legend' id='map-legend'>Choropleth: loading...</div></div>",
            "<aside class='side'><div class='tabs'>",
            "<button class='tab-btn active' data-tab='tab-xray'>X-Ray Inter-Strates</button>",
            "<button class='tab-btn' data-tab='tab-rules'>Rules *_cfg.csv</button>",
            "<button class='tab-btn' data-tab='tab-vars'>Variables</button></div>",
            "<div id='tab-xray' class='tab-body active'>",
            "<div class='card'><h3>Hexagon Inspector (Stages 10..52)</h3><div id='xray-meta'>Click any H3 cell.</div></div>",
            "<div class='card'><h3>Stage 37 Onion-Peel Reachability (5m..60m)</h3>",
            "<svg id='onion-svg' viewBox='0 0 380 155' style='width:100%;height:155px;background:#090d13;border-radius:4px'></svg></div>",
            "<div class='card'><h3>Stage 10 -> 12 Filter Trace</h3><div id='xray-s1012'></div></div>",
            "<div class='card'><h3>Stage 19 -> 21 Buildings 3D & Roles</h3><div id='xray-s1921'></div></div></div>",
            "<div id='tab-rules' class='tab-body'><div class='facets'>",
            "<input id='r-search' placeholder='Search rule/detail...'><select id='f-csv'></select>",
            "<select id='f-iso2'></select><select id='f-lang'></select><select id='f-tier'></select>",
            "<span id='r-count' class='badge'>0 rules</span></div><div id='rules-table'></div></div>",
            "<div id='tab-vars' class='tab-body'><div id='vars-summary'></div></div></aside></div>",
        ]
        return "\n".join(parts)

    def _build_widget_js(self: Any) -> str:
        """3. Returns pure offline ES6 JS using mapSvg.namespaceURI for SVG pan/zoom, choropleth, X-Ray & rules."""
        chunks: List[str] = [
            "const D = JSON.parse(document.getElementById('widget-data').textContent);",
            "const svg = document.getElementById('map-svg'); const NS = svg.namespaceURI;",
            "const el = (tag, attrs) => { const n = document.createElementNS(NS, tag); Object.entries(attrs||{}).forEach(([k,v])=>n.setAttribute(k,String(v))); return n; };",
            "const vb0 = D.viewbox.slice(); let vb = vb0.slice(); const applyVB = () => svg.setAttribute('viewBox', vb.join(' '));",
            "const ptStr = (pts) => pts.map(p => p[0] + ',' + (-p[1])).join(' ');",
            "let drag = null; svg.addEventListener('mousedown', e => { drag = {x:e.clientX, y:e.clientY, vb:vb.slice()}; });",
            "window.addEventListener('mouseup', () => { drag = null; });",
            "window.addEventListener('mousemove', e => { if(!drag) return; const r = svg.getBoundingClientRect();",
            "  vb[0] = drag.vb[0] - (e.clientX - drag.x) * (drag.vb[2] / r.width);",
            "  vb[1] = drag.vb[1] - (e.clientY - drag.y) * (drag.vb[3] / r.height); applyVB(); });",
            "svg.addEventListener('wheel', e => { e.preventDefault(); const f = e.deltaY > 0 ? 1.18 : 0.85; const r = svg.getBoundingClientRect();",
            "  const mx = vb[0] + ((e.clientX - r.left)/r.width)*vb[2], my = vb[1] + ((e.clientY - r.top)/r.height)*vb[3];",
            "  vb[2]*=f; vb[3]*=f; vb[0]=mx-((e.clientX-r.left)/r.width)*vb[2]; vb[1]=my-((e.clientY-r.top)/r.height)*vb[3]; applyVB(); }, {passive:false});",
            "document.getElementById('btn-reset').onclick = () => { vb = vb0.slice(); applyVB(); };",
            "document.querySelectorAll('[data-layer]').forEach(cb => cb.onchange = () => { document.getElementById(cb.dataset.layer).style.display = cb.checked ? '' : 'none'; });",
            "document.getElementById('layer-targets').style.display = 'none';",
            "document.querySelectorAll('.tab-btn').forEach(b => b.onclick = () => {",
            "  document.querySelectorAll('.tab-btn,.tab-body').forEach(x => x.classList.remove('active'));",
            "  b.classList.add('active'); document.getElementById(b.dataset.tab).classList.add('active'); });",
            "const gL4 = document.getElementById('layer-admin-l4'), gL5 = document.getElementById('layer-admin-l5'), gRd = document.getElementById('layer-roads');",
            "const gR9 = document.getElementById('layer-h3-res9'), gR12 = document.getElementById('layer-h3-res12'), gPl = document.getElementById('layer-poles'), gTg = document.getElementById('layer-targets');",
            "const sw = Math.max(8, vb0[2] * 0.0012);",
            "(D.layers.admin_l4||[]).forEach(a => a.rings.forEach(r => gL4.appendChild(el('polygon',{points:ptStr(r),fill:'#161b2255',stroke:'#58a6ff88','stroke-width':sw*1.4}))));",
            "(D.layers.admin_l5||[]).forEach(a => a.rings.forEach(r => gL5.appendChild(el('polygon',{points:ptStr(r),fill:'none',stroke:'#30363d','stroke-width':sw*0.7}))));",
            "(D.layers.roads_major||[]).forEach(rd => gRd.appendChild(el('polyline',{points:ptStr(rd.p),fill:'none',stroke:'#d2992288','stroke-width':sw*0.9})));",
            "(D.layers.roads_focus||[]).forEach(rd => gRd.appendChild(el('polyline',{points:ptStr(rd.p),fill:'none',stroke:'#8b949e66','stroke-width':sw*0.4})));",
            "(D.poles_targets.poles||[]).forEach(p => { const c = el('circle',{cx:p.x,cy:-p.y,r:sw*2.2,fill:'#f85149cc',stroke:'#fff','stroke-width':sw*0.4}); c.appendChild(el('title')).textContent=p.s+' L'+p.l; gPl.appendChild(c); });",
            "(D.poles_targets.targets||[]).forEach(t => { const c = el('circle',{cx:t.x,cy:-t.y,r:sw*1.1,fill:'#3fb95099'}); gTg.appendChild(c); });",
            "const ramp = (t) => { const v = Math.max(0, Math.min(1, t)); return `rgb(${Math.round(25+210*v)},${Math.round(55+135*(1-Math.abs(v-0.5)*2))},${Math.round(140*(1-v)+40)})`; };",
            "const vPick = document.getElementById('var-picker'); (D.h3_res9.variables||[]).forEach(v => { const o = document.createElement('option'); o.value=v; o.textContent=v; vPick.appendChild(o); });",
            "const r9Polys = (D.h3_res9.cells||[]).map(c => { const p = el('polygon',{points:ptStr(c.ring),stroke:'#30363d','stroke-width':sw*0.5,'fill-opacity':'0.58'}); p.onclick=()=>inspectR9(c); gR9.appendChild(p); return {c,p}; });",
            "const r12Polys = (D.h3_res12.cells||[]).map(c => { const p = el('polygon',{points:ptStr(c.ring),fill:'#58a6ff44',stroke:'#58a6ffaa','stroke-width':sw*0.25}); p.onclick=()=>inspectR12(c.h); gR12.appendChild(p); return {c,p}; });",
            "function updateChoro(){ const k = vPick.value; const vals = r9Polys.map(x=>Number(x.c.m[k])).filter(v=>Number.isFinite(v));",
            "  const mn = vals.length?Math.min(...vals):0, mx = vals.length?Math.max(...vals):1, span = (mx-mn)||1;",
            "  r9Polys.forEach(({c,p})=>{ const v = Number(c.m[k]); p.setAttribute('fill', Number.isFinite(v)?ramp((v-mn)/span):'#21262d'); });",
            "  document.getElementById('map-legend').textContent = `Choropleth [${k}]: min=${mn.toFixed(2)} | max=${mx.toFixed(2)}`; }",
            "vPick.onchange = updateChoro; updateChoro();",
            "function renderOnion(onion){ const os = document.getElementById('onion-svg'); os.innerHTML=''; const H = D.xray.horizons||[];",
            "  const modes = [['pedestrian','#3fb950'],['transit','#58a6ff'],['bicycle','#d29922'],['auto','#f85149']];",
            "  let mx = 1; modes.forEach(([m])=>(onion[m]||[]).forEach(v=>{ if(v>mx) mx=v; }));",
            "  H.forEach((h,i)=>{ const x = 36+i*58; os.appendChild(el('text',{x,y:146,fill:'#8b949e','font-size':10,'text-anchor':'middle'})).textContent=h; });",
            "  modes.forEach(([m,col],mi)=>{ const arr = onion[m]||[]; if(!arr.length) return;",
            "    const pts = arr.map((v,i)=>`${36+i*58},${128-(v/mx)*105}`).join(' ');",
            "    os.appendChild(el('polyline',{points:pts,fill:'none',stroke:col,'stroke-width':2}));",
            "    os.appendChild(el('text',{x:10+mi*90,y:14,fill:col,'font-size':10})).textContent=m+':'+(arr[arr.length-1]||0); }); }",
            "function inspectR9(c){ document.getElementById('xray-meta').innerHTML = `<b>H3 Res 9:</b> ${c.h} (${c.iso2}/${c.lang})<br>` + Object.entries(c.m).map(([k,v])=>`${k}: <b>${v}</b>`).join(' | '); }",
            "function inspectR12(h12){ const x = (D.xray.by_r12||{})[h12]; if(!x) return;",
            "  document.getElementById('xray-meta').innerHTML = `<b>H3 Res 12:</b> ${h12} (R9 ${x.r9})<br>Street: <b>${x.street||'-'}</b> (${x.road_class})<br>` + Object.entries(x.metrics||{}).map(([k,v])=>`${k}: <b>${v}</b>`).join(' | ');",
            "  renderOnion(x.onion||{});",
            "  const bRows = (x.buildings_3d||[]).map(b=>`<tr><td>${b.cat}</td><td>${b.units}</td><td>${b.est_fl}</td><td>${b.area}</td><td>${b.conf}</td></tr>`).join('');",
            "  const rTxt = Object.entries(x.roles||{}).map(([k,v])=>`${k}=${v}`).join(' | ');",
            "  document.getElementById('xray-s1921').innerHTML = `<div>Roles: ${rTxt||'none'}</div><table><tr><th>Cat</th><th>Units</th><th>Floors</th><th>Area</th><th>Conf</th></tr>${bRows}</table>`; }",
            "document.getElementById('xray-s1012').innerHTML = '<table><tr><th>Theme</th><th>S10</th><th>S12</th><th>Drop</th></tr>' + (D.xray.stage10_to_12.themes||[]).map(t=>`<tr><td>${t.theme}</td><td>${t.stage10}</td><td>${t.stage12}</td><td class='warn'>${t.filtered}</td></tr>`).join('') + '</table>';",
            "inspectR12(D.xray.focus_r12_hex);",
            "const initF = (id, vals) => { const s = document.getElementById(id); s.innerHTML='<option value=\"\">ALL</option>' + vals.map(v=>`<option value=\"${v}\">${v}</option>`).join(''); s.onchange=renderRules; };",
            "initF('f-csv', D.rules.facets.csv_file||[]); initF('f-iso2', D.rules.facets.country_iso2||[]); initF('f-lang', D.rules.facets.language_zone||[]); initF('f-tier', D.rules.facets.tier||[]);",
            "document.getElementById('r-search').oninput = renderRules;",
            "function renderRules(){ const q=document.getElementById('r-search').value.toLowerCase(), fc=document.getElementById('f-csv').value, fi=document.getElementById('f-iso2').value, fl=document.getElementById('f-lang').value, ft=document.getElementById('f-tier').value;",
            "  const rows = (D.rules.rows||[]).filter(r=>(!fc||r.csv_file===fc)&&(!fi||r.country_iso2===fi)&&(!fl||r.language_zone===fl)&&(!ft||r.tier===ft)&&(!q||(r.rule_id+' '+r.detail).toLowerCase().includes(q)));",
            "  document.getElementById('r-count').textContent = rows.length + ' / ' + D.rules.total_rules;",
            "  document.getElementById('rules-table').innerHTML = '<table><tr><th>CSV</th><th>Rule</th><th>ISO/Lang</th><th>Audit</th><th>Detail</th></tr>' + rows.slice(0,250).map(r=>`<tr><td>${r.csv_file.replace('_cfg.csv','')}</td><td>${r.rule_id}</td><td>${r.country_iso2}/${r.language_zone}</td><td class='ok'>${r.audit_matches}</td><td>${r.detail}</td></tr>`).join('') + '</table>'; }",
            "renderRules();",
            "document.getElementById('vars-summary').innerHTML = '<table><tr><th>Choropleth Variable</th><th>Source</th></tr>' + (D.h3_res9.variables||[]).map(v=>`<tr><td>${v}</td><td>${v.startsWith('tt1_')?'Stage 38':(v.startsWith('total_')||v.startsWith('cnt_')?'Stage 52':'Stage 21')}</td></tr>`).join('') + '</table>';",
        ]
        return "\n".join(chunks)

    def render_widget_html(self: Any, out_html: Path, payload: Mapping[str, Any]) -> Path:
        """4. Serializes sanitized zero-URL JSON payload into standalone HTML5 and writes atomically."""
        try:
            raw_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str)
            safe_json = _URL_SCHEME_RE.sub("", raw_json).replace("</", "<\\/")
            css = _URL_SCHEME_RE.sub("", self._build_widget_css())
            body = _URL_SCHEME_RE.sub("", self._build_initial_svg_markup(payload))
            js = _URL_SCHEME_RE.sub("", self._build_widget_js())
            doc_parts: List[str] = [
                "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
                f"<title>Capsule Widget — {payload['meta']['run_id']}</title>",
                f"<style>\n{css}\n</style></head><body>",
                body,
                f"<script id='widget-data' type='application/json'>{safe_json}</script>",
                f"<script>\n{js}\n</script></body></html>",
            ]
            html_text = "\n".join(doc_parts)
            out_html.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = out_html.with_name(f"{out_html.name}.tmp.{os.getpid()}")
            tmp_path.write_text(html_text, encoding="utf-8")
            os.replace(tmp_path, out_html)
            return out_html
        except Exception as e:
            raise RuntimeError(
                f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Failed atomic HTML widget render to '{out_html.as_posix()}': {e}"
            ) from e
