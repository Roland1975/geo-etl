# tests/ip_guard_probes.py
"""[BUILDER-PUB-04] [BUILDER-BUILD-03] Data-only probe tables for public and Datarade IP guards."""

from typing import Tuple

SYN_AKIA: str = "AKIA" + "0123456789AB"
SYN_ASIA: str = "ASIA" + "9876543210CD"
SYN_PEM_PK: str = "-----BEGIN " + "PRIVATE KEY-----\nMIIE_SYNTHETIC_KEY_DATA\n"
SYN_PEM_RSA: str = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIE_SYNTHETIC_RSA_DATA\n"
LEGIT_EULA_S3_URI: str = "s3://isfyou-geo-etl-commercial-eu-central-1"

PUBLIC_FORBIDDEN_DEV_ARTIFACTS: Tuple[str, ...] = (
    ".vscode/settings.json", ".git/HEAD", ".aws/config", "AGENTS.md", "meta_prompt.yaml",
    "agent_harness_contract.yaml", "mypy.ini", "pytest.ini", "datarade_editorial_manifest.json",
    "s3_upload_manifest.json", "ssot_manifest.json", "common_manifest.json", "release.json",
)

PUBLIC_FILE_AND_LINK_PROBES: Tuple[Tuple[str, bytes, str], ...] = (
    ("leak.parquet", b"PAR1", r"forbidden_extension:leak\.parquet"),
    ("v1_proptech_offer.html", b'<!DOCTYPE html><html lang="en"><body>offer</body></html>', r"forbidden_private_leak:v1_proptech_offer\.html"),
    ("broken_ref.html", b'<!DOCTYPE html><html lang="en"><body><a href="missing_page.html">x</a></body></html>', r"broken_link"),
    ("abs_ref.html", b'<!DOCTYPE html><html lang="en"><body><a href="/datasets/index.html">x</a></body></html>', r"non_relative_link"),
    ("escape_ref.html", b'<!DOCTYPE html><html lang="en"><body><a href="../../../etc/passwd">x</a></body></html>', r"escaped_link"),
    ("broken_sq_href.html", b"<!DOCTYPE html><html lang='en'><body><a href='missing_sq.html'>x</a></body></html>", r"broken_link:broken_sq_href\.html->missing_sq\.html"),
    ("broken_sq_src.html", b"<!DOCTYPE html><html lang='en'><body><img src='assets/img/missing_sq.jpeg' alt='x'></body></html>", r"broken_link:broken_sq_src\.html->assets/img/missing_sq\.jpeg"),
    ("abs_sq_href.html", b"<!DOCTYPE html><html lang='en'><body><a href='/datasets/index.html'>x</a></body></html>", r"non_relative_link:abs_sq_href\.html->/datasets/index\.html"),
    ("abs_sq_src.html", b"<!DOCTYPE html><html lang='en'><body><img src='/assets/img/logo.jpeg' alt='x'></body></html>", r"non_relative_link:abs_sq_src\.html->/assets/img/logo\.jpeg"),
    ("escape_sq_href.html", b"<!DOCTYPE html><html lang='en'><body><a href='../../../etc/passwd'>x</a></body></html>", r"escaped_link:escape_sq_href\.html->\.\./\.\./\.\./etc/passwd"),
    ("escape_sq_src.html", b"<!DOCTYPE html><html lang='en'><body><img src='../../../etc/passwd' alt='x'></body></html>", r"escaped_link:escape_sq_src\.html->\.\./\.\./\.\./etc/passwd"),
    ("root_accessKeys.csv", b"col\nneutral_value\n", r"forbidden_secret_filename:root_accessKeys\.csv"),
    ("prod_credentials.csv", b"col\nneutral_value\n", r"forbidden_secret_filename:prod_credentials\.csv"),
    ("bad_crs.txt", b"Projection EPSG:4326\n", r"banned_crs:bad_crs\.txt"),
    ("bad_wgs84.txt", b"Projection WGS84\n", r"banned_crs:bad_wgs84\.txt"),
    ("bad_wgs_84.html", b'<!DOCTYPE html><html lang="en"><body>Legacy WGS 84</body></html>\n', r"banned_crs:bad_wgs_84\.html"),
    ("bad_violet.css", b"body { color: #CC79A7; }\n", r"banned_violet:bad_violet\.css"),
)

PUBLIC_BENIGN_PROBES: Tuple[Tuple[str, str], ...] = (
    ("prose_check.txt", "Public regional note covering Asia and Asian trade corridors. Pre-signed AWS S3 delivery via HTTPS.\n"),
    (
        "valid_sq_links.html",
        "<!DOCTYPE html><html lang='en'><body>"
        "<a href='index.html'>Home</a>"
        "<img src='assets/img/logo.jpeg' alt='logo'>"
        "<div data-href='missing.html' data-src='missing.png'></div>"
        "<a href='https://isfyou.com/'>Site</a>"
        "<a href='https://isfyou.com/app/overview'>Overview</a>"
        "</body></html>\n",
    ),
    ("eula_s3_ok.md", f"Authorized delivery bucket: {LEGIT_EULA_S3_URI}\nDocs: https://isfyou.com/app/overview\n"),
)

PUBLIC_CONTENT_LEAK_PROBES: Tuple[Tuple[str, str, str], ...] = (
    ("scan_probe.html", '<!DOCTYPE html><html lang="en"><body>PRIVATE_OFFER</body></html>', "forbidden_private_offer_content"),
    ("scan_probe.md", "# Draft\nSKU V1_PROPTECH_TIER1\n", "forbidden_vertical_sku_content"),
    ("scan_probe.txt", "Route V2_RETAIL\n", "forbidden_vertical_sku_content"),
    ("scan_probe.svg", "<svg><title>V3_MOBILITY</title></svg>", "forbidden_vertical_sku_content"),
    ("scan_probe.css", "/* V4_INSURANCE internal theme */\nbody {}\n", "forbidden_vertical_sku_content"),
    ("scan_probe.js", "const sku = 'V5_INDUSTRY_LOGISTICS';\n", "forbidden_vertical_sku_content"),
    ("scan_probe.xml", "<note>V5_LOGISTICS</note>", "forbidden_vertical_sku_content"),
    ("scan_v6.txt", "V6_CROSSBORDER cut\n", "forbidden_vertical_sku_content"),
    ("scan_akia.js", f"const k = '{SYN_AKIA}';\n", "forbidden_aws_key_content"),
    ("scan_asia.xml", f"<token>{SYN_ASIA}</token>", "forbidden_aws_key_content"),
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
    ("scan_pem_pk.txt", SYN_PEM_PK, "forbidden_pem_key_content"),
    ("scan_pem_rsa.md", SYN_PEM_RSA, "forbidden_pem_key_content"),
    ("scan_app_path.txt", "Module: /app/core/portal_guards.py\n", "forbidden_container_path_content"),
    ("scan_sock_path.yaml", "socket: /var/run/docker.sock\n", "forbidden_container_path_content"),
)

DATARADE_AUDIT_REJECT_PROBES: Tuple[Tuple[str, bytes, str], ...] = (
    ("leak.parquet", b"PAR1", r"Forbidden Parquet"),
    ("leak.geoparquet", b"PAR1", r"Forbidden Parquet"),
    ("catalog/leak.gpkg", b"SQLite format 3", r"Forbidden extension"),
    ("catalog/leak.gz", b"\x1f\x8b\x08\x00", r"Forbidden extension"),
    ("catalog/leak.db", b"SQLite format 3", r"Forbidden extension"),
    ("catalog/leak.sqlite", b"SQLite format 3", r"Forbidden extension"),
    ("legal/leak.pem", b"cert", r"Forbidden extension"),
    ("legal/leak.key", b"key", r"Forbidden extension"),
    (".vscode/settings.json", b"{}", r"\.vscode"),
    (".git/HEAD", b"ref: refs/heads/main\n", r"\.git"),
    (".aws/config", b"[default]\n", r"\.aws"),
    ("AGENTS.md", b"# rules\n", r"AGENTS\.md"),
    ("portal_build.ini", b"[paths]\n", r"portal_build\.ini"),
    ("Dockerfile", b"FROM python:3.12\n", r"Dockerfile"),
    ("ssot_manifest.json", b"{}", r"ssot_manifest\.json"),
    ("common_manifest.json", b"{}", r"common_manifest\.json"),
    ("release.json", b"{}", r"release\.json"),
    ("s3_upload_manifest.json", b"{}", r"s3_upload_manifest"),
    ("private/hidden.md", b"# Secret\n", r"Forbidden private path"),
    ("listings/v1_proptech_sheet.md", b"# Clean\n", r"Forbidden private path"),
    ("listings/v2_retail_sheet.md", b"# Clean\n", r"Forbidden private path"),
    ("listings/v3_mobility_sheet.md", b"# Clean\n", r"Forbidden private path"),
    ("listings/v4_insurance_sheet.md", b"# Clean\n", r"Forbidden private path"),
    ("listings/v5_logistics_sheet.md", b"# Clean\n", r"Forbidden private path"),
    ("listings/v6_crossborder_sheet.md", b"# Clean\n", r"Forbidden private path"),
    ("catalog/user_accessKeys.csv", b"col\nneutral\n", r"Forbidden secret CSV filename"),
    ("catalog/export_credentials.csv", b"col\nneutral\n", r"Forbidden secret CSV filename"),
    ("listings/bad1.md", b"Offer mode: PRIVATE_OFFER\n", r"PRIVATE_OFFER"),
    ("listings/bad2.md", b"SKU: V1_PROPTECH_RESIDENTIAL\n", r"vertical SKU"),
    ("listings/bad3.md", ("Run: " + "aws" + " s3 sync data/ s3://bucket\n").encode("utf-8"), r"S3 CLI"),
    ("listings/bad4.md", b"Legacy region: eu-west-1\n", r"eu-west-1"),
    ("listings/bad5.md", f"Key: {SYN_AKIA}\n".encode("utf-8"), r"AWS key prefix"),
    ("listings/bad6.md", b"Legacy CRS: WGS84\n", r"Banned legacy CRS"),
    ("listings/bad7.md", b"Legacy CRS: WGS 84\n", r"Banned legacy CRS"),
    ("samples/style.css", b".badge-private { color: #F59E0B; }\n", r"private badge CSS"),
    ("listings/bad8.md", b"Host path: /home/alice/repo\n", r"host filesystem path"),
    ("listings/bad9.md", b"Creds: .aws/credentials\n", r"AWS credentials"),
    ("listings/bad_pem.md", SYN_PEM_PK.encode("utf-8"), r"PEM private key header"),
    ("listings/bad_pem_rsa.txt", SYN_PEM_RSA.encode("utf-8"), r"PEM private key header"),
    ("listings/bad_app.md", b"Path: /app/core/portal_guards.py\n", r"container internal path"),
    ("listings/bad_sock.md", b"Socket: /var/run/docker.sock\n", r"container internal path"),
    ("catalog/bad_scan.xml", b"<doc>PRIVATE_OFFER</doc>\n", r"PRIVATE_OFFER"),
    ("catalog/bad_scan.yaml", b"sku: V2_RETAIL\n", r"vertical SKU"),
    ("catalog/bad_scan.yml", b"path: /app/config/settings.py\n", r"container internal path"),
)
