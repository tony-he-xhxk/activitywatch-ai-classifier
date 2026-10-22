#!/usr/bin/env python3
"""Build helpers for fully self-contained dashboard HTML files."""
import json
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
VENDOR_DIR = SCRIPT_DIR / "vendor"

INLINE_ASSETS = (
    (
        "<!-- INLINE_CHART_JS -->",
        VENDOR_DIR / "chart.umd.js",
        "Chart.js v4.4.0",
    ),
    (
        "<!-- INLINE_HTML2CANVAS_JS -->",
        VENDOR_DIR / "html2canvas.min.js",
        "html2canvas 1.4.1",
    ),
)


def json_for_inline_script(value):
    """Serialize JSON without allowing embedded data to close the script tag."""
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _load_inline_asset(path, expected_banner):
    if not path.is_file():
        raise FileNotFoundError(f"缺少本地看板依赖: {path}")
    source = path.read_text(encoding="utf-8")
    if expected_banner not in source:
        raise ValueError(f"本地依赖版本不匹配: {path.name}，预期包含 {expected_banner!r}")
    if "</script" in source.lower():
        raise ValueError(f"本地依赖包含不能安全内联的 </script 文本: {path.name}")
    return source


def inline_dashboard_assets(html):
    """Replace template markers with pinned local JavaScript dependencies."""
    for marker, path, expected_banner in INLINE_ASSETS:
        if html.count(marker) != 1:
            raise ValueError(f"模板中必须有且仅有一个占位符: {marker}")
        source = _load_inline_asset(path, expected_banner)
        html = html.replace(marker, f"<script>\n{source}\n</script>", 1)
    return html
