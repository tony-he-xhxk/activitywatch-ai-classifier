#!/usr/bin/env python3
"""
ActivityWatch AI 智能分类器
从 aw-server 读取窗口事件,调用 AI API 智能分类,写回分类结果. 

用法:
    python ai_classifier.py                    # 单次运行(分类最近 N 小时)
    python ai_classifier.py --hours 24         # 指定回溯时间
    python ai_classifier.py --dry-run          # 仅预览,不写入
"""

import json
import sys
import re
from datetime import datetime, timezone, timedelta
from collections import defaultdict
from pathlib import Path

import requests
from aw_client import ActivityWatchClient
from aw_core.models import Event

# ---------- 配置加载 ----------

SCRIPT_DIR = Path(__file__).parent
CONFIG_PATH = SCRIPT_DIR / "config.json"
STATE_PATH = SCRIPT_DIR / ".last_run.json"
RULES_PATH = SCRIPT_DIR / "hot-rule.txt"


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_state():
    if STATE_PATH.exists():
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


# ---------- 热规则(hot-rule.txt) ----------

def load_rules():
    """
    加载 hot-rule.txt 中的分类修正规则. 
    返回 (enabled_rules, disabled_rules, conflicts)
      - enabled_rules: list of str (生效规则的自然语言文本)
      - disabled_rules: list of str (已禁用的规则)
      - conflicts: list of str (冲突警告信息)
    """
    enabled = []
    disabled = []
    warnings = []

    if not RULES_PATH.exists():
        return enabled, disabled, warnings

    raw_text = RULES_PATH.read_text(encoding="utf-8")
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            disabled.append(line[1:].strip())
        else:
            enabled.append(line)

    # 冲突检测: 提取每条规则的关键词,检查同一关键词指向不同类别
    conflicts = _detect_conflicts(enabled)
    warnings.extend(conflicts)

    if warnings:
        print(f"  [!]  hot-rule.txt 规则冲突警告:")
        for w in warnings:
            print(f"     {w}")

    return enabled, disabled, warnings


def _detect_conflicts(rules: list) -> list:
    """检测规则冲突: 同一触发场景对应多条规则"""
    conflicts = []
    # 提取每条规则的触发关键词和分类目标
    parsed = []
    for rule in rules:
        # 尝试提取 "应分类为" / "优先归为" 后面的类别名
        cat_match = re.search(
            r'(?:分类为|归为|归类为)\s*["\u201c]?([^"\u201d\s,,]+)["\u201d]?',
            rule
        )
        target_cat = cat_match.group(1) if cat_match else "?"

        # 提取引号中的关键词作为触发条件指纹
        triggers = re.findall(r'["\u201c]([^"\u201d]+)["\u201d]', rule)
        if not triggers:
            triggers = [rule[:40]]

        parsed.append((rule, triggers, target_cat))

    # 两两比较
    for i in range(len(parsed)):
        for j in range(i + 1, len(parsed)):
            ri, ti, ci = parsed[i]
            rj, tj, cj = parsed[j]
            # 检查是否有公共触发关键词但指向不同类别
            common = set(ti) & set(tj)
            if common and ci != cj:
                conflicts.append(
                    f"关键词 {common} 同时指向「{ci}」和「{cj}」"
                )

    return conflicts


def build_rules_prompt(enabled_rules: list) -> str:
    """将生效规则构建为追加到 API prompt 的文本"""
    if not enabled_rules:
        return ""

    lines = ["\n【用户自定义修正规则 —— 必须遵守,优先级高于默认分类】"]
    for i, rule in enumerate(enabled_rules, 1):
        lines.append(f"{i}. {rule}")
    lines.append("请严格按照以上规则修正分类结果. ")
    return "\n".join(lines)


# ---------- ActivityWatch 数据读取 ----------

def connect_aw(config):
    """连接 ActivityWatch server"""
    return ActivityWatchClient(
        "ai-classifier",
        host=config["aw_host"],
        port=config["aw_port"],
    )


def get_window_bucket_name(client):
    """找到当前主机的 window watcher bucket"""
    buckets = client.get_buckets()
    for bid, info in buckets.items():
        if info["type"] == "currentwindow":
            return bid
    raise RuntimeError("未找到 currentwindow 类型的 bucket,ActivityWatch 的窗口监视器是否在运行？")


def fetch_events(client, bucket_id, since: datetime, until: datetime):
    """获取指定时间范围内的窗口事件"""
    events = client.get_events(
        bucket_id,
        start=since,
        end=until,
        limit=-1,  # 不限数量
    )
    return events


# ---------- 事件预处理 ----------

# 浏览器进程名集合（用于识别浏览器窗口）—— 优先从 config 读取
def _get_browser_apps(config):
    return set(config.get("browser_apps") or _DEFAULT_BROWSER_APPS)

def _get_known_apps(config):
    return config.get("known_apps") or _DEFAULT_KNOWN_APPS

def _get_service_patterns(config):
    path = SCRIPT_DIR / "site-patterns.json"
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return _DEFAULT_SERVICE_PATTERNS

_DEFAULT_BROWSER_APPS = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe",
    "opera.exe", "chromium.exe", "360chrome.exe", "sogouexplorer.exe",
}
_DEFAULT_KNOWN_APPS = {
    "WorkBuddy.exe": "AI对话",
    "Code.exe": "编程开发", "Terminal.exe": "编程开发",
    "explorer.exe": "系统工具", "vmware.exe": "虚拟机/远程",
    "QQ.exe": "通讯社交", "Weixin.exe": "通讯社交",
}
_DEFAULT_SERVICE_PATTERNS = [
    ("DeepSeek", "AI对话-DeepSeek"), ("ChatGPT", "AI对话-ChatGPT"),
    ("GitHub", "技术社区-GitHub"), ("B站", "视频-B站"),
]


def simplify_title(title: str) -> str:
    """简化窗口标题,去除噪声字符但保留语义"""
    title = " ".join(title.split())
    if len(title) > 120:
        title = title[:120] + "..."
    return title


def extract_browser_site(title: str, config: dict = None) -> str:
    """
    从浏览器窗口标题中提取访问的服务/站点名. 
    返回格式: "服务类型-站点名",无法识别时返回空字符串. 
    """
    title_stripped = title.strip()

    # 空白页/新标签页: 直接返回空,不做任何匹配
    blank_prefixes = ("新标签页", "New Tab", "New tab", "new tab",
                      "about:blank", "空白页", "Incognito", "无痕")
    for prefix in blank_prefixes:
        if title_stripped.startswith(prefix):
            return ""

    # 1. 按 SERVICE_PATTERNS 匹配关键词
    patterns = _get_service_patterns(config) if config else _DEFAULT_SERVICE_PATTERNS
    for keyword, label in patterns:
        if keyword.lower() in title.lower():
            return label

    # 2. 尝试从 " - X - Browser" 格式中提取倒数第二段
    parts = title.split(" - ")
    if len(parts) >= 2:
        last = parts[-1]
        if any(b in last.lower() for b in ["chrome", "edge", "firefox", "brave", "opera"]):
            if len(parts) >= 3:
                return parts[-2].strip()

    # 3. 尝试从 "  X  " (GitHub 等使用) 格式提取
    if "  " in title:
        dot_parts = title.split("  ")
        for part in dot_parts[1:]:
            part = part.strip()
            if "/" in part and len(part) < 60:
                return "技术社区-GitHub"

    # 4. 兜底: 标题中包含 repo 路径格式 (owner/repo)
    if "/" in title:
        repo_pattern = re.search(r'([a-zA-Z0-9_-]+/[a-zA-Z0-9._-]+)', title)
        if repo_pattern:
            return "技术社区-GitHub"

    return ""


def group_events(events, min_duration: float = 5.0, config: dict = None):
    """
    将事件按 (app, simplified_title) 分组聚合. 
    对浏览器事件会额外提取站点名,用于更精细的分类. 
    """
    groups = defaultdict(lambda: {"total_duration": 0.0, "count": 0, "titles": [],
                                   "first_seen": None, "last_seen": None})

    for e in events:
        app = e["data"].get("app", "unknown")
        title = simplify_title(e["data"].get("title", ""))
        raw_duration = e.get("duration", 0.0)
        ts = e.get("timestamp", "")

        if hasattr(raw_duration, "total_seconds"):
            duration = raw_duration.total_seconds()
        else:
            duration = float(raw_duration)

        if duration < min_duration:
            continue

        key = (app, title)
        groups[key]["total_duration"] += duration
        groups[key]["count"] += 1
        if title not in groups[key]["titles"]:
            groups[key]["titles"].append(title)

        # 追踪时间范围
        if ts:
            if groups[key]["first_seen"] is None or ts < groups[key]["first_seen"]:
                groups[key]["first_seen"] = ts
            if groups[key]["last_seen"] is None or ts > groups[key]["last_seen"]:
                groups[key]["last_seen"] = ts

    result = []
    for (app, title), info in sorted(
        groups.items(), key=lambda x: x[1]["total_duration"], reverse=True
    ):
        entry = {
            "app": app,
            "representative_title": title,
            "total_duration_seconds": round(info["total_duration"], 1),
            "event_count": info["count"],
            "first_seen": info["first_seen"],
            "last_seen": info["last_seen"],
        }
        # 如果是浏览器,附加站点信息
        if app.lower() in (_get_browser_apps(config) if config else _DEFAULT_BROWSER_APPS):
            site = extract_browser_site(title, config)
            if site:
                entry["browser_site"] = site
        result.append(entry)

    return result


# ---------- DeepSeek API 分类 ----------

def _load_prompt():
    """从 prompt.txt 加载分类提示词（文件不存在时使用内置默认）"""
    prompt_path = SCRIPT_DIR / "prompt.txt"
    if prompt_path.exists():
        return prompt_path.read_text(encoding="utf-8")
    # 内置默认（兜底）
    return """你是一个电脑活动分类助手. 分析以下应用窗口,将其归入最合适的类别. 
【类别定义】17个类别: 编程开发, AI对话, 技术社区, 技术搜索, 技术文档/API,
文档写作, 知识学习, 通讯社交, 视频娱乐, 社交媒体, 购物消费, 游戏,
资讯阅读, 系统工具, 虚拟机/远程, 文件传输, 其他.
请输出JSON: {"classifications": [{"app":"...","title":"...","category":"...","reason":"..."}]}
以下是待分类活动: 
"""


def pre_classify(grouped_entries, config=None):
    """
    预分类: 将 KNOWN_APPS 中的应用直接归类,只把需要 AI 判断的返回. 
    返回 (pre_classified, unknowns)
      - pre_classified: [{"app": str, "title": str, "category": str, "reason": str}, ...]
      - unknowns: 需要发给 AI 的 entries
    """
    pre_classified = []
    unknowns = []

    for entry in grouped_entries:
        app = entry["app"]
        # 大小写不敏感匹配
        matched = False
        for known_app, category in _get_known_apps(config).items():
            if app.lower() == known_app.lower():
                pre_classified.append({
                    "app": app,
                    "title": entry["representative_title"],
                    "category": category,
                    "reason": f"已知应用: {known_app}",
                    "first_seen": entry.get("first_seen"),
                    "last_seen": entry.get("last_seen"),
                })
                matched = True
                break

        if not matched:
            unknowns.append(entry)

    return pre_classified, unknowns


def build_classification_request(entries, model, base_url, api_key, rules_prompt=""):
    """构建 DeepSeek API 请求"""
    input_lines = []
    for entry in entries:
        app = entry["app"]
        title = entry["representative_title"]
        dur = entry["total_duration_seconds"]
        site = entry.get("browser_site", "")
        line = f"{app} | {site} | {title} | {dur}s"
        input_lines.append(line)

    user_message = "\n".join(input_lines)
    full_prompt = _load_prompt() + "\n" + user_message
    if rules_prompt:
        full_prompt += "\n" + rules_prompt

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "你是一个精确的活动分类助手. 只输出JSON,不要添加任何解释. "},
            {"role": "user", "content": full_prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 8192,
        "response_format": {"type": "json_object"},
    }

    return headers, payload


def _resolve_provider(config):
    """解析当前使用的 LLM 提供商配置,返回 (api_key, model, base_url)"""
    provider_id = config.get("provider", "deepseek")
    providers = config.get("providers", {})

    # 兼容旧版配置格式(顶层 deepseek_api_key 等字段)
    if not providers and "deepseek_api_key" in config:
        return (
            config["deepseek_api_key"],
            config.get("deepseek_model", "deepseek-chat"),
            config.get("deepseek_base_url", "https://api.deepseek.com").rstrip("/"),
        )

    provider = providers.get(provider_id)
    if not provider:
        raise ValueError(f"未知的 AI 提供商: {provider_id},请检查 config.json 中的 provider 字段")

    api_key = provider.get("api_key", "")
    if not api_key or api_key.startswith("sk-your-"):
        raise ValueError(
            f"请先在 config.json 的 providers.{provider_id}.api_key 中填写 API Key"
        )

    model = provider.get("model", "deepseek-chat")
    base_url = provider.get("base_url", "https://api.deepseek.com").rstrip("/")
    return api_key, model, base_url


def call_deepseek_api(config, entries):
    """调用 LLM API 进行分类,返回分类结果列表"""
    api_key, model, base_url = _resolve_provider(config)

    # 动态加载热规则(文件变更后自动生效)
    enabled_rules, disabled_rules, warnings = load_rules()
    rules_prompt = build_rules_prompt(enabled_rules)
    if rules_prompt:
        print(f"  加载 {len(enabled_rules)} 条自定义规则"
              + (f"({len(disabled_rules)} 条已禁用)" if disabled_rules else ""))

    # 每批 8 条,避免 JSON 响应太长被截断
    batch_size = 8
    all_classifications = []

    for i in range(0, len(entries), batch_size):
        batch = entries[i : i + batch_size]
        batch_num = i // batch_size + 1

        # 尝试最多 2 次(第二次用更小批次)
        for attempt in range(2):
            current_batch = batch
            if attempt == 1:
                # 重试: 拆成两半
                mid = len(batch) // 2
                for sub_batch, sub_num in [(batch[:mid], "a"), (batch[mid:], "b")]:
                    result = _call_api_once(config, sub_batch, batch_num, sub_num, rules_prompt)
                    if result:
                        all_classifications.extend(result)
                break
            else:
                result = _call_api_once(config, batch, batch_num, rules_prompt=rules_prompt)
                if result is None:
                    continue  # 重试
                if isinstance(result, list) and len(result) < len(batch) * 0.3:
                    # 分类结果太少,可能是截断,重试
                    print(f"  [!] 批次 {batch_num}: 仅获得 {len(result)}/{len(batch)} 条,重试...")
                    continue
                all_classifications.extend(result)
                break

    return all_classifications


def _call_api_once(config, batch, batch_num, sub_label="", rules_prompt=""):
    """单次 API 调用,尝试解析 JSON,失败返回 None"""
    api_key, model, base_url = _resolve_provider(config)
    headers, payload = build_classification_request(batch, model, base_url, api_key, rules_prompt)

    url = f"{base_url}/v1/chat/completions"

    label = f"{batch_num}{sub_label}"
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=180)
    except Exception as e:
        print(f"   批次 {label}: 网络错误 - {e}")
        return None

    if resp.status_code != 200:
        print(f"   批次 {label}: HTTP {resp.status_code} - {resp.text[:200]}")
        return None

    result = resp.json()
    content = result["choices"][0]["message"]["content"]

    # 尝试直接解析
    try:
        parsed = json.loads(content)
        classifications = parsed.get("classifications", [])
        print(f"  批次 {label}: {len(classifications)} 条")
        return classifications
    except json.JSONDecodeError:
        pass

    # 容错: 截断不完整 JSON 后尝试修复
    try:
        content_fixed = _fix_truncated_json(content)
        parsed = json.loads(content_fixed)
        classifications = parsed.get("classifications", [])
        print(f"  批次 {label}: 修复后获得 {len(classifications)} 条")
        return classifications
    except json.JSONDecodeError:
        pass

    # 最后手段: 正则从碎片中提取单个分类对象
    extracted = _extract_classifications_regex(content)
    if extracted:
        print(f"  批次 {label}: 正则提取 {len(extracted)} 条")
        return extracted

    print(f"   批次 {label}: JSON 无法修复,原始内容前200字符: {content[:200]}")
    return None


def _fix_truncated_json(content: str) -> str:
    """尝试修复被截断的 JSON: 去掉尾部断裂的行,补齐括号"""
    result = content.rstrip(",\n\r\t ")

    # 找到最后一个完整的分类对象结束位置(}, 或 }\n])
    # 从尾部向前找最近的 } 后跟 , 或 ] 的位置
    last_complete = -1
    for i in range(len(result) - 1, 0, -1):
        if result[i] == '}' and i + 1 < len(result):
            if result[i + 1] in (',', '\n', ']', ' ', '\r'):
                last_complete = i + 1
                break
    if last_complete > 0:
        result = result[:last_complete]

    # 补齐缺失的闭合括号
    open_braces = result.count("{") - result.count("}")
    open_brackets = result.count("[") - result.count("]")

    result = result.rstrip(", \t\n\r")
    if open_braces > 0:
        result += "}" * open_braces
    if open_brackets > 0:
        result += "]" * open_brackets

    return result


def _extract_classifications_regex(content: str) -> list:
    """
    当 JSON 完全无法解析时,用正则从碎片中捞取单个分类对象. 
    匹配形如 {"app": "...", "title": "...", "category": "...", "reason": "..."} 的对象. 
    """
    pattern = r'\{\s*"app"\s*:\s*"([^"]*)"\s*,\s*"title"\s*:\s*"([^"]*)"\s*,\s*"category"\s*:\s*"([^"]*)"\s*,\s*"reason"\s*:\s*"([^"]*)"\s*\}'
    matches = re.findall(pattern, content)
    results = []
    for app, title, category, reason in matches:
        results.append({
            "app": app,
            "title": title,
            "category": category,
            "reason": reason,
        })
    return results


# ---------- 分类结果写入 ----------

def _detect_hostname(buckets: dict) -> str:
    """从已有 bucket 名称中自动检测主机名后缀 (如 aw-watcher-window_myhost -> myhost)"""
    for bid in buckets:
        # bucket 格式: aw-watcher-window_[hostname] 或类似
        if "_" in bid:
            parts = bid.rsplit("_", 1)
            if len(parts) == 2 and parts[1]:
                return parts[1]
    return "unknown"


def resolve_bucket_name(config, client):
    """解析分类 bucket 完整名称 (自动补主机名后缀)"""
    raw_name = config["classification_bucket"]
    # 已有后缀(如 ai-classification_*)直接返回
    buckets = client.get_buckets()
    if raw_name in buckets:
        return raw_name
    # 尝试匹配已有 bucket(可能换了主机名)
    for bid in buckets:
        if bid.startswith(raw_name + "_"):
            return bid
    # 没找到,自动检测主机名并拼接
    hostname = _detect_hostname(buckets)
    return f"{raw_name}_{hostname}"


def ensure_bucket(config):
    """确保分类 bucket 存在,不存在则通过 REST API 创建"""
    host = config["aw_host"]
    port = config["aw_port"]
    bucket_id = config["classification_bucket"]

    # 先检查是否已存在
    resp = requests.get(f"http://{host}:{port}/api/0/buckets/")
    if resp.status_code == 200:
        buckets = resp.json()
        if bucket_id in buckets:
            return

    # 创建 bucket(从 bucket 名尾部提取主机名)
    hostname = bucket_id.rsplit("_", 1)[-1] if "_" in bucket_id else _detect_hostname(buckets)
    payload = {
        "client": "ai-classifier",
        "type": "category_label",
        "hostname": hostname,
    }
    resp = requests.post(
        f"http://{host}:{port}/api/0/buckets/{bucket_id}",
        json=payload,
    )
    if resp.status_code in (200, 201):
        print(f"  创建新 bucket: {bucket_id}")
    else:
        print(f"  [!] 创建 bucket 返回 {resp.status_code}: {resp.text[:200]}")


def write_classifications(client, bucket_id, classifications, raw_events, grouped_entries):
    """
    将分类结果按每条原始事件写入 ActivityWatch. 
    每条分类事件保留原始事件的时间戳和时长,支持按天精确筛选. 
    """
    now = datetime.now(timezone.utc)

    # 1. 建立 (app, simplified_title) -> category 的映射
    cat_map = {}
    for cls in classifications:
        key = (cls.get("app", ""), cls.get("title", ""))
        cat_map[key] = {
            "category": cls.get("category", ""),
            "reason": cls.get("reason", ""),
        }

    # 2. 收集本次要写入的 (app, title, timestamp) 集合(用于精准去重)
    new_keys = set()
    for e in raw_events:
        app = e["data"].get("app", "unknown")
        title = simplify_title(e["data"].get("title", ""))
        ts = str(e.get("timestamp", ""))
        new_keys.add((app, title, ts))

    # 3. 删除同 (app+title+timestamp) 的旧条目(精准去重,不影响不同时间的事件)
    try:
        base_url = client.server_address
        old_events = client.get_events(bucket_id, limit=9999)
        deleted = 0
        for e in old_events:
            d = e.get("data", {})
            old_ts = str(e.get("timestamp", ""))
            key = (d.get("app", ""), d.get("title", ""), old_ts)
            if key in new_keys:
                eid = e.get("id")
                if eid:
                    resp = requests.delete(
                        f"{base_url}/api/0/buckets/{bucket_id}/events/{eid}"
                    )
                    if resp.status_code in (200, 204):
                        deleted += 1
        if deleted > 0:
            print(f"  清理 {deleted} 条旧数据")
    except Exception as e:
        print(f"  [!] 清理旧数据时出现警告: {e}")

    # 4. 为每条原始事件创建分类事件(保留原始时间戳和时长)
    events_to_insert = []
    skipped = 0
    for e in raw_events:
        app = e["data"].get("app", "unknown")
        title = simplify_title(e["data"].get("title", ""))
        key = (app, title)

        cls_info = cat_map.get(key)
        if not cls_info:
            skipped += 1
            continue

        raw_duration = e.get("duration", 0.0)
        if hasattr(raw_duration, "total_seconds"):
            duration_seconds = raw_duration.total_seconds()
        else:
            duration_seconds = float(raw_duration)

        raw_ts = e.get("timestamp", now)
        if isinstance(raw_ts, str):
            try:
                raw_ts = datetime.fromisoformat(raw_ts)
            except (ValueError, TypeError):
                raw_ts = now

        classification_event = Event(
            timestamp=raw_ts,
            duration=timedelta(seconds=duration_seconds),
            data={
                "app": app,
                "title": title,
                "category": cls_info["category"],
                "reason": cls_info["reason"],
                "classified_at": now.isoformat(),
            },
        )
        events_to_insert.append(classification_event)

    if skipped > 0:
        print(f"  [!] {skipped} 条事件未匹配到分类(跳过)")

    if events_to_insert:
        client.insert_events(bucket_id, events_to_insert)
        print(f"  写入 {len(events_to_insert)} 条分类事件到 {bucket_id}")


# ---------- 统计报告 ----------

def print_summary(classifications, grouped_entries, total_events, total_duration):
    """打印分类统计摘要"""
    print(f"\n{'='*60}")
    print(f"  分类概览")
    print(f"{'='*60}")
    print(f"  处理事件数: {total_events}")
    print(f"  总时长: {total_duration / 3600:.1f} 小时")
    print(f"  识别活动: {len(classifications)} 个")

    # 建立 app+title -> category 的映射
    cat_map = {}
    for c in classifications:
        key = (c.get("app", ""), c.get("title", ""))
        cat_map[key] = c.get("category", "未分类")

    # 按类别统计时长
    cat_stats = defaultdict(float)
    for entry in grouped_entries:
        key = (entry["app"], entry["representative_title"])
        category = cat_map.get(key, "未分类")
        cat_stats[category] += entry["total_duration_seconds"]

    print(f"\n  各类别时长分布:")
    for cat, dur in sorted(cat_stats.items(), key=lambda x: x[1], reverse=True):
        pct = (dur / total_duration * 100) if total_duration > 0 else 0
        bar = "" * int(pct / 5) + "" * (20 - int(pct / 5))
        print(f"  {bar} {cat:16s}  {dur/60:5.0f}min ({pct:4.1f}%)")

    print(f"\n  Top 10 活动:")
    for i, cls in enumerate(classifications[:10], 1):
        # 找对应的时长
        dur = 0
        for entry in grouped_entries:
            if entry["app"] == cls.get("app") and entry["representative_title"] == cls.get("title"):
                dur = entry["total_duration_seconds"]
                break
        print(
            f"  {i:2d}. [{cls.get('category', '?')}] {cls.get('app', '?')} "
            f"({dur/60:.0f}min) — {cls.get('title', '?')[:50]}"
        )


# ---------- 主流程 ----------

def main():
    import argparse

    parser = argparse.ArgumentParser(description="ActivityWatch AI 智能分类器")
    parser.add_argument("--hours", type=float, help="回溯小时数(覆盖配置文件中的设置)")
    parser.add_argument("--init", action="store_true", help="初始化模式: 分类最近 7 天的全部活动")
    parser.add_argument("--dry-run", action="store_true", help="仅预览,不写入分类结果")
    parser.add_argument("--force", action="store_true", help="忽略上次运行时间,强制全量分类")
    args = parser.parse_args()

    print("ActivityWatch AI 分类器")
    print(f"   启动时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # 1. 加载配置
    config = load_config()
    lookback_hours = args.hours or config.get("lookback_hours", 12)
    if args.init:
        lookback_hours = 168  # 7 天
    min_duration = config.get("min_duration_seconds", 5)
    mode_label = "初始化(7天)" if args.init else f"{lookback_hours}h"
    print(f"   回溯范围: {mode_label}")
    api_key, model, _ = _resolve_provider(config)
    provider_name = config.get("providers", {}).get(config.get("provider", ""), {}).get("name", config.get("provider", "?"))
    print(f"   AI 提供商: {provider_name} / {model}")

    # 2. 连接 ActivityWatch
    print("\n连接 ActivityWatch...")
    client = connect_aw(config)
    bucket_id = get_window_bucket_name(client)
    print(f"   Bucket: {bucket_id}")

    # 解析分类 bucket 完整名称(自动补主机后缀)
    config["classification_bucket"] = resolve_bucket_name(config, client)
    print(f"   分类 Bucket: {config['classification_bucket']}")

    # 3. 确定时间范围
    now = datetime.now(timezone.utc)
    # 用于控制台显示,从 config 读取时区偏移(默认 +8)
    tz_offset = timedelta(hours=config.get("timezone_offset", 8))
    def local_str(dt: datetime) -> str:
        local_dt = dt + tz_offset
        return local_dt.strftime("%Y-%m-%d %H:%M:%S")

    state = load_state()

    if args.init:
        since = now - timedelta(hours=lookback_hours)
        print(f"   初始化模式: 回溯 7 天")
    elif args.force:
        since = now - timedelta(hours=lookback_hours)
        print(f"   强制模式: 回溯 {lookback_hours} 小时")
    elif state.get("last_classification_time"):
        since = datetime.fromisoformat(state["last_classification_time"])
        # 确保不超过 lookback_hours
        earliest = now - timedelta(hours=lookback_hours)
        if since < earliest:
            since = earliest
        print(f"   上次分类: {local_str(since)}")
    else:
        # 首次运行: 自动做 7 天全量初始化 (除非显式指定了 --hours)
        if not args.hours:
            since = now - timedelta(hours=168)
            print(f"   首次运行: 自动回溯 168 小时 (7 天全量初始化)")
        else:
            since = now - timedelta(hours=lookback_hours)
            print(f"   首次运行: 回溯 {lookback_hours} 小时")

    # 4. 拉取事件
    print(f"\n拉取窗口事件 ({local_str(since)} ~ {local_str(now)})...")
    events = fetch_events(client, bucket_id, since, now)
    print(f"   拉取到 {len(events)} 条事件")

    if len(events) == 0:
        print("   [!] 没有新事件,跳过分类")
        return

    # 5. 预处理: 聚合去重
    print(f"\n预处理事件(过滤 < {min_duration}s 的闪烁窗口)...")
    grouped = group_events(events, min_duration=min_duration, config=config)
    total_duration = sum(g["total_duration_seconds"] for g in grouped)
    print(f"   聚合后: {len(grouped)} 个独立活动,总时长 {total_duration / 3600:.1f} 小时")

    if len(grouped) == 0:
        print("   [!] 过滤后无有效事件,跳过分类")
        return

    # 6. 预分类: 已知应用直接归类,其余交给 AI
    print(f"\n预分类已知应用...")
    pre_classified, unknowns = pre_classify(grouped, config=config)
    print(f"   已知应用直接分类: {len(pre_classified)} 条")
    print(f"   需要 AI 判断: {len(unknowns)} 条")

    # 7. AI 分类(仅对未知条目)
    classifications = list(pre_classified)  # 从预分类结果开始

    if unknowns:
        provider_name = config.get("providers", {}).get(config.get("provider", ""), {}).get("name", "AI")
        print(f"\n调用 {provider_name} API 进行分类...")
        try:
            ai_results = call_deepseek_api(config, unknowns)
            classifications.extend(ai_results)
        except Exception as e:
            print(f"    分类失败: {e}")
            return
    else:
        print(f"   全部已知,无需调用 AI")

    if not classifications:
        print("    未获得分类结果")
        return

    total_ai = len(classifications) - len(pre_classified)
    print(f"   总计: {len(classifications)} 条分类 (预分类 {len(pre_classified)} + AI {total_ai})")

    # 7. 写入结果
    if args.dry_run:
        print(f"\n[DRY RUN] 预览模式,不写入数据")
        print_summary(classifications, grouped, len(events), total_duration)
    else:
        print(f"\n写入分类结果...")
        bucket_name = config["classification_bucket"]
        ensure_bucket(config)
        write_classifications(client, bucket_name, classifications, events, grouped)

        # 更新状态——只在分类完整时保存(防止截断导致数据遗漏)
        expected = len(pre_classified) + len(unknowns)
        actual = len(classifications)
        if actual >= expected * 0.9:
            state["last_classification_time"] = now.isoformat()
            state["last_event_count"] = len(events)
            save_state(state)
            print(f"   状态已保存")
        else:
            missing = expected - actual
            print(f"   [!] 可能遗漏 {missing} 条分类(截断/失败),状态未保存,下次运行将重试")

    print(f"\n{'='*60}")
    print(f"  分类完成!")
    print(f"  分类结果存储在 bucket: {config['classification_bucket']}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
