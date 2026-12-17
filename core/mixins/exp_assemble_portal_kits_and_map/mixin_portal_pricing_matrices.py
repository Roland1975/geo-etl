# core/mixins/exp_assemble_portal_kits_and_map/mixin_portal_pricing_matrices.py

import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping

from core.mixins.exp_assemble_portal_kits_and_map.mixin_portal_kit_scoping import (
    PORTAL_ORDER,
    SKU_CANONICAL_PACKS_MAP,
)
from core.mixins.exp_assemble_portal_kits_and_map.mixin_portal_playbooks_and_docs import COVERAGE_DISPLAY_LABELS
from core.utils.config.exports_catalog_loader import ANNUAL_EUR_PRICE_RE

_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_FORBIDDEN_PURCHASE_RE = re.compile(r"/\s*purchase\b", re.IGNORECASE)
_UNRESOLVED_PH_RE = re.compile(r"\{[a-z][a-z0-9_]*\}")
_QA_MISSING_ADMIN_RE = re.compile(r";\s*[^;]*QA_MISSING_ADMIN[^;]*")


class PortalPricingMatricesMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] Renders root MASTER_CATALOG_AND_PRICING_MATRIX.md and 4 sealed {portal}/docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md."""

    def _build_matrix_common_ctx(
        self: Any,
        catalog: Mapping[str, Any],
        territory_metrics: Mapping[str, Mapping[str, Any]],
        templates: Mapping[str, Any],
        catalog_version: str,
        release_mode: str,
        s3_bucket_uri: str,
        s3_region: str,
        gtfs_count: int,
    ) -> Dict[str, Any]:
        """1. Validates pricing_matrices template contract Fail-Fast and builds dynamic formatting context."""
        if "pricing_matrices" not in templates or not isinstance(templates["pricing_matrices"], Mapping):
            raise KeyError("[REG-EXP-03] Missing 'pricing_matrices' section in playbooks_and_legal_templates.yaml.")
        pm = templates["pricing_matrices"]
        for req_key in ("master", "portal", "sku_descriptions"):
            if req_key not in pm or not isinstance(pm[req_key], Mapping):
                raise KeyError(f"[REG-EXP-03] Missing 'pricing_matrices.{req_key}' section in YAML template.")
        territories = catalog["territories"]
        corr: Mapping[str, Any] = (
            territory_metrics["benelux_fr_de_corridor"]
            if "benelux_fr_de_corridor" in territory_metrics
            else {"res12_cells": 0, "res9_cells": 0, "country_counts": {}}
        )
        r12_n, r9_n = int(corr["res12_cells"]), int(corr["res9_cells"])
        r12_s = f"{r12_n / 1e6:.2f}M" if r12_n >= 1_000_000 else (f"{r12_n / 1e3:.1f}K" if r12_n >= 1_000 else str(r12_n))
        r9_s = f"{r9_n / 1e6:.2f}M" if r9_n >= 1_000_000 else (f"{r9_n / 1e3:.1f}K" if r9_n >= 1_000 else str(r9_n))
        c_counts = corr["country_counts"] if "country_counts" in corr else {}
        cc_cnt = sum(1 for k, v in c_counts.items() if k != "UNKNOWN" and int(v) > 0) or 5
        basins_cnt = sum(1 for t in territories.values() if bool(t["enabled"]) and str(t["category"]) == "CROSSBORDER_BASIN")
        return {
            "catalog_version": catalog_version,
            "release_mode": release_mode,
            "res12_cells": f"{r12_n:,}",
            "res12_cells_short": r12_s,
            "res9_hexes": f"{r9_n:,}",
            "res9_hexes_short": r9_s,
            "countries_count": cc_cnt,
            "territories_count": int(catalog["territories_count"]),
            "basins_count": basins_cnt,
            "routes_count": int(catalog["routes_count"]),
            "gtfs_count": int(gtfs_count),
            "s3_bucket_uri": s3_bucket_uri,
            "s3_region": s3_region,
        }

    def _resolve_route_data_paths(self: Any, route: Mapping[str, Any], scope: Mapping[str, Any]) -> str:
        """2. Resolves autonomous local data/... paths (0 ../data/) for a commercial route from flat Datarade specs or SKU_CANONICAL_PACKS_MAP."""
        _ = scope
        if str(route["target_portal"]) == "datarade":
            spec = self.resolve_datarade_route_flat_specs(route)
            rel_dir, pfx, f_packs = spec["rel_dir"], spec["prefix"], spec["flat_packs"]
            extra = f" (+{len(f_packs) - 1} Res12)" if len(f_packs) > 1 else ""
            return f"`{rel_dir}/{pfx}_01_address_grid_res12.parquet`{extra}; `{rel_dir}/{pfx}_06_neighborhood_res9.{{geoparquet,gpkg,csv.gz}}`"
        sku_id, t_slug = str(route["sku_id"]), str(route["territory_slug"])
        if sku_id not in SKU_CANONICAL_PACKS_MAP:
            raise KeyError(f"[REG-EXP-03] Unknown SKU '{sku_id}' in SKU_CANONICAL_PACKS_MAP for route '{route['route_id']}'.")
        packs = SKU_CANONICAL_PACKS_MAP[sku_id]
        fmts = set(str(f) for f in route["required_formats"])
        parts: List[str] = []
        if "parquet_res12" in fmts or "delta_res12" in fmts:
            extra = f" (+{len(packs) - 1} packs)" if len(packs) > 1 else ""
            parts.append(f"`data/canonical/pack_spine_res12/territory={t_slug}/`{extra}")
        if "delta_res12" in fmts:
            parts.append(f"`data/delta/{packs[0]}/territory={t_slug}/`")
        for res_key in ("res9", "res8"):
            if f"geoparquet_{res_key}" in fmts:
                parts.append(f"`data/rollups/geoparquet/rollup_geo_{res_key}/territory={t_slug}/`")
            if f"gpkg_{res_key}" in fmts:
                parts.append(f"`data/rollups/gpkg/territory={t_slug}/rollup_{res_key}.gpkg`")
            if f"csv_{res_key}" in fmts:
                parts.append(f"`data/rollups/csv_gz/territory={t_slug}/rollup_{res_key}.csv.gz`")
        return "; ".join(parts)

    def render_master_pricing_matrix(
        self: Any,
        run_dir: Path,
        release_dir: Path,
        portal_scopes: Mapping[str, Mapping[str, Any]],
        catalog: Mapping[str, Any],
        territory_metrics: Mapping[str, Mapping[str, Any]],
        templates: Mapping[str, Any],
        catalog_version: str,
        release_mode: str,
        s3_bucket_uri: str,
        s3_region: str,
        gtfs_count: int,
    ) -> Path:
        """3. Atomically writes root MASTER_CATALOG_AND_PRICING_MATRIX.md (4 portals x 10 territories x 27 routes, EUR / yr)."""
        _ = release_dir
        ctx = self._build_matrix_common_ctx(catalog, territory_metrics, templates, catalog_version, release_mode, s3_bucket_uri, s3_region, gtfs_count)
        pm = templates["pricing_matrices"]
        m_tpl, sku_descs = pm["master"], pm["sku_descriptions"]
        sec = m_tpl["section_headers"]
        territories = catalog["territories"]
        active_routes = [r for r in catalog["routes"].values() if bool(r["enabled"])]
        active_portals = [p for p in PORTAL_ORDER if p in portal_scopes]
        ctx["primary_portal"] = active_portals[0]
        ctx["active_portals_count"] = len(active_portals)

        p_rows = ["| Portal | Routes | Scoped Territories | Annual Price Range (EUR / yr) | Required Formats | Autonomous Kit Path |", "| :--- | ---: | ---: | :--- | :--- | :--- |"]
        for portal in active_portals:
            sc = portal_scopes[portal]
            prices = [int(m.group(1)) for r in sc["routes"] for m in (ANNUAL_EUR_PRICE_RE.search(str(r["portal_pricing_hint"])),) if m]
            paid = [p for p in prices if p > 0]
            p_rng = f"EUR {min(paid)}..{max(paid)} / yr (incl. EUR 0 / yr sample)" if (paid and 0 in prices) else (f"EUR {min(paid)}..{max(paid)} / yr" if paid else "EUR 0 / yr")
            p_rows.append(f"| `{portal}` | {len(sc['routes'])} | {len(sc['all_territories'])} | {p_rng} | `{'|'.join(sc['formats'])}` | `release_{catalog_version}/{portal}/` |")

        portal_hdrs = [str(templates["playbooks"][p]["portal_label"]) for p in active_portals]
        t_rows = [f"| Territory | Category | Coverage | {' | '.join(portal_hdrs)} |", "| :--- | :--- | :--- |" + " :--- |" * len(active_portals)]
        for slug, t_info in territories.items():
            if not bool(t_info["enabled"]):
                continue
            cells: List[str] = []
            for portal in active_portals:
                matched = [f"{r['sku_id']}: {r['portal_pricing_hint']}" for r in portal_scopes[portal]["routes"] if str(r["territory_slug"]) == slug]
                cells.append("<br>".join(matched) if matched else "-")
            t_rows.append(f"| `{slug}` ({t_info['display_name']}) | `{t_info['category']}` | `{t_info['coverage_completeness']}` | {' | '.join(cells)} |")

        r_rows = ["| Route ID | Portal | Territory | SKU | Exposure | Annual Pricing | Formats | Local Kit Data Paths | SKU Description |", "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
        for r in active_routes:
            p_slug, sku_id = str(r["target_portal"]), str(r["sku_id"])
            desc = str(sku_descs[sku_id]).format(**ctx) if sku_id in sku_descs else sku_id
            d_paths = self._resolve_route_data_paths(r, portal_scopes[p_slug])
            r_rows.append(f"| `{r['route_id']}` | `{p_slug}` | `{r['territory_slug']}` | `{sku_id}` | `{r['exposure_mode']}` | {r['portal_pricing_hint']} | `{'|'.join(r['required_formats'])}` | {d_paths} | {desc} |")

        f_rows = ["| Territory | Display Name | Coverage | H3 Res 12 | H3 Res 9 | H3 Res 8 | H3 Res 6 | ZSTD MB | Boundary Caveat |", "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |"]
        for slug, t_info in territories.items():
            if not bool(t_info["enabled"]):
                continue
            m = territory_metrics[slug]
            f_rows.append(f"| `{slug}` | {t_info['display_name']} | `{t_info['coverage_completeness']}` | {m['res12_cells']:,} | {m['res9_cells']:,} | {m['res8_cells']:,} | {m['res6_tiles']:,} | {m['total_zstd_mb']:.2f} | {t_info['bounds_caveat_note']} |")

        lines: List[str] = [
            f"# {str(m_tpl['title']).format(**ctx)}", "", f"> {str(m_tpl['subtitle']).format(**ctx)}", "",
            *[f"- {str(ln).format(**ctx)}" for ln in m_tpl["metadata_lines"]], "",
            "### Pricing & Licensing Governance Rules",
            *[f"- {str(b).format(**ctx)}" for b in m_tpl["pricing_policy_bullets"]], "",
            str(sec["summary_by_portal"]).format(**ctx), *p_rows, "",
            str(sec["territory_matrix"]).format(**ctx), *t_rows, "",
            str(sec["full_routes_catalog"]).format(**ctx), *r_rows, "",
            str(sec["territories_coverage"]).format(**ctx), *f_rows, "",
            str(sec["quickstart_duckdb"]).format(**ctx), str(m_tpl["duckdb_snippet"]).format(**ctx).strip(), "",
            "---", str(m_tpl["footer"]).format(**ctx),
        ]
        md_text = "\n".join(lines) + "\n"
        if _UNRESOLVED_PH_RE.search(md_text):
            raise ValueError(f"[REG-EXP-03] Unresolved placeholder detected in {m_tpl['filename']}.")
        if _FORBIDDEN_PURCHASE_RE.search(md_text) or "../data/" in md_text:
            raise ValueError(f"[REG-EXP-03] Forbidden '/ purchase' or '../data/' reference detected in {m_tpl['filename']}.")
        if _BANNED_CRS_RE.search(md_text):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS detected in {m_tpl['filename']}.")

        out_path = Path(run_dir) / str(m_tpl["filename"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(f".tmp.{os.getpid()}.md")
        tmp_path.write_text(md_text, encoding="utf-8")
        os.replace(tmp_path, out_path)
        return out_path

    def render_portal_pricing_matrices(
        self: Any,
        release_dir: Path,
        portal_scopes: Mapping[str, Mapping[str, Any]],
        catalog: Mapping[str, Any],
        territory_metrics: Mapping[str, Mapping[str, Any]],
        templates: Mapping[str, Any],
        catalog_version: str,
        release_mode: str,
        s3_bucket_uri: str,
        s3_region: str,
        gtfs_count: int,
    ) -> Dict[str, Path]:
        """4. Atomically writes 4 strictly sealed {portal}/docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md files (0 cross-portal leak)."""
        ctx = self._build_matrix_common_ctx(catalog, territory_metrics, templates, catalog_version, release_mode, s3_bucket_uri, s3_region, gtfs_count)
        pm, common = templates["pricing_matrices"], templates["common_blocks"]
        p_tpl, sku_descs = pm["portal"], pm["sku_descriptions"]
        sec = p_tpl["section_headers"]
        territories = catalog["territories"]
        written: Dict[str, Path] = {}

        for portal in [p for p in PORTAL_ORDER if p in portal_scopes]:
            sc = portal_scopes[portal]
            p_label = str(templates["playbooks"][portal]["portal_label"])
            p_ctx = {
                **ctx,
                "portal_label": p_label,
                "portal_slug": portal,
                "portal_routes_count": len(sc["routes"]),
                "portal_territories_count": len(sc["all_territories"]),
                "required_formats_csv": ", ".join(sc["formats"]),
                "eula_template": str(sc["eula_templates"][0]),
            }
            o_rows = ["| Route ID | Territory | SKU | Exposure | Annual Pricing | Local Kit Data Paths | SKU Description |", "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
            for r in sc["routes"]:
                sku_id = str(r["sku_id"])
                desc = str(sku_descs[sku_id]).format(**p_ctx) if sku_id in sku_descs else sku_id
                d_paths = self._resolve_route_data_paths(r, sc)
                o_rows.append(f"| `{r['route_id']}` | `{r['territory_slug']}` | `{sku_id}` | `{r['exposure_mode']}` | {r['portal_pricing_hint']} | {d_paths} | {desc} |")

            f_rows = ["| Territory | Display Name | Coverage | H3 Res 12 | H3 Res 9 | H3 Res 8 | H3 Res 6 | ZSTD MB | Boundary Caveat |", "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |"]
            for slug in sc["all_territories"]:
                t_info, m = territories[slug], territory_metrics[slug]
                raw_cov = str(t_info["coverage_completeness"])
                cov_disp = COVERAGE_DISPLAY_LABELS[raw_cov] if raw_cov in COVERAGE_DISPLAY_LABELS else f"`{raw_cov}`"
                clean_caveat = _QA_MISSING_ADMIN_RE.sub("", str(t_info["bounds_caveat_note"])).strip()
                f_rows.append(f"| `{slug}` | {t_info['display_name']} | {cov_disp} | {m['res12_cells']:,} | {m['res9_cells']:,} | {m['res8_cells']:,} | {m['res6_tiles']:,} | {m['total_zstd_mb']:.2f} | {clean_caveat} |")

            lines: List[str] = [
                f"# {str(p_tpl['title']).format(**p_ctx)}", "", f"> {str(p_tpl['subtitle']).format(**p_ctx)}", "",
                *[f"- {str(ln).format(**p_ctx)}" for ln in p_tpl["metadata_lines"]], "",
                str(sec["offers_matrix"]).format(**p_ctx), *o_rows, "",
                str(sec["territory_footprint"]).format(**p_ctx), *f_rows, "",
                str(sec["quickstart_duckdb"]).format(**p_ctx), str(p_tpl["duckdb_snippet"]).format(**p_ctx).strip(), "",
                str(sec["compliance_and_licensing"]).format(**p_ctx),
                str(common["gdpr_summary"]).format(**p_ctx), "",
                str(common["border_honesty_notice"]).format(**p_ctx), "",
                f"- **License Agreement**: `legal/{sc['eula_templates'][0]}` | `legal/ATTRIBUTION_AND_LICENSES.txt` | `legal/PRIVACY_GDPR_STATEMENT.md`", "",
                "---", str(p_tpl["footer"]).format(**p_ctx),
            ]
            md_text = "\n".join(lines) + "\n"
            if _UNRESOLVED_PH_RE.search(md_text):
                raise ValueError(f"[REG-EXP-03] Unresolved placeholder detected in {portal}/docs/{p_tpl['filename']}.")
            if _FORBIDDEN_PURCHASE_RE.search(md_text) or "../data/" in md_text:
                raise ValueError(f"[REG-EXP-03] Forbidden '/ purchase' or '../data/' reference detected in {portal}/docs/{p_tpl['filename']}.")
            if _BANNED_CRS_RE.search(md_text):
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS detected in {portal}/docs/{p_tpl['filename']}.")
            if "QA_MISSING_ADMIN" in md_text:
                raise ValueError(f"[REG-EXP-03] Unmasked QA_MISSING_ADMIN token detected in {portal}/docs/{p_tpl['filename']}.")
            if "BORDER_CORRIDOR" in md_text:
                raise ValueError(f"[REG-EXP-03] Unmapped BORDER_CORRIDOR token detected in {portal}/docs/{p_tpl['filename']}.")
            md_low = md_text.lower()
            leaked = [other for other in PORTAL_ORDER if other != portal and other in md_low]
            if leaked:
                raise ValueError(f"[REG-EXP-03] Cross-portal leak in {portal}/docs/{p_tpl['filename']}: found {leaked}.")

            docs_dir = Path(release_dir) / portal / "docs"
            docs_dir.mkdir(parents=True, exist_ok=True)
            out_path = docs_dir / str(p_tpl["filename"])
            tmp_path = out_path.with_suffix(f".tmp.{os.getpid()}.md")
            tmp_path.write_text(md_text, encoding="utf-8")
            os.replace(tmp_path, out_path)
            written[portal] = out_path
        return written
