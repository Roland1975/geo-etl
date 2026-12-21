# tools/mixins/reproduce_script/mixin_reproduce_renderer.py

from datetime import datetime, timezone
from typing import Any, List, Mapping


class ReproduceRendererMixin:
    """[TOOL-DEVEX-13] Renders portable, executable, self-documented E2E Bash reproduction scripts."""

    @classmethod
    def render_bash_header_and_helpers(cls: Any, ctx: Mapping[str, Any]) -> str:
        prov = ctx["provenance"]
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        src_run = str(ctx["run_id"]).strip() or "N/A (forward greenfield)"
        cap_rel = str(ctx["capsule_rel_path"]).strip() or "N/A"
        f_ov, f_osm, f_gtfs = ("1" if ctx["fetch_overture"] else "0"), ("1" if ctx["fetch_osm"] else "0"), ("1" if ctx["fetch_gtfs"] else "0")
        s_40_55 = str(ctx["infra_stages_40_55"]).strip() or "40-55"
        out_rel = str(ctx["out_path"]).strip() if "out_path" in ctx else ""
        out_arg = f" out={out_rel}" if out_rel else ""
        if ctx["mode"] == "reverse":
            gen_cmd = f"make reproduce-script run={src_run} dag={ctx['target_dag']}{out_arg}"
        else:
            gen_cmd = f"make reproduce-script toi={ctx['toi']} dataset={ctx['dataset']} profile={ctx['profile']} release={ctx['release']} drop={ctx['drop_date']} fetch_overture={f_ov} fetch_osm={f_osm} fetch_gtfs={f_gtfs}{out_arg}"
        return "\n".join([
            "#!/usr/bin/env bash",
            "set -euo pipefail",
            "",
            "# ==============================================================================",
            "# GEO-ETL End-to-End Reproduction Script ([TOOL-DEVEX-13])",
            f"# Mode          : {ctx['mode']} | Target DAG: {ctx['target_dag']}",
            f"# Source Run    : {src_run}",
            f"# Capsule Path  : {cap_rel}",
            f"# Generated UTC : {now_utc}",
            f"# Provenance    : overture={prov['overture']} | infra={prov['infra']} | iso={prov['iso']}" + (f" | exports={prov['exports']}" if "exports" in prov else ""),
            f"# Generator Cmd : {gen_cmd}",
            "# ==============================================================================",
            "",
            "# Configurable runtime parameters (override via environment variables)",
            f'RELEASE="${{RELEASE:-{ctx["release"]}}}"',
            f'DROP_DATE="${{DROP_DATE:-{ctx["drop_date"]}}}"',
            f'TOI="${{TOI:-{ctx["toi"]}}}"',
            f'DATASET="${{DATASET:-{ctx["dataset"]}}}"',
            f'PROFILE="${{PROFILE:-{ctx["profile"]}}}"',
            f'OSM_BUNDLE_ID="${{OSM_BUNDLE_ID:-{ctx["osm_bundle_id"]}}}"',
            f'FETCH_OVERTURE="${{FETCH_OVERTURE:-{f_ov}}}"',
            f'FETCH_OSM="${{FETCH_OSM:-{f_osm}}}"',
            f'FETCH_GTFS="${{FETCH_GTFS:-{f_gtfs}}}"',
            *[f'{k}="${{{k}:-1}}"' for k in ("RUN_OVERTURE", "RUN_INFRA_0_30", "RUN_INFRA_40_55", "RUN_INFRA_PROMOTE", "RUN_ISO", "RUN_COCKPIT")],
            *([f'RUN_EXPORTS="${{RUN_EXPORTS:-1}}"', f'EXPORTS_STAGES="${{EXPORTS_STAGES:-{str(ctx.get("exports_stages") or "10-40").strip()}}}"', f'PARENT_ISO_RUN="${{PARENT_ISO_RUN:-{str(ctx.get("parent_iso_run_id") or "").strip()}}}"'] if ctx.get("exports_enabled") else []),
            f'INFRA_STAGES_40_55="${{INFRA_STAGES_40_55:-{s_40_55}}}"',
            "",
            "# CLI argument parsing (--dry-run is the safe default)",
            "DRY_RUN=1",
            'for arg in "$@"; do',
            '  case "${arg}" in',
            "    --dry-run) DRY_RUN=1 ;;",
            "    --execute) DRY_RUN=0 ;;",
            "    -h|--help)",
            "      cat <<'USAGE'",
            'Usage: bash "$0" [--dry-run | --execute | --help]',
            "  --dry-run  Print all planned Makefile commands without executing them (default).",
            "  --execute  Execute the full E2E pipeline sequence in-place.",
            "  --help     Display this usage message and exit 0.",
            "Environment overrides: RELEASE, DROP_DATE, TOI, DATASET, PROFILE, FETCH_OVERTURE, FETCH_OSM, FETCH_GTFS, RUN_OVERTURE, RUN_INFRA_0_30, RUN_INFRA_40_55, RUN_INFRA_PROMOTE, RUN_ISO" + (", RUN_EXPORTS, EXPORTS_STAGES, PARENT_ISO_RUN" if ctx.get("exports_enabled") else "") + ", RUN_COCKPIT, INFRA_STAGES_40_55.",
            "USAGE",
            "      exit 0 ;;",
            "    *)",
            '      echo "ERROR: Unknown argument \'${arg}\'. Use --dry-run, --execute, or --help." >&2',
            "      exit 2 ;;",
            "  esac",
            "done",
            "",
            "# Portable Python resolver (container-native or host-to-geo-etl docker exec)",
            "resolve_python_cmd() {",
            '  if [[ -n "${GEO_ETL_PYTHON:-}" ]]; then echo "${GEO_ETL_PYTHON}"',
            '  elif [[ -f "/.dockerenv" ]]; then echo "python3"',
            '  elif command -v docker >/dev/null 2>&1 && docker ps --format "{{.Names}}" 2>/dev/null | grep -qx "geo-etl"; then echo "docker exec -i geo-etl python"',
            '  else echo "python3"; fi',
            "}",
            "",
            "# Fail-Fast dynamic runtime resolution for RELEASE=auto and DROP_DATE=auto",
            'if [[ "${RELEASE}" == "auto" ]]; then',
            '  if [[ "${DRY_RUN}" == "1" ]]; then',
            '    echo "[DRY-RUN] Dynamic runtime resolution (skipped in dry-run): $(resolve_python_cmd) tools/reproduce_script.py --resolve-release --fetch-overture ${FETCH_OVERTURE}"',
            "  else",
            '    PY_CMD="$(resolve_python_cmd)"',
            '    RELEASE="$(${PY_CMD} tools/reproduce_script.py --resolve-release --fetch-overture "${FETCH_OVERTURE}")"',
            '    echo "[EXECUTE] Resolved dynamic RELEASE=${RELEASE}"',
            "  fi",
            "fi",
            'if [[ "${DROP_DATE}" == "auto" ]]; then',
            '  if [[ "${DRY_RUN}" == "1" ]]; then',
            '    echo "[DRY-RUN] Dynamic runtime resolution (skipped in dry-run): $(resolve_python_cmd) tools/reproduce_script.py --resolve-drop --fetch-osm ${FETCH_OSM} --fetch-gtfs ${FETCH_GTFS}"',
            "  else",
            '    PY_CMD="$(resolve_python_cmd)"',
            '    DROP_DATE="$(${PY_CMD} tools/reproduce_script.py --resolve-drop --fetch-osm "${FETCH_OSM}" --fetch-gtfs "${FETCH_GTFS}")"',
            '    echo "[EXECUTE] Resolved dynamic DROP_DATE=${DROP_DATE}"',
            "  fi",
            "fi",
            "",
            "# Command runner respecting --dry-run vs --execute",
            "run_cmd() {",
            '  if [[ "${DRY_RUN}" == "1" ]]; then echo "[DRY-RUN] $*"; else echo "[EXECUTE] $*"; "$@"; fi',
            "}",
        ])

    @classmethod
    def render_overture_section(cls: Any, ctx: Mapping[str, Any]) -> str:
        if not ctx["overture_enabled"]:
            return ""
        ov_stages = str(ctx["overture_stages"]).strip() or "0-60"
        lean_arg = " lean=1" if ctx["lean_mode"] else ""
        return "\n".join([
            "# ------------------------------------------------------------------------------",
            f"# PHASE 1: OVERTURE Bronze & Derived Stores (overture_v3 | source={ctx['provenance']['overture']})",
            "# ------------------------------------------------------------------------------",
            'if [[ "${RUN_OVERTURE}" == "1" ]]; then',
            '  if [[ "${FETCH_OVERTURE}" == "1" ]]; then',
            '    run_cmd make overture-schema-check release="${RELEASE}" dataset="${DATASET}"',
            f'    run_cmd make overture-activate stages="0-60" release="${{RELEASE}}" dataset="${{DATASET}}"{lean_arg}',
            "  else",
            f'    run_cmd make overture-activate stages="{ov_stages}" release="${{RELEASE}}" dataset="${{DATASET}}" skip_schema_check=1{lean_arg}',
            "  fi",
            "  run_cmd make overture",
            "  # Run overture-diff strictly BEFORE overture-promote (sync_ini=0 preserves local INI overrides)",
            '  run_cmd make overture-diff release="${RELEASE}" dataset="${DATASET}"',
            '  run_cmd make overture-promote release="${RELEASE}" dataset="${DATASET}" sync_ini=0',
            '  run_cmd make overture-check release="${RELEASE}" dataset="${DATASET}"',
            "fi",
        ])

    @classmethod
    def render_infra_section(cls: Any, ctx: Mapping[str, Any]) -> str:
        if not ctx["infra_enabled"]:
            return ""
        s_0_30 = str(ctx["infra_stages_0_30"]).strip() or "0-30"
        pin_parts = [f'{k}="{ctx[ck]}"' for k, ck in (("baseline_run", "pinned_baseline_run"), ("graph_hash", "pinned_graph_hash"), ("res6_scope", "pinned_res6_scope")) if str(ctx[ck]).strip()]
        pin_suffix = (" " + " ".join(pin_parts)) if pin_parts else ""
        lines: List[str] = [
            "# ------------------------------------------------------------------------------",
            f"# PHASE 2: INFRA Routing Graph, Isochrones & Pillars (infra_v3 | source={ctx['provenance']['infra']})",
            "# ------------------------------------------------------------------------------",
            'if [[ "${RUN_INFRA_0_30}" == "1" ]]; then',
            "  # Optional upstream OSM/GTFS discovery, atomic download, and P90 date preparation",
            '  if [[ "${FETCH_OSM}" == "1" || "${FETCH_GTFS}" == "1" ]]; then',
            '    run_cmd make sources-discover toi="${TOI}" target_drop="${DROP_DATE}" overture_release="${RELEASE}"',
            '    if [[ "${FETCH_OSM}" == "1" && "${FETCH_GTFS}" == "0" ]]; then run_cmd make sources-fetch target_drop="${DROP_DATE}" only=osm',
            '    elif [[ "${FETCH_OSM}" == "0" && "${FETCH_GTFS}" == "1" ]]; then run_cmd make sources-fetch target_drop="${DROP_DATE}" only=gtfs',
            '    else run_cmd make sources-fetch target_drop="${DROP_DATE}"; fi',
            '    run_cmd make infra-prepare drop="${DROP_DATE}"',
            "  fi",
        ]
        if ctx["infra_run_0_30"]:
            lines.extend([f'  run_cmd make infra-activate stages="{s_0_30}" drop="${{DROP_DATE}}" toi="${{TOI}}" dataset="${{DATASET}}" release="${{RELEASE}}" profile="${{PROFILE}}"', "  run_cmd make infra"])
        else:
            lines.extend(['  if [[ "${FETCH_OSM}" == "1" || "${FETCH_GTFS}" == "1" ]]; then', f'    run_cmd make infra-activate stages="{s_0_30}" drop="${{DROP_DATE}}" toi="${{TOI}}" dataset="${{DATASET}}" release="${{RELEASE}}" profile="${{PROFILE}}"', "    run_cmd make infra", "  fi"])
        lines.append("fi")
        if ctx["infra_run_40_55"]:
            lines.extend([
                'if [[ "${RUN_INFRA_40_55}" == "1" ]]; then',
                "  # [OPS-VALHALLA-MEM] Strictly restart Dual-Valhalla (~0.3 GiB/container) BEFORE stages 40-55",
                "  run_cmd make valhalla-restart",
                f'  run_cmd make infra-activate stages="${{INFRA_STAGES_40_55}}" drop="${{DROP_DATE}}" toi="${{TOI}}" dataset="${{DATASET}}" release="${{RELEASE}}" profile="${{PROFILE}}"{pin_suffix}',
                "  run_cmd make infra",
                "fi",
            ])
        lines.extend([
            'if [[ "${RUN_INFRA_PROMOTE}" == "1" ]]; then',
            "  # [OPS-VALHALLA-MEM] [REG-VAL-10] Restart Dual-Valhalla (~0.3 GiB/container) BEFORE infra-promote to reclaim Stage 50/55 RSS",
            "  run_cmd make valhalla-restart",
            '  run_cmd make infra-promote profile="${PROFILE}"',
            "  # [OPS-VALHALLA-MEM] Strictly stop Dual-Valhalla (~31 GiB RAM freed) AFTER infra-promote and BEFORE make etl",
            "  run_cmd make valhalla-stop",
            "  run_cmd make infra-check offline=1",
            "fi",
        ])
        return "\n".join(lines)

    @classmethod
    def render_iso_and_cockpit_section(cls: Any, ctx: Mapping[str, Any]) -> str:
        lines: List[str] = []
        if ctx["iso_enabled"]:
            iso_stages = str(ctx["iso_stages"]).strip() or "0-100"
            pin_parts = [f'{k}="{ctx[ck]}"' for k, ck in (("baseline_run", "pinned_baseline_run"), ("graph_hash", "pinned_graph_hash"), ("res6_scope", "pinned_res6_scope")) if str(ctx[ck]).strip()]
            pin_suffix = (" " + " ".join(pin_parts)) if pin_parts else ""
            lines.extend([
                "# ------------------------------------------------------------------------------",
                f"# PHASE 3: ISO Silver/Gold Data Mart (0 Valhalla HTTP calls | source={ctx['provenance']['iso']})",
                "# ------------------------------------------------------------------------------",
                'if [[ "${RUN_ISO}" == "1" ]]; then',
                f'  run_cmd make iso-activate stages="{iso_stages}" release="${{RELEASE}}" dataset="${{DATASET}}" toi="${{TOI}}" profile="${{PROFILE}}"{pin_suffix}',
                "  run_cmd make etl",
                "fi",
                "",
            ])
        has_exp = bool(ctx.get("exports_enabled"))
        if has_exp:
            lines.extend([cls.render_exports_section(ctx), ""])
        cockpit_phase = "PHASE 5" if has_exp else "PHASE 4"
        lines.extend([
            "# ------------------------------------------------------------------------------",
            f"# {cockpit_phase}: Datalake Cockpit Offline Portal Refresh",
            "# ------------------------------------------------------------------------------",
            'if [[ "${RUN_COCKPIT}" == "1" ]]; then',
            "  run_cmd make cockpit",
            "fi",
        ])
        return "\n".join(lines)
