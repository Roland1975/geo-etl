# tests/global_arc/config/test_GLOBAL_DEF_TOI_ring_res6_and_typologies.py

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict

import pytest

from config.settings import StrictConfig, _ini_load_priority, _resolve_ring_toi_bbox, load_config
import core.utils.config as utils_cfg_pkg
from core.utils.config.ssot_footprint_preflight import verify_active_footprint_preflight
from core.utils.config.ssot_footprint_resolver import resolve_toi_context
from core.utils.config.toi_ring_resolver import (
    compute_ring_res6_tiles_and_bbox,
    load_toi_typology_catalog,
    parse_toi_ring_slug,
    resolve_toi_ring_spec,
)
from core.utils.execution.exec_valhalla_h3_coverage import (
    compute_profile_required_h3_res6,
    compute_toi_required_h3_res6,
)
import core.utils.utils_config as utils_cfg_facade
from tests.base_test import BaseGeoETLTest
from tools.toggle_aliases import generate_override_file


class TestGlobalDefToiRingRes6AndTypologies(BaseGeoETLTest):
    """[GLOBAL-DEF-TOI] Validates perimeters_toi.ini, 18 topological TOIs & dynamic *_ring{1,2,3}_res6 derivation."""

    def test_GLOBAL_DEF_TOI_ring_res6_and_typologies(self) -> None:
        # 1) perimeters_toi.ini hygiene (zero 'halo' occurrence) & priority level 0
        ini_path = Path("config/ini/perimeters_toi.ini")
        assert ini_path.is_file()
        raw_ini = ini_path.read_text(encoding="utf-8")
        assert "halo" not in raw_ini.lower()
        assert _ini_load_priority(ini_path) == (0, "perimeters_toi.ini")

        # 2) Facades identity (core.utils.config & core.utils.utils_config)
        for fn_name in (
            "parse_toi_ring_slug",
            "compute_ring_res6_tiles_and_bbox",
            "resolve_toi_ring_spec",
            "load_toi_typology_catalog",
        ):
            assert getattr(utils_cfg_pkg, fn_name) is getattr(utils_cfg_facade, fn_name)

        # 3) Full 18 topological base TOIs & exact H3 Res 6 tile counts
        cfg = self.get_prod_config()
        assert isinstance(cfg, StrictConfig)
        assert cfg["perimeters_toi.ring_ks"] == [1, 2, 3]
        assert cfg["perimeters_toi.ring_suffix_pattern"] == "{base}_ring{k}_res6"
        assert cfg["perimeters_toi.ring_clip_to_profile"] is True
        catalog = load_toi_typology_catalog(cfg)
        assert len(catalog) == 18
        expected_tile_counts = {
            "brussels": 28,
            "antwerp_port": 24,
            "zeebrugge": 10,
            "zaventem_airport": 8,
            "charleroi_airport": 9,
            "namur": 21,
            "liege_meuse": 17,
            "ghent": 14,
            "leuven": 12,
            "mons": 10,
            "halle_vilvoorde": 43,
            "brabant_wallon": 34,
            "westhoek_rural": 33,
            "ardenne_rural": 49,
            "hainaut": 448,
            "arlon_luxembourg": 129,
            "eupen_aachen": 29,
            "benelux_fr_de": 2682,
        }
        assert set(catalog.keys()) == set(expected_tile_counts.keys())
        for slug, exp_cnt in expected_tile_counts.items():
            assert f"global.toi_{slug}" in cfg
            tiles = compute_toi_required_h3_res6(cfg, toi_slug=slug)
            assert len(tiles) == exp_cnt, f"Tile count mismatch for {slug}: {len(tiles)} != {exp_cnt}"
        assert "eupen_aachen" in catalog["arlon_luxembourg"]["cousins"] and catalog["eupen_aachen"]["cousins"] == ["arlon_luxembourg"]
        for k, exp_n in ((1, 53), (2, 83), (3, 119)):
            assert len(compute_toi_required_h3_res6(cfg, toi_slug=f"eupen_aachen_ring{k}_res6")) == exp_n

        # 4) Dynamic ring derivation on brussels: 28 -> 52 -> 82 -> 118, monotonic inclusion & load_config hydration
        profile_tiles = set(compute_profile_required_h3_res6(cfg))
        s0 = set(compute_toi_required_h3_res6(cfg, toi_slug="brussels"))
        assert len(s0) == 28
        prev_set = s0
        for k, exp_n in ((1, 52), (2, 82), (3, 118)):
            r_slug = f"brussels_ring{k}_res6"
            assert parse_toi_ring_slug(r_slug, config=cfg) == ("brussels", k)
            r_spec = resolve_toi_context(cfg, toi_slug=r_slug, require_enabled=True)
            assert r_spec is not None
            assert r_spec["toi_slug"] == r_slug and r_spec["base_toi_slug"] == "brussels"
            assert r_spec["ring_k"] == k and r_spec["halo_buffer_km"] == 0.0
            assert r_spec["ring_overture_dataset"] == "benelux_border_corridor"
            r_tiles = compute_toi_required_h3_res6(cfg, toi_slug=r_slug)
            assert r_tiles == r_spec["h3_res6_tiles"] and len(r_tiles) == exp_n
            cur_set = set(r_tiles)
            assert prev_set < cur_set <= profile_tiles
            assert len(r_spec["bbox"]) == 4 and r_spec["bbox"][0] < r_spec["bbox"][2] and r_spec["bbox"][1] < r_spec["bbox"][3]
            prev_set = cur_set

        ov_dir = self.tmp_path / "ov_ring_load"
        ov_dir.mkdir()
        (ov_dir / "ISO_20261129120000_override.ini").write_text(
            "; override/ISO_20261129120000_override.ini\n[global]\nactive_toi = brussels_ring1_res6\n",
            encoding="utf-8",
        )
        cfg_ring = load_config(override_dir_name=ov_dir.as_posix(), apply_override=True)
        r1_spec = resolve_toi_ring_spec(cfg, "brussels_ring1_res6", require_enabled=True)
        assert r1_spec is not None
        assert cfg_ring["global.toi_name"] == "brussels_ring1_res6"
        assert cfg_ring["global.toi_brussels_ring1_res6"] == r1_spec["bbox"]
        assert cfg_ring["global.toi"] == r1_spec["bbox"]

        # 4a) Parity _resolve_ring_toi_bbox vs resolve_toi_ring_spec (clipped & unclipped) + cold-import 0 core.* [GLOBAL-ARC-31]
        for p_slug in ("brussels_ring1_res6", "brussels_ring2_res6", "eupen_aachen_ring1_res6"):
            ref_spec = resolve_toi_ring_spec(cfg, p_slug, require_enabled=False)
            assert ref_spec is not None and _resolve_ring_toi_bbox(cfg, p_slug) == ref_spec["bbox"]
        cfg_noclip = StrictConfig(cfg)
        cfg_noclip["perimeters_toi.ring_clip_to_profile"] = False
        ref_noclip = resolve_toi_ring_spec(cfg_noclip, "eupen_aachen_ring1_res6", require_enabled=False)
        assert ref_noclip is not None and _resolve_ring_toi_bbox(cfg_noclip, "eupen_aachen_ring1_res6") == ref_noclip["bbox"]
        cold_py = (
            "import json, sys; from config.settings import load_config; "
            f"c = load_config(override_dir_name={ov_dir.as_posix()!r}, apply_override=True); "
            "print(json.dumps({'bbox': c['global.toi'], 'core_mods': sorted(m for m in sys.modules if m == 'core' or m.startswith('core.'))}))"
        )
        cold_proc = subprocess.run([sys.executable, "-c", cold_py], capture_output=True, text=True, check=True)
        cold_out = json.loads(cold_proc.stdout.strip())
        assert cold_out["bbox"] == r1_spec["bbox"] and cold_out["core_mods"] == []

        # 4b) CWD-independent resolution of global CSV keys in load_config() [GLOBAL-CFG-1]
        orig_cwd = os.getcwd()
        try:
            os.chdir(self.tmp_path)
            cfg_cwd = load_config(override_dir_name=ov_dir.as_posix(), apply_override=True)
            for ck in ("global.perimeters_toi_cfg_csv", "global.gtfs_profiles_cfg_csv", "global.gtfs_prune_polygons_cfg_csv"):
                p_ck = Path(str(cfg_cwd[ck]))
                assert p_ck.is_absolute() and p_ck.is_file(), f"Expected anchored absolute CSV for {ck}, got {p_ck}"
            assert cfg_cwd["global.toi_name"] == "brussels_ring1_res6"
            cwd_ctx = resolve_toi_context(cfg_cwd, toi_slug="brussels_ring1_res6", require_enabled=True)
            assert cwd_ctx is not None and cwd_ctx["toi_slug"] == "brussels_ring1_res6"
            assert len(compute_profile_required_h3_res6(cfg_cwd)) > 0
        finally:
            os.chdir(orig_cwd)

        # 5) CLI override generation (bounds guard + auto-deduction) & footprint preflight
        fp = verify_active_footprint_preflight(cfg, toi_slug="brussels_ring1_res6")
        assert "brussels" in fp["active_perimeters"] and fp["issues"] == []

        ov_cli_dir = self.tmp_path / "ov_cli"
        with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
            generate_override_file(
                {"ingest_overture_transit"},
                ["ingest_overture_transit"],
                override_dir=ov_cli_dir,
                toi_override="brussels_ring1_res6",
                dataset_override="brussels",
                release_override="2026-10-21.0",
            )
        ov_explicit = generate_override_file(
            {"ingest_overture_transit"},
            ["ingest_overture_transit"],
            override_dir=ov_cli_dir,
            toi_override="brussels_ring1_res6",
            dataset_override="benelux_border_corridor",
            release_override="2026-10-21.0",
        )
        assert "active_toi = brussels_ring1_res6" in ov_explicit.read_text(encoding="utf-8")
        assert "overture_source_dataset = benelux_border_corridor" in ov_explicit.read_text(encoding="utf-8")

        ov_auto_dir = self.tmp_path / "ov_cli_auto"
        ov_auto = generate_override_file(
            {"ingest_overture_transit"},
            ["ingest_overture_transit"],
            override_dir=ov_auto_dir,
            toi_override="brussels_ring1_res6",
            dataset_override=None,
            release_override="2026-10-21.0",
        )
        assert "overture_source_dataset = benelux_border_corridor" in ov_auto.read_text(encoding="utf-8")

        # 6) Fail-Fast rejections [GLOBAL-DEF-TOI]
        for bad_slug in ("brussels_ring0_res6", "brussels_ring4_res6", "brussels_ring1_res6_ring1_res6"):
            with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
                parse_toi_ring_slug(bad_slug, config=cfg)
        with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
            resolve_toi_ring_spec(cfg, "unknown_city_ring1_res6", require_enabled=True)
        with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
            resolve_toi_ring_spec(cfg, "hainaut_crossborder_ring1_res6", require_enabled=True)
        bf_ring = resolve_toi_ring_spec(cfg, "benelux_fr_de_ring1_res6", require_enabled=True)
        assert bf_ring is not None and bf_ring["base_toi_slug"] == "benelux_fr_de"
        with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
            compute_ring_res6_tiles_and_bbox(cfg, [4.5, 50.8, 4.2, 50.9], 1)
        bad_typ_cfg: Dict[str, Any] = {"perimeters_toi.typologies.bad": {"typology": "invalid_kind", "language_zone": "FR", "overture_dataset": "brussels", "ring_overture_dataset": "benelux_border_corridor", "cousins": []}}
        assert _resolve_ring_toi_bbox(cfg, "unknown_city_ring1_res6") is None
        for bad_slug in ("brussels_ring4_res6", "brussels_ring1_res6_ring1_res6"):
            with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
                _resolve_ring_toi_bbox(cfg, bad_slug)
        with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
            load_toi_typology_catalog(bad_typ_cfg)
