# tests/test_BUILDER_PUB_04_publish_and_ip_guard.py

from pathlib import Path
import shutil
import subprocess
from typing import List
import pytest

from config.settings import load_config
from core.logic_build_portal import PortalBuilderProcessor
from tools.publish_public import PublishPublicTool, main as publish_public_main


def test_BUILDER_PUB_04_publish_dry_run_apply_and_cli(
    builder_workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """[BUILDER-PUB-04] Verifies colored apply=0 dry-run vs apply=1 live rsync, CLI default dry-run, and missing dst."""
    cfg = load_config(builder_workspace)
    PortalBuilderProcessor(root_dir=builder_workspace, config=cfg).run_build(target="public")
    dst_dir = builder_workspace.parent / "isfyou_site_out"

    seen_cmds: List[List[str]] = []

    def fake_run(
        cmd: List[str],
        capture_output: bool = True,
        text: bool = True,
        check: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="mock rsync ok\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    pub_tool = PublishPublicTool(root_dir=builder_workspace, config=cfg)

    r_dry = pub_tool.execute(apply=False, dst_override=dst_dir.as_posix())
    out_dry = capsys.readouterr().out
    assert r_dry["apply"] == 0
    assert r_dry["mode"] == "DRY_RUN"
    assert "apply=0" in out_dry and "\033[1;33m" in out_dry
    assert "--dry-run" in seen_cmds[-1]
    assert "--delete" in seen_cmds[-1]
    assert "--exclude=.git" in seen_cmds[-1]

    r_live = pub_tool.execute(apply=True, dst_override=dst_dir.as_posix())
    out_live = capsys.readouterr().out
    assert r_live["apply"] == 1
    assert r_live["mode"] == "APPLY"
    assert "apply=1" in out_live and "\033[1;32m" in out_live
    assert "--dry-run" not in seen_cmds[-1]
    assert "--delete" in seen_cmds[-1]
    assert "--exclude=.git" in seen_cmds[-1]

    rc = publish_public_main(["--root-dir", builder_workspace.as_posix(), "--dst-dir", dst_dir.as_posix()])
    out_cli = capsys.readouterr().out
    assert rc == 0
    assert "apply=0" in out_cli and "\033[1;33m" in out_cli
    assert "--dry-run" in seen_cmds[-1]
    assert "--exclude=.git" in seen_cmds[-1]

    missing_dst = builder_workspace.parent / "nonexistent_site_out"
    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-PUB-04\]"):
        pub_tool.execute(apply=False, dst_override=missing_dst.as_posix())


def test_BUILDER_PUB_04_audit_public_dist_ip_and_link_guards(builder_workspace: Path) -> None:
    """[BUILDER-PUB-04] Verifies audit_public_dist rejects Parquet, dev artifacts, leaks, bad links, CRS, and violets."""
    cfg = load_config(builder_workspace)
    res = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg).run_build(target="public")
    pub_dir = Path(res["public"]["public_dist_dir"])
    pub_tool = PublishPublicTool(root_dir=builder_workspace, config=cfg)

    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-PUB-04\]"):
        pub_tool.audit_public_dist(builder_workspace / "missing_public_dist")

    parquet_f = pub_dir / "leak.parquet"
    parquet_f.write_bytes(b"PAR1")
    with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*forbidden_extension:leak\.parquet"):
        pub_tool.audit_public_dist(pub_dir)
    parquet_f.unlink()

    vscode_dir = pub_dir / ".vscode"
    vscode_dir.mkdir()
    (vscode_dir / "settings.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*forbidden_dev_artifact"):
        pub_tool.audit_public_dist(pub_dir)
    shutil.rmtree(vscode_dir)

    leak_html = pub_dir / "v1_proptech_offer.html"
    leak_html.write_text('<!DOCTYPE html><html lang="en"><body>offer</body></html>', encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*forbidden_private_leak:v1_proptech_offer\.html"):
        pub_tool.audit_public_dist(pub_dir)
    leak_html.unlink()

    broken_html = pub_dir / "broken_ref.html"
    broken_html.write_text('<!DOCTYPE html><html lang="en"><body><a href="missing_page.html">x</a></body></html>', encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*broken_link"):
        pub_tool.audit_public_dist(pub_dir)
    broken_html.unlink()

    abs_html = pub_dir / "abs_ref.html"
    abs_html.write_text('<!DOCTYPE html><html lang="en"><body><a href="/datasets/index.html">x</a></body></html>', encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*non_relative_link"):
        pub_tool.audit_public_dist(pub_dir)
    abs_html.unlink()

    esc_html = pub_dir / "escape_ref.html"
    esc_html.write_text('<!DOCTYPE html><html lang="en"><body><a href="../../../etc/passwd">x</a></body></html>', encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*escaped_link"):
        pub_tool.audit_public_dist(pub_dir)
    esc_html.unlink()

    crs_txt = pub_dir / "bad_crs.txt"
    crs_txt.write_text("Projection EPSG:4326\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*banned_crs"):
        pub_tool.audit_public_dist(pub_dir)
    crs_txt.unlink()

    violet_css = pub_dir / "bad_violet.css"
    violet_css.write_text("body { color: #CC79A7; }\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*banned_violet"):
        pub_tool.audit_public_dist(pub_dir)
    violet_css.unlink()

    assert pub_tool.audit_public_dist(pub_dir)["status"] == "PASS"
