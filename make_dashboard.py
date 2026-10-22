#!/usr/bin/env python3
"""生成自包含看板 HTML（数据与依赖内嵌，无需服务器或网络，双击即开）"""
import json
import sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
from urllib.request import urlopen
from urllib.error import URLError, HTTPError

from dashboard_builder import inline_dashboard_assets, json_for_inline_script

SCRIPT_DIR = Path(__file__).parent


def _http_get(url, timeout=10):
    """用标准库发 GET 请求，返回解码后的文本"""
    with urlopen(url, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _load_config():
    """从 config.json 读取 AW 连接参数"""
    config_path = SCRIPT_DIR / "config.json"
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        host = cfg.get("aw_host", "127.0.0.1")
        port = cfg.get("aw_port", 5600)
        # 构造分类 bucket 完整名（可能不含后缀，启动时自动解析）
        bucket_raw = cfg.get("classification_bucket", "ai-classification")
        # 先试原样，再试从已有 bucket 匹配
        return host, port, bucket_raw
    return "127.0.0.1", 5600, "ai-classification"


def _resolve_bucket(host, port, bucket_raw):
    """自动解析 bucket 完整名（补主机后缀）"""
    try:
        resp_data = json.loads(_http_get(f"http://{host}:{port}/api/0/buckets/", timeout=5))
        buckets = resp_data
        # 直接匹配
        if bucket_raw in buckets:
            return bucket_raw
        # 前缀匹配（如 ai-classification -> ai-classification_*）
        for bid in buckets:
            if bid.startswith(bucket_raw + "_"):
                return bid
        # 没找到，自动检测后缀
        for bid in buckets:
            if "_" in bid and bid.startswith("aw-"):
                suffix = bid.rsplit("_", 1)[-1]
                return f"{bucket_raw}_{suffix}"
    except Exception:
        pass
    return bucket_raw


_host, _port, _bucket_raw = _load_config()
_bucket = _resolve_bucket(_host, _port, _bucket_raw)
# 只拉最近 7 天(看板最多显示 7 天),避免历史数据堆积导致 limit 截断丢最新数据
# 注意: AW API 只接受 Z 结尾的 UTC 时间格式,带 +00:00 偏移会返回 500
_END = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
_START = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
AW_API = (
    f"http://{_host}:{_port}/api/0/buckets/{_bucket}/events"
    f"?limit=100000&start={_START}&end={_END}"
)

# HTML 模板（__DATA_PLACEHOLDER__ 会被替换为 JSON 数据）
def _load_template():
    """从 template.html 加载 HTML 模板"""
    template_path = SCRIPT_DIR / "template.html"
    if template_path.exists():
        return template_path.read_text(encoding="utf-8")
    raise FileNotFoundError("缺少 template.html 模板文件")


def main():
    print("从 ActivityWatch 拉取分类数据...")
    try:
        resp_data = json.loads(_http_get(AW_API, timeout=10))
        events = resp_data
        print(f"   获取 {len(events)} 条分类数据")
    except HTTPError as he:
        if he.code == 404:
            print(f"    HTTP 404: 分类数据 bucket 不存在: {_bucket}")
            print("    请先运行 ai_classifier.py 生成分类数据。")
        else:
            print(f"    HTTP {he.code}: AW 服务端错误, 响应: {he.read().decode('utf-8', errors='replace')[:200]}")
        sys.exit(1)
    except URLError:
        print(f"    无法连接 ActivityWatch ({_host}:{_port})")
        print("    请确保 ActivityWatch 已启动，然后先运行 ai_classifier.py 再试。")
        sys.exit(1)
    except Exception as e:
        print(f"    拉取失败: {e}")
        sys.exit(1)

    data_json = json_for_inline_script(events)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 从 config 读取类别颜色
    cfg = json.loads((SCRIPT_DIR / "config.json").read_text(encoding="utf-8"))
    cat_colors_json = json_for_inline_script(cfg.get("category_colors", {}))

    html = _load_template()
    html = html.replace("__DATA_JSON__", data_json)
    html = html.replace("__GENERATED_AT__", generated_at)
    html = html.replace("__CAT_COLORS__", cat_colors_json)
    html = inline_dashboard_assets(html)

    output_path = SCRIPT_DIR / "dashboard.html"
    output_path.write_text(html, encoding="utf-8")
    print(f"   看板已生成: {output_path}")
    print(f"   双击打开即可查看，无需服务器。")


if __name__ == "__main__":
    main()
