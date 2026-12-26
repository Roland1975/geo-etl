# tests/test_BUILDER_PUB_04_publish_and_ip_guard.py

from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Dict, List, Tuple
import pytest

from core.portal_guards import LOGO_REL_PATH, audit_public_logo, parse_jpeg_dimensions
from tests.site_audit_helpers import assert_publish_dst_confinement_guards, build_synthetic_jpeg
from tools.publish_public import PublishPublicTool, main as publish_public_main


def test_BUILDER_PUB_04_publish_dry_run_apply_and_cli(
    public_built_workspace: Tuple[Path, Dict[str, Any], Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """[BUILDER-PUB-04] Verifies colored apply=0 dry-run vs apply=1 live rsync, CLI default dry-run, and missing dst."""
    ws, cfg, _pub_dir = public_built_workspace
    dst_dir = ws.parent / "isfyou_site_out"
    seen_cmds: List[List[str]] = []

    def fake_run(cmd: List[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="mock rsync ok\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    pub_tool = PublishPublicTool(root_dir=ws, config=cfg)

    r_dry = pub_tool.execute(apply=False, dst_override=dst_dir.as_posix())
    out_dry = capsys.readouterr().out
    assert r_dry["apply"] == 0 and r_dry["mode"] == "DRY_RUN"
    assert "apply=0" in out_dry and "\033[1;33m" in out_dry
    assert "--dry-run" in seen_cmds[-1] and "--delete" in seen_cmds[-1] and "--exclude=.git" in seen_cmds[-1]

    r_live = pub_tool.execute(apply=True, dst_override=dst_dir.as_posix())
    out_live = capsys.readouterr().out
    assert r_live["apply"] == 1 and r_live["mode"] == "APPLY"
    assert "apply=1" in out_live and "\033[1;32m" in out_live
    assert "--dry-run" not in seen_cmds[-1] and "--delete" in seen_cmds[-1] and "--exclude=.git" in seen_cmds[-1]

    rc = publish_public_main(["--root-dir", ws.as_posix(), "--dst-dir", dst_dir.as_posix()])
    out_cli = capsys.readouterr().out
    assert rc == 0 and "apply=0" in out_cli and "\033[1;33m" in out_cli
    assert "--dry-run" in seen_cmds[-1] and "--exclude=.git" in seen_cmds[-1]

    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-PUB-04\]"):
        pub_tool.execute(apply=False, dst_override=(ws.parent / "nonexistent_site_out").as_posix())

    calls_before = len(seen_cmds)
    for bad_dst in (_pub_dir, _pub_dir / "nested", _pub_dir.parent, ws, ws / "inside_root", ws.parent):
        with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\]"):
            pub_tool.execute(apply=False, dst_override=bad_dst.as_posix())
    assert len(seen_cmds) == calls_before
    assert_publish_dst_confinement_guards(ws, cfg, PublishPublicTool, seen_cmds)


def test_BUILDER_PUB_04_audit_public_dist_ip_and_link_guards(
    public_built_workspace: Tuple[Path, Dict[str, Any], Path],
) -> None:
    """[BUILDER-PUB-04] Verifies audit_public_dist rejects Parquet, dev artifacts, leaks, bad links, CRS/WGS84, and violets."""
    ws, cfg, pub_dir = public_built_workspace
    pub_tool = PublishPublicTool(root_dir=ws, config=cfg)

    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-PUB-04\]"):
        pub_tool.audit_public_dist(ws / "missing_public_dist")

    for forb_rel in (
        ".vscode/settings.json", ".git/HEAD", ".aws/config", "AGENTS.md", "meta_prompt.yaml",
        "agent_harness_contract.yaml", "mypy.ini", "pytest.ini", "datarade_editorial_manifest.json",
        "s3_upload_manifest.json", "ssot_manifest.json", "common_manifest.json", "release.json",
    ):
        probe_p = pub_dir / forb_rel
        top_p = pub_dir / Path(forb_rel).parts[0]
        probe_p.parent.mkdir(parents=True, exist_ok=True)
        try:
            probe_p.write_text("x", encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*forbidden_dev_artifact"):
                pub_tool.audit_public_dist(pub_dir)
        finally:
            shutil.rmtree(top_p, ignore_errors=True) if top_p.is_dir() else top_p.unlink(missing_ok=True)

    for sym_name, sym_target in (("link_file.txt", pub_dir / "robots.txt"), ("broken_link.txt", pub_dir / "missing_target.txt")):
        sym = pub_dir / sym_name
        sym.symlink_to(sym_target)
        try:
            with pytest.raises(ValueError, match=rf"\[BUILDER-PUB-04\].*forbidden_symlink:{re.escape(sym_name)}"):
                pub_tool.audit_public_dist(pub_dir)
        finally:
            sym.unlink(missing_ok=True)

    probe_cases: Tuple[Tuple[str, bytes, str], ...] = (
        ("leak.parquet", b"PAR1", r"forbidden_extension:leak\.parquet"),
        ("v1_proptech_offer.html", b'<!DOCTYPE html><html lang="en"><body>offer</body></html>', r"forbidden_private_leak:v1_proptech_offer\.html"),
        ("broken_ref.html", b'<!DOCTYPE html><html lang="en"><body><a href="missing_page.html">x</a></body></html>', r"broken_link"),
        ("abs_ref.html", b'<!DOCTYPE html><html lang="en"><body><a href="/datasets/index.html">x</a></body></html>', r"non_relative_link"),
        ("escape_ref.html", b'<!DOCTYPE html><html lang="en"><body><a href="../../../etc/passwd">x</a></body></html>', r"escaped_link"),
        ("bad_crs.txt", b"Projection EPSG:4326\n", r"banned_crs:bad_crs\.txt"),
        ("bad_wgs84.txt", b"Projection WGS84\n", r"banned_crs:bad_wgs84\.txt"),
        ("bad_wgs_84.html", b'<!DOCTYPE html><html lang="en"><body>Legacy WGS 84</body></html>\n', r"banned_crs:bad_wgs_84\.html"),
        ("bad_violet.css", b"body { color: #CC79A7; }\n", r"banned_violet:bad_violet\.css"),
    )
    for fname, payload, err_pat in probe_cases:
        probe = pub_dir / fname
        probe.write_bytes(payload)
        try:
            with pytest.raises(ValueError, match=rf"\[BUILDER-PUB-04\].*{err_pat}"):
                pub_tool.audit_public_dist(pub_dir)
        finally:
            probe.unlink(missing_ok=True)
    assert pub_tool.audit_public_dist(pub_dir)["status"] == "PASS"


def test_BUILDER_PUB_04_audit_only_mode_and_cli(
    public_built_workspace: Tuple[Path, Dict[str, Any], Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """[BUILDER-PUB-04] Verifies audit_only=True and --audit-only run without rsync or dst_dir and fail fast."""
    ws, cfg, pub_dir = public_built_workspace
    missing_dst = ws.parent / "nonexistent_site_out_audit_only"
    assert not missing_dst.exists()
    seen_cmds: List[List[str]] = []

    def forbid_run(cmd: List[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(list(cmd))
        raise AssertionError(f"subprocess.run must not be called in audit_only mode: {cmd}")

    monkeypatch.setattr(subprocess, "run", forbid_run)
    pub_tool = PublishPublicTool(root_dir=ws, config=cfg)

    r_audit = pub_tool.execute(audit_only=True, dst_override=missing_dst.as_posix())
    out_audit = capsys.readouterr().out
    assert r_audit["apply"] == 0 and r_audit["audit_only"] is True and r_audit["mode"] == "AUDIT_ONLY"
    assert r_audit["dst_dir"] is None and r_audit["rsync_cmd"] == [] and r_audit["audit"]["status"] == "PASS"
    assert "\033[1;36m" in out_audit and "\033[1;32m" in out_audit and "PASS" in out_audit and seen_cmds == []

    rc = publish_public_main(["--audit-only", "--root-dir", ws.as_posix(), "--dst-dir", missing_dst.as_posix()])
    out_cli = capsys.readouterr().out
    assert rc == 0 and "PASS" in out_cli and "\033[1;36m" in out_cli and "\033[1;32m" in out_cli and seen_cmds == []

    with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\]"):
        pub_tool.execute(apply=True, audit_only=True, dst_override=missing_dst.as_posix())
    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-PUB-04\]"):
        pub_tool.execute(audit_only=True, src_override=(ws / "missing_public_src").as_posix(), dst_override=missing_dst.as_posix())

    contaminated = pub_dir / "leak_probe.txt"
    contaminated.write_text("Leaked PRIVATE_OFFER pricing tier\n", encoding="utf-8")
    try:
        with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*forbidden_private_offer_content:leak_probe\.txt"):
            pub_tool.execute(audit_only=True, src_override=pub_dir.as_posix(), dst_override=missing_dst.as_posix())
    finally:
        contaminated.unlink(missing_ok=True)
    assert seen_cmds == [] and pub_tool.audit_public_dist(pub_dir)["status"] == "PASS"


def test_BUILDER_PUB_04_content_scan_all_extensions_and_no_false_positives(
    public_built_workspace: Tuple[Path, Dict[str, Any], Path],
) -> None:
    """[BUILDER-PUB-04] Verifies text content leak scan across all 12 extensions and zero false positive on public copy."""
    ws, cfg, pub_dir = public_built_workspace
    pub_tool = PublishPublicTool(root_dir=ws, config=cfg)

    assert "Private vertical cuts available on request" in (pub_dir / "index.html").read_text(encoding="utf-8")
    assert pub_tool.audit_public_dist(pub_dir)["status"] == "PASS"

    benign_prose = pub_dir / "prose_check.txt"
    benign_prose.write_text("Public regional note covering Asia and Asian trade corridors. Pre-signed AWS S3 delivery via HTTPS.\n", encoding="utf-8")
    try:
        assert pub_tool.audit_public_dist(pub_dir)["status"] == "PASS"
    finally:
        benign_prose.unlink(missing_ok=True)

    syn_akia, syn_asia = "AKIA" + "0123456789AB", "ASIA" + "9876543210CD"
    cases: Tuple[Tuple[str, str, str], ...] = (
        ("scan_probe.html", '<!DOCTYPE html><html lang="en"><body>PRIVATE_OFFER</body></html>', "forbidden_private_offer_content"),
        ("scan_probe.md", "# Draft\nSKU V1_PROPTECH_TIER1\n", "forbidden_vertical_sku_content"),
        ("scan_probe.txt", "Route V2_RETAIL\n", "forbidden_vertical_sku_content"),
        ("scan_probe.svg", "<svg><title>V3_MOBILITY</title></svg>", "forbidden_vertical_sku_content"),
        ("scan_probe.css", "/* V4_INSURANCE internal theme */\nbody {}\n", "forbidden_vertical_sku_content"),
        ("scan_probe.js", "const sku = 'V5_INDUSTRY_LOGISTICS';\n", "forbidden_vertical_sku_content"),
        ("scan_probe.xml", "<note>V5_LOGISTICS</note>", "forbidden_vertical_sku_content"),
        ("scan_v6.txt", "V6_CROSSBORDER cut\n", "forbidden_vertical_sku_content"),
        ("scan_akia.js", f"const k = '{syn_akia}';\n", "forbidden_aws_key_content"),
        ("scan_asia.xml", f"<token>{syn_asia}</token>", "forbidden_aws_key_content"),
        ("scan_s3_uri.md", "Mirror: s3://geo-etl-commercial-eu-west-1/drop/\n", "forbidden_legacy_s3_content"),
        ("scan_region.css", "/* eu-west-1 endpoint */\n", "forbidden_legacy_s3_content"),
        ("scan_aws_cli_sync.md", "Run: aws s3 sync ./out s3://drop-bucket/\n", "forbidden_aws_cli_content"),
        ("scan_aws_cli_cp.txt", "Command: AWS S3 cp payload.bin s3://drop-bucket/\n", "forbidden_aws_cli_content"),
        ("scan_aws_cli_sts.js", "// aws sts get-caller-identity\n", "forbidden_aws_cli_content"),
        ("scan_badge.css", ".badge-private { color: #F59E0B; }\n", "forbidden_private_badge_css"),
        ("scan_host.json", '{"p": "/home/alice/secret"}\n', "forbidden_host_path_content"),
        ("scan_host.csv", "col\n/Users/bob/export\n", "forbidden_host_path_content"),
        ("scan_host.geojson", '{"note": "/datadisk/vol/data"}\n', "forbidden_host_path_content"),
        ("scan_host.yaml", "out: /site_out/index.html\n", "forbidden_host_path_content"),
        ("scan_win.yml", "win: C:\\secret\\file\n", "forbidden_host_path_content"),
        ("scan_aws_cred.json", '{"f": ".aws/credentials"}\n', "forbidden_aws_secret_content"),
        ("scan_aws_cfg.yaml", "cfg: .aws/config\n", "forbidden_aws_secret_content"),
        ("scan_aws_csv.csv", "file\naccessKeys.csv\n", "forbidden_aws_secret_content"),
        ("scan_aws_sec.yml", "k: aws_secret_access_key\n", "forbidden_aws_secret_content"),
        ("scan_aws_tok.geojson", '{"k": "aws_session_token"}\n', "forbidden_aws_secret_content"),
    )
    for fname, payload, expected_code in cases:
        probe = pub_dir / fname
        probe.write_text(payload, encoding="utf-8")
        try:
            with pytest.raises(ValueError, match=rf"\[BUILDER-PUB-04\].*{expected_code}:{re.escape(fname)}"):
                pub_tool.audit_public_dist(pub_dir)
        finally:
            probe.unlink(missing_ok=True)
    assert pub_tool.audit_public_dist(pub_dir)["status"] == "PASS"


def test_BUILDER_PUB_04_stdlib_jpeg_logo_guard(
    public_built_workspace: Tuple[Path, Dict[str, Any], Path],
) -> None:
    """[BUILDER-PUB-04] Verifies stdlib SOF0/SOF1/SOF2 JPEG logo parser and Fail-Fast size, resolution, ratio, and corruption guards."""
    ws, cfg, pub_dir = public_built_workspace
    pub_tool = PublishPublicTool(root_dir=ws, config=cfg)

    for sof_marker in (0xC0, 0xC1, 0xC2):
        assert parse_jpeg_dimensions(build_synthetic_jpeg(720, 200, sof_marker=sof_marker)) == (720, 200)
    assert audit_public_logo(ws / "missing_logo_root") == [f"missing_logo:{LOGO_REL_PATH}"]
    for bad_stream in (b"\xff\xd8\xff\xfe\x00\x04OK\xff\xd9", b"\xff\xd8\xff\xc2\x00\x05", b"\x89PNG\r\n\x1a\nFAKEPNG"):
        with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\]"):
            parse_jpeg_dimensions(bad_stream, "probe.jpeg")

    logo_path = pub_dir / LOGO_REL_PATH
    orig_logo = logo_path.read_bytes()
    try:
        for sof_marker in (0xC0, 0xC2):
            logo_path.write_bytes(build_synthetic_jpeg(720, 200, sof_marker=sof_marker))
            assert pub_tool.audit_public_dist(pub_dir)["status"] == "PASS"
        neg_cases: Tuple[Tuple[bytes, str], ...] = (
            (build_synthetic_jpeg(720, 200, sof_marker=0xC2, min_bytes=100_001), r"oversized_logo"),
            (build_synthetic_jpeg(180, 50, sof_marker=0xC2), r"undersized_logo_dimensions"),
            (build_synthetic_jpeg(359, 100, sof_marker=0xC0), r"undersized_logo_dimensions"),
            (build_synthetic_jpeg(360, 99, sof_marker=0xC1), r"undersized_logo_dimensions"),
            (build_synthetic_jpeg(400, 200, sof_marker=0xC0), r"invalid_logo_aspect_ratio"),
            (build_synthetic_jpeg(800, 150, sof_marker=0xC2), r"invalid_logo_aspect_ratio"),
            (b"\x89PNG\r\n\x1a\nFAKEPNG", r"invalid_logo_jpeg"),
            (b"\xff\xd8\xff\xc2\x00\x05", r"invalid_logo_jpeg"),
        )
        for bad_payload, err_pat in neg_cases:
            logo_path.write_bytes(bad_payload)
            with pytest.raises(ValueError, match=rf"\[BUILDER-PUB-04\].*{err_pat}"):
                pub_tool.audit_public_dist(pub_dir)
    finally:
        logo_path.write_bytes(orig_logo)
    assert pub_tool.audit_public_dist(pub_dir)["status"] == "PASS"
