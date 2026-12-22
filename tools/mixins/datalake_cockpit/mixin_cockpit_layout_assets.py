# tools/mixins/datalake_cockpit/mixin_cockpit_layout_assets.py

import html
from pathlib import Path
import re
from typing import Any, Dict, Mapping, Optional, Tuple

from tools.base_tool import BaseCLITool

_URL_SCHEME_RE = re.compile(r"(?:https?|file)://", re.IGNORECASE)
_SLUG_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_DETAIL_PREFIXES: Dict[str, str] = {"ov_ds": "ov_ds_", "ov_run": "ov_run_", "infra_rev": "infra_rev_", "infra_run": "infra_run_", "iso": "iso_", "exp_run": "exp_run_"}
_NAV_ITEMS: Tuple[Tuple[str, str, str], ...] = (("index", "index.html", "Overview"), ("overture", "overture.html", "OVERTURE v3"), ("infra", "infra.html", "INFRA v3"), ("iso", "iso.html", "ISO Runs"), ("e2e", "e2e.html", "E2E Timeline"))


class CockpitLayoutAssetsMixin:
    """[TOOL-DEVEX-12] & [GLOBAL-ARC-27] Atomic offline HTML/CSS/JS writer, detail path builder, assets & page shell."""

    @staticmethod
    def write_text_atomic(path: Path, content: str) -> Path:
        BaseCLITool.atomic_write_text(path, _URL_SCHEME_RE.sub("", content), rule_tag="[TOOL-DEVEX-12]")
        return path

    @staticmethod
    def detail_page_relpath(kind: str, item_id: str) -> str:
        if kind not in _DETAIL_PREFIXES:
            raise ValueError(f"[TOOL-DEVEX-12] Unknown detail page kind '{kind}'.")
        slug = _SLUG_SAFE_RE.sub("_", str(item_id).strip()).strip("_") or "unknown"
        return f"details/{_DETAIL_PREFIXES[kind]}{slug}.html"

    @classmethod
    def write_cockpit_assets(cls: Any, out_dir: Path) -> Dict[str, Path]:
        css = "\n".join([
            ":root{--bg:#0d1117;--surface:#161b22;--border:#30363d;--text:#c9d1d9;--muted:#8b949e;--accent:#58a6ff;--ok:#3fb950;--warn:#d29922;--err:#f85149;--iso:#a371f7;--chip:#21262d;}",
            ':root[data-theme="light"]{--bg:#f6f8fa;--surface:#ffffff;--border:#d0d7de;--text:#1f2328;--muted:#57606a;--accent:#0969da;--ok:#1a7f37;--warn:#9a6700;--err:#cf222e;--iso:#8250df;--chip:#eaeef2;}',
            "*{box-sizing:border-box;}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--text);line-height:1.45;font-size:14px;}",
            "a{color:var(--accent);text-decoration:none;}a:hover{text-decoration:underline;}",
            ".topbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;padding:12px 20px;background:var(--surface);border-bottom:1px solid var(--border);position:sticky;top:0;z-index:10;}",
            ".brand{font-weight:700;font-size:16px;display:flex;align-items:center;gap:10px;}.nav{display:flex;flex-wrap:wrap;gap:6px;align-items:center;}",
            ".nav a{padding:6px 12px;border-radius:6px;color:var(--text);font-weight:500;}.nav a.active{background:var(--accent);color:#fff;}.nav .nav-muted{color:var(--muted);font-size:12px;padding:4px 8px;}",
            ".controls{display:flex;align-items:center;gap:10px;}.btn{background:var(--chip);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:6px 12px;cursor:pointer;font-size:12px;font-weight:600;}.btn:hover{border-color:var(--accent);}",
            ".container{max-width:1440px;margin:0 auto;padding:20px;}.banner,.e2e-scope-banner{padding:12px 16px;border-radius:8px;border:1px solid var(--border);background:var(--surface);margin-bottom:16px;display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 14px;}",
            ".banner>div,.e2e-scope-banner>div{min-width:0;max-width:100%;overflow-wrap:anywhere;}.banner-ok{border-left:4px solid var(--ok);}.banner-err{border-left:4px solid var(--err);}",
            ".kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));gap:14px;margin-bottom:20px;}",
            ".card{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:14px 16px;margin-bottom:16px;min-width:0;}.card h2,.card h3{margin:0 0 10px 0;font-size:15px;}",
            ".kpi-val{font-size:22px;font-weight:700;margin:4px 0;overflow-wrap:anywhere;}.kpi-sub{color:var(--muted);font-size:12px;overflow-wrap:anywhere;}",
            ".meta-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px 16px;font-size:13px;}.meta-item strong{color:var(--muted);font-weight:600;display:block;font-size:11px;text-transform:uppercase;}",
            ".badge{display:inline-block;padding:2px 8px;border-radius:12px;font-size:11px;font-weight:700;border:1px solid transparent;white-space:nowrap;}",
            ".badge-aligned,.badge-ok{background:rgba(63,185,80,.15);color:var(--ok);border-color:var(--ok);}.badge-drifted,.badge-warn,.badge-legacy{background:rgba(210,153,34,.15);color:var(--warn);border-color:var(--warn);}",
            ".badge-triangle,.badge-missing{background:rgba(248,81,73,.15);color:var(--err);border-color:var(--err);}.badge-arch{background:var(--chip);color:var(--muted);border-color:var(--border);}",
            ".chip,code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;background:var(--chip);padding:2px 6px;border-radius:4px;word-break:break-all;}",
            ".filter-bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:12px;}.filter-bar input[type=search],.filter-bar select{background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:6px 10px;font-size:13px;}",
            ".filter-bar label.chk{display:inline-flex;align-items:center;gap:6px;font-size:13px;cursor:pointer;}.filter-count{margin-left:auto;color:var(--muted);font-size:12px;font-weight:600;}",
            ".table-wrap{overflow-x:auto;}table{width:100%;border-collapse:collapse;font-size:13px;}th,td{padding:8px 10px;border-bottom:1px solid var(--border);text-align:left;vertical-align:top;}",
            "th{color:var(--muted);font-size:12px;text-transform:uppercase;background:var(--bg);position:sticky;top:0;}th[data-sort]{cursor:pointer;user-select:none;}th[data-sort]:hover{color:var(--accent);}",
            "tr:hover td{background:rgba(88,166,255,.06);}.link-list{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0;}.link-pill{display:inline-block;padding:3px 8px;border:1px solid var(--border);border-radius:6px;background:var(--bg);font-size:12px;font-family:ui-monospace,monospace;}",
            ".footer{padding:16px 20px;color:var(--muted);font-size:12px;border-top:1px solid var(--border);text-align:center;margin-top:24px;}details summary{cursor:pointer;font-weight:600;color:var(--accent);margin-bottom:8px;}",
            ".svg-wrap{overflow-x:auto;margin:10px 0;}.e2e-svg{width:100%;max-width:960px;height:auto;display:block;}.e2e-svg a:hover circle,.e2e-svg a:hover polygon{stroke-width:3.5;filter:brightness(1.2);cursor:pointer;}",
            ".e2e-ingestion-block{margin-top:14px;padding-top:12px;border-top:1px solid var(--border);}.e2e-dag-strip{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;padding:8px 12px;border-radius:6px;background:var(--bg);border:1px solid var(--border);font-size:12px;margin-bottom:10px;}",
            ".vsvg-wrap{overflow-x:auto;margin:8px 0 12px 0;}.e2e-vsvg{width:100%;max-width:960px;height:auto;display:block;}.e2e-vsvg a:hover text,.e2e-vsvg a:hover rect{filter:brightness(1.2);cursor:pointer;text-decoration:underline;}",
            ".badge-metrics{background:var(--surface);color:var(--muted);border-color:var(--muted);border-style:dashed;}.badge-warm{background:rgba(210,153,34,.18);color:var(--warn);border-color:var(--warn);}",
            ".badge-baseline{background:rgba(88,166,255,.18);color:var(--accent);border-color:var(--accent);}.badge-milestone{background:rgba(163,113,247,.16);color:var(--iso);border-color:var(--iso);}",
            ".badge-forecast{background:rgba(210,153,34,.14);color:var(--warn);border-color:var(--warn);border-style:dashed;}",
            ".e2e-baseline-strip{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:0.4rem;padding:8px 12px;border-radius:6px;background:var(--bg);border:1px solid var(--border);font-size:12px;margin:8px 0;}",
            ".e2e-baseline-strip>span{min-width:0;max-width:100%;overflow-wrap:anywhere;}",
            ".beta-branch{margin-top:12px;padding:10px 12px;border:1px dashed var(--border);border-radius:6px;background:var(--bg);}",
            ".beta-branch summary{cursor:pointer;font-weight:600;color:var(--warn);margin-bottom:8px;}",
            ".release-svg-details{margin-top:10px;padding:8px 12px;border:1px solid var(--border);border-radius:6px;background:var(--bg);}",
            ".ptr-cell{white-space:nowrap;}.badge-own{background:rgba(63,185,80,.16);color:var(--ok);border-color:var(--ok);}",
            ".badge-inh{background:rgba(88,166,255,.16);color:var(--accent);border-color:var(--accent);}",
            ".badge-beta{background:rgba(210,153,34,.18);color:var(--warn);border-color:var(--warn);}",
            ".badge-latest{background:rgba(63,185,80,.22);color:var(--ok);border-color:var(--ok);}",
            ".badge-release{background:rgba(88,166,255,.18);color:var(--accent);border-color:var(--accent);}",
            ".badge-purgeable{background:var(--chip);color:var(--muted);border-color:var(--muted);border-style:dashed;}",
        ])
        js = "\n".join([
            '(function(){"use strict";',
            'const KEY="geo_etl_cockpit_theme",root=document.documentElement,btn=document.getElementById("theme-toggle");',
            'function applyTheme(t){const v=(t==="light")?"light":"dark";root.dataset.theme=v;if(btn){btn.textContent=v==="light"?"Theme: Light":"Theme: Dark";}try{localStorage.setItem(KEY,v);}catch(e){}}',
            'let init="dark";try{init=localStorage.getItem(KEY)||root.dataset.theme||"dark";}catch(e){}applyTheme(init);',
            'if(btn){btn.addEventListener("click",function(){applyTheme(root.dataset.theme==="light"?"dark":"light");});}',
            'function applyFilters(scope){',
            '  const tbl=scope.querySelector("table[data-filterable]");if(!tbl){return;}',
            '  const qEl=scope.querySelector("[data-filter-search]"),q=(qEl?qEl.value:"").trim().toLowerCase();',
            '  const archEl=scope.querySelector("#toggle-archive")||document.getElementById("toggle-archive"),showArch=archEl?archEl.checked:true;',
            '  const selects=Array.from(scope.querySelectorAll("[data-filter-col]")),rows=Array.from(tbl.querySelectorAll("tbody tr"));',
            '  let vis=0;rows.forEach(function(r){let ok=true;',
            '    if(!showArch&&r.dataset.archived==="true"){ok=false;}',
            '    if(ok&&q&&r.textContent.toLowerCase().indexOf(q)===-1){ok=false;}',
            '    if(ok){selects.forEach(function(sel){const v=sel.value,col=sel.dataset.filterCol;if(v&&((r.dataset[col]||"")!==v)){ok=false;}});}',
            '    r.style.display=ok?"":"none";if(ok){vis+=1;}});',
            '  const cnt=scope.querySelector("[data-filter-count]");if(cnt){cnt.textContent="Showing "+vis+" / "+rows.length;}',
            '}',
            'const initQ=(function(){try{return new URLSearchParams(window.location.search).get("q")||"";}catch(e){return "";}})();',
            'document.querySelectorAll(".filter-section").forEach(function(sec){const run=function(){applyFilters(sec);};',
            '  sec.querySelectorAll("[data-filter-search]").forEach(function(el){if(initQ&&!el.value){el.value=initQ;}el.addEventListener("input",run);});',
            '  sec.querySelectorAll("[data-filter-col],#toggle-archive").forEach(function(el){el.addEventListener("change",run);});run();});',
            'document.querySelectorAll("table").forEach(function(tbl){const ths=Array.from(tbl.querySelectorAll("thead th[data-sort]"));',
            '  ths.forEach(function(th){th.addEventListener("click",function(){',
            '    const tbody=tbl.querySelector("tbody");if(!tbody){return;}',
            '    const idx=Array.from(th.parentNode.children).indexOf(th),dir=th.dataset.sortDir==="asc"?"desc":"asc";',
            '    ths.forEach(function(x){delete x.dataset.sortDir;});th.dataset.sortDir=dir;',
            '    const rows=Array.from(tbody.querySelectorAll("tr"));',
            '    rows.sort(function(a,b){const ta=(a.children[idx]?a.children[idx].textContent:"").trim(),tb=(b.children[idx]?b.children[idx].textContent:"").trim();',
            '      const na=parseFloat(ta.replace(/[^0-9eE.+\\-]/g,"")),nb=parseFloat(tb.replace(/[^0-9eE.+\\-]/g,""));',
            '      const cmp=(!isNaN(na)&&!isNaN(nb)&&ta!==""&&tb!=="")?(na-nb):ta.localeCompare(tb);return dir==="asc"?cmp:-cmp;});',
            '    rows.forEach(function(r){tbody.appendChild(r);});});});});',
            '})();',
        ])
        css_p = cls.write_text_atomic(out_dir / "assets/cockpit.css", css)
        js_p = cls.write_text_atomic(out_dir / "assets/cockpit.js", js)
        return {"css": css_p, "js": js_p}

    @classmethod
    def render_page_shell(
        cls: Any, title: str, active_nav: str, body_html: str, depth: int = 0, meta: Optional[Mapping[str, Any]] = None
    ) -> str:
        pfx = "../" * max(0, int(depth))
        m: Mapping[str, Any] = meta or {}
        tri = str(m.get("triangle_status") or "UNKNOWN")
        tri_cls = "badge-aligned" if tri == "ALIGNED" else ("badge-triangle" if tri == "TRIANGLE_DRIFT" else "badge-drifted")
        gen_utc = html.escape(str(m.get("generated_at_utc") or ""), quote=True)
        esc_title = html.escape(str(title), quote=True)
        if bool(m.get("is_snapshot", False)):
            nav_html = '<a class="active" href="index.html">Run Snapshot</a><span class="nav-muted">Standalone Offline Capsule Snapshot</span>'
        else:
            nav_html = "".join(f'<a class="{"active" if k == active_nav else ""}" href="{pfx}{fn}">{lbl}</a>' for k, fn, lbl in _NAV_ITEMS)
        anti_fouc = '<script>(function(){try{var t=localStorage.getItem("geo_etl_cockpit_theme");if(t==="light"||t==="dark"){document.documentElement.dataset.theme=t;}}catch(e){}})();</script>'
        return "\n".join([
            '<!DOCTYPE html><html lang="en" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
            f"<title>{esc_title}</title>{anti_fouc}",
            f'<link rel="stylesheet" href="{pfx}assets/cockpit.css"></head><body>',
            '<header class="topbar">',
            f'<div class="brand"><span>GEO-ETL Datalake Cockpit</span><span class="badge {tri_cls}">{html.escape(tri, quote=True)}</span></div>',
            f'<nav class="nav">{nav_html}</nav>',
            '<div class="controls"><button id="theme-toggle" type="button" class="btn">Theme: Dark</button></div></header>',
            f'<main class="container">{body_html}</main>',
            f'<footer class="footer">GEO-ETL Offline Cockpit [TOOL-DEVEX-12] &middot; Generated UTC: {gen_utc or "N/A"} &middot; Zero External CDN</footer>',
            f'<script src="{pfx}assets/cockpit.js"></script></body></html>',
        ])
