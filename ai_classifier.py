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
import time
from datetime import datetime, timezone, timedelta
from collections import defaultdict
from pathlib import Path

import requests
from aw_client import ActivityWatchClient
from aw_core.models import Event
from urllib3.util import connection as _urllib3_connection

# 强制 IPv4: api.deepseek.com 的 DNS 把 IPv6 排在最前,但该地址间歇性无响应,
# 每次新建连接会先阻塞约 21 秒才回落到 IPv4,导致批次耗时从 <1s 涨到 15s+.
# 本进程其余请求只连 127.0.0.1(本就是 IPv4),全局关闭无副作用. (2026-12-11 实测)
_urllib3_connection.HAS_IPV6 = False

# ---------- 配置加载 ----------

SCRIPT_DIR = Path(__file__).parent
CONFIG_PATH = SCRIPT_DIR / "config.json"
STATE_PATH = SCRIPT_DIR / ".last_run.json"
RULES_PATH = SCRIPT_DIR / "hot-rule.txt"


def load_config():
    if not CONFIG_PATH.exists():
        raise ConfigError(
            f"找不到配置文件: {CONFIG_PATH}\n"
            f"         修法: 该文件随仓库分发, 若被误删可从仓库恢复:\n"
            f"         git checkout -- config.json\n"
            f"         (恢复后记得重新填 providers 里的 API Key)"
        )
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise ConfigError(_json_hint(CONFIG_PATH, e) +
                          f"\n         文件位置: {CONFIG_PATH}") from e
    except OSError as e:
        raise ConfigError(f"config.json 读取失败: {e}\n"
                          f"         文件位置: {CONFIG_PATH}") from e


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
        print(f"  hot-rule.txt 规则冲突警告:")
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

# 分类口径的唯一来源是外部文件, 代码内不再保留任何副本:
#   config.json      -> known_apps(已知应用分类) / browser_apps(浏览器进程名)
#   site-patterns.json -> 站点关键词表
#   prompt.txt       -> 分类 prompt
# 改这些文件即生效, 无需改代码. 文件缺失或损坏时直接报错退出,
# 不静默降级 —— 带着残缺配置跑会把整批活动误判并写进真实 bucket. (2026-12-11)


# ---------- 运行时配置装载(外部文件为唯一来源, 缺失/损坏即报错退出) ----------

SITE_PATTERNS_PATH = SCRIPT_DIR / "site-patterns.json"
PROMPT_PATH = SCRIPT_DIR / "prompt.txt"


class ConfigError(Exception):
    """配置文件缺失/损坏. 消息面向使用者, 说明缺什么、在哪、怎么修."""


def _json_hint(path, err):
    """把 JSONDecodeError 翻译成人能看懂的定位提示"""
    if isinstance(err, json.JSONDecodeError):
        return (f"{path.name} 不是合法的 JSON: {err.msg}\n"
                f"         位置: 第 {err.lineno} 行, 第 {err.colno} 列\n"
                f"         常见原因: 少了逗号、多了尾逗号、引号没配对")
    return f"{path.name} 读取失败: {err}"


def load_runtime_tables(config):
    """
    从 config.json 装载 known_apps / browser_apps, 从 site-patterns.json 装载站点表.
    返回 (known_apps_lower, browser_apps_lower, service_patterns).
    - known_apps / browser_apps 的键统一转小写(匹配大小写不敏感)
    - 任一项缺失/为空/格式不对 -> 抛 ConfigError, 由 main 统一友好报错退出.
      不静默降级: 空表会让全部活动涌向 AI, 既烧钱又会把摇摆的类别写进真实数据.
    """
    known = config.get("known_apps")
    if not isinstance(known, dict) or not known:
        raise ConfigError(
            f"config.json 里的 known_apps 缺失或为空.\n"
            f"         它负责把已知应用直接归类(不调 AI), 不能没有.\n"
            f"         修法: 在 {CONFIG_PATH} 中补上, 形如\n"
            f'         "known_apps": {{"Code.exe": "编程开发", "Weixin.exe": "通讯社交"}}'
        )
    bad = [k for k, v in known.items() if not isinstance(k, str) or not isinstance(v, str) or not v]
    if bad:
        raise ConfigError(
            f"config.json 的 known_apps 有 {len(bad)} 条格式不对(键和值都必须是非空字符串).\n"
            f"         问题条目: {', '.join(map(str, bad[:5]))}"
            + (" ..." if len(bad) > 5 else "")
        )
    known_lower = {k.lower(): v for k, v in known.items()}

    browsers = config.get("browser_apps")
    if not isinstance(browsers, list) or not browsers:
        raise ConfigError(
            f"config.json 里的 browser_apps 缺失或为空.\n"
            f"         它用来识别哪些进程是浏览器, 缺了浏览器站点就无法预提取.\n"
            f'         修法: 补上, 形如 "browser_apps": ["chrome.exe", "msedge.exe"]'
        )
    if not all(isinstance(b, str) and b for b in browsers):
        raise ConfigError("config.json 的 browser_apps 每一项都必须是非空字符串(进程名)")
    browser_lower = {b.lower() for b in browsers}

    if not SITE_PATTERNS_PATH.exists():
        raise ConfigError(
            f"找不到站点表: {SITE_PATTERNS_PATH}\n"
            f"         它负责从浏览器标题里认出 GitHub / B站 等具体站点.\n"
            f"         修法: 该文件随仓库分发, 若被误删可从仓库恢复:\n"
            f"         git checkout -- site-patterns.json"
        )
    try:
        raw = json.loads(SITE_PATTERNS_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        raise ConfigError(_json_hint(SITE_PATTERNS_PATH, e) +
                          f"\n         文件位置: {SITE_PATTERNS_PATH}") from e
    if not (isinstance(raw, list) and raw
            and all(isinstance(p, (list, tuple)) and len(p) == 2
                    and all(isinstance(x, str) and x for x in p) for p in raw)):
        raise ConfigError(
            f"{SITE_PATTERNS_PATH.name} 格式不对.\n"
            f'         应为非空数组, 每项是 ["关键词", "标签"] 两个字符串,\n'
            f'         形如 [["GitHub", "技术社区-GitHub"], ["Bilibili", "视频-B站"]]'
        )
    patterns = [(k, v) for k, v in raw]

    return known_lower, browser_lower, patterns


def load_prompt_template():
    """分类 prompt 以 prompt.txt 为唯一来源; 缺失/为空/读不出 -> ConfigError.
    prompt 没了 AI 就不知道分成哪几类, 结果会全被白名单拒收, 必须停下."""
    if not PROMPT_PATH.exists():
        raise ConfigError(
            f"找不到分类 prompt: {PROMPT_PATH}\n"
            f"         它告诉 AI 有哪些类别、怎么分类, 缺了无法工作.\n"
            f"         修法: 该文件随仓库分发, 若被误删可从仓库恢复:\n"
            f"         git checkout -- prompt.txt"
        )
    try:
        text = PROMPT_PATH.read_text(encoding="utf-8")
    except OSError as e:
        raise ConfigError(f"prompt.txt 读取失败: {e}\n"
                          f"         文件位置: {PROMPT_PATH}") from e
    if not text.strip():
        raise ConfigError(
            f"{PROMPT_PATH} 是空文件.\n"
            f"         修法: 写回分类 prompt(需含类别定义与 JSON 输出格式),\n"
            f"         或从仓库恢复: git checkout -- prompt.txt"
        )
    return text


def simplify_title(title: str) -> str:
    """简化窗口标题,去除噪声字符但保留语义"""
    title = " ".join(title.split())
    if len(title) > 120:
        title = title[:120] + "..."
    return title


def extract_browser_site(title: str, service_patterns) -> str:
    """
    从浏览器窗口标题中提取访问的服务/站点名. 
    返回格式: "服务类型-站点名",无法识别时返回空字符串. 
    service_patterns: 必传, 由 load_runtime_tables 从 site-patterns.json 装载.
    """
    title_stripped = title.strip()

    # 空白页/新标签页: 直接返回空,不做任何匹配
    blank_prefixes = ("新标签页", "New Tab", "New tab", "new tab",
                      "about:blank", "空白页", "Incognito", "无痕")
    for prefix in blank_prefixes:
        if title_stripped.startswith(prefix):
            return ""

    # 1. 按站点表匹配关键词
    for keyword, label in service_patterns:
        if keyword.lower() in title.lower():
            return label

    # 2. 尝试从 " - X - Browser" 格式中提取倒数第二段
    parts = title.split(" - ")
    if len(parts) >= 2:
        last = parts[-1]
        if any(b in last.lower() for b in ["chrome", "edge", "firefox", "brave", "opera"]):
            if len(parts) >= 3:
                return parts[-2].strip()

    # 3/4. 斜杠兜底仅对 GitHub 生效: 标题须同时含 github 字样.
    # (2026-12-11 收紧: 旧版任意 owner/repo 斜杠都判 GitHub, 误伤小鹅通等链接;
    #  其余含斜杠标题交给 AI 看全文判断)
    if "github" in title.lower():
        if " · " in title:
            for part in title.split(" · ")[1:]:
                part = part.strip()
                if "/" in part and len(part) < 60:
                    return "技术社区-GitHub"
        if re.search(r'([a-zA-Z0-9_-]+/[a-zA-Z0-9._-]+)', title):
            return "技术社区-GitHub"

    return ""


def group_events(events, browser_apps, service_patterns,
                 min_duration: float = 5.0, excluded_apps=None):
    """
    将事件按 (app, simplified_title) 分组聚合. 
    对浏览器事件会额外提取站点名,用于更精细的分类. 
    browser_apps / service_patterns: 必传, 由 load_runtime_tables 装载.
    excluded_apps: 小写进程名集合, 命中的事件直接丢弃(如锁屏 LockApp.exe).
    """
    if excluded_apps is None:
        excluded_apps = set()
    groups = defaultdict(lambda: {"total_duration": 0.0, "count": 0, "titles": [],
                                   "first_seen": None, "last_seen": None})
    excluded_count = 0
    excluded_duration = 0.0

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

        if app.lower() in excluded_apps:
            excluded_count += 1
            excluded_duration += duration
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
        if app.lower() in browser_apps:
            site = extract_browser_site(title, service_patterns)
            if site:
                entry["browser_site"] = site
        result.append(entry)

    if excluded_count:
        print(f"    - 排除锁屏等事件 {excluded_count} 条 ({excluded_duration/3600:.1f}h), 不计入活动统计")

    return result


# ---------- LLM API 分类 ----------

# 分类 prompt 的唯一来源是 prompt.txt, 由 load_prompt_template() 装载.
# 代码内不再保留副本, 避免"改了文件却没生效"或两份口径互相打架. (2026-12-11)


def pre_classify(grouped_entries, known_apps):
    """
    预分类: 将已知应用直接归类,只把需要 AI 判断的返回. 
    known_apps: 必传, {小写进程名: 类别}, 由 load_runtime_tables 从 config 装载.
    返回 (pre_classified, unknowns)
      - pre_classified: [{"app": str, "title": str, "category": str, "reason": str}, ...]
      - unknowns: 需要发给 AI 的 entries
    """
    pre_classified = []
    unknowns = []

    for entry in grouped_entries:
        app = entry["app"]
        category = known_apps.get(app.lower())
        if category is not None:
            pre_classified.append({
                "app": app,
                "title": entry["representative_title"],
                "category": category,
                "reason": f"已知应用: {app}",
                "first_seen": entry.get("first_seen"),
                "last_seen": entry.get("last_seen"),
            })
        else:
            unknowns.append(entry)

    return pre_classified, unknowns


def build_classification_request(entries, model, base_url, api_key, prompt_template,
                                 rules_prompt="", api_cfg=None):
    """构建 LLM API 请求. prompt_template 必传(启动时从 prompt.txt 装载一次),
    api_cfg 同样由调用方传入, 不再每批次重读 config.json (2026-12-11)."""
    if api_cfg is None:
        api_cfg = {}
    input_lines = []
    for entry in entries:
        idx = entry.get("_idx", "")
        app = entry["app"]
        title = entry["representative_title"]
        dur = entry["total_duration_seconds"]
        site = entry.get("browser_site", "")
        line = f"[{idx}] {app} | {site} | {title} | {dur}s"
        input_lines.append(line)

    user_message = "\n".join(input_lines)
    full_prompt = prompt_template + "\n" + user_message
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
        "temperature": api_cfg.get("temperature", 0.1),
        "max_tokens": api_cfg.get("max_tokens", 8192),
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
            config.get("deepseek_model", "deepseek-flash"),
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

    model = provider.get("model")
    if not model:
        raise ValueError(
            f"请先在 config.json 的 providers.{provider_id}.model 中填写模型名称"
        )
    base_url = provider.get("base_url")
    if not base_url:
        raise ValueError(
            f"请先在 config.json 的 providers.{provider_id}.base_url 中填写 API 地址"
        )
    base_url = base_url.rstrip("/")
    return api_key, model, base_url


def call_llm_api(config, entries, valid_categories=None):
    """调用 LLM API 进行分类,返回分类结果列表.
    valid_categories: 类别白名单(来自 config.category_colors); 传入时非法类别会被拒收重试."""
    api_key, model, base_url = _resolve_provider(config)

    # 动态加载热规则(文件变更后自动生效)
    enabled_rules, disabled_rules, warnings = load_rules()
    rules_prompt = build_rules_prompt(enabled_rules)
    if rules_prompt:
        print(f"    - 加载 {len(enabled_rules)} 条自定义规则"
              + (f"({len(disabled_rules)} 条已禁用)" if disabled_rules else ""))

    # API 参数从 config 读取（可在 config.json 的 api 字段调整）
    api_cfg = config.get("api", {})
    batch_size = api_cfg.get("batch_size", 8)
    max_retries = api_cfg.get("max_retries", 2)
    # prompt 以 prompt.txt 为准(启动时装载一次, 缺失回退内置)
    prompt_template = load_prompt_template()

    # 给每个条目分配全局唯一序号,供 AI 回传精确去重
    for _i, _e in enumerate(entries):
        _e["_idx"] = _i

    all_classifications = []

    for i in range(0, len(entries), batch_size):
        batch = entries[i : i + batch_size]
        batch_num = i // batch_size + 1

        # 本批次的剩余待分类条目 / 已保存结果去重(按 AI 回传的 idx)
        pending = batch[:]
        batch_saved_idx = set()

        for attempt in range(max_retries):
            if not pending:
                break

            if attempt > 0:
                # 重试前明示: 拆半重发, 让人知道 r1a/r1b 是怎么来的 (2026-12-11)
                print(f"  [RETRY] 批次 {batch_num}: 第 {attempt}/{max_retries - 1} 次重试, "
                      f"{len(pending)} 条拆成更小批次重发 (等待3s)")
                time.sleep(3)

            if attempt == 0:
                sub_batches = [(pending, "")]
            else:
                sub_size = max(len(pending) // 2, 1)
                sub_batches = []
                for j in range(0, len(pending), sub_size):
                    sub = pending[j:j + sub_size]
                    sub_label = f"r{attempt}{chr(ord('a') + j // sub_size)}"
                    sub_batches.append((sub, sub_label))

            new_pending = []
            for sub, sub_label in sub_batches:
                result = _call_api_once(config, sub, batch_num, sub_label, rules_prompt,
                                        api_cfg=api_cfg, prompt_template=prompt_template)
                if result:
                    # 统一把 idx 规范化为 int (AI 可能返回字符串)
                    for r in result:
                        idx = r.get("idx")
                        if idx is not None:
                            try:
                                r["idx"] = int(idx)
                            except (TypeError, ValueError):
                                r["idx"] = None
                    # 类别白名单校验: 非法类别拒收, 视同缺失进入重试 (2026-12-11)
                    if valid_categories:
                        accepted = []
                        for r in result:
                            cat = r.get("category", "")
                            if cat in valid_categories:
                                accepted.append(r)
                            else:
                                print(f"  [WARN] 批次 {batch_num}{sub_label}: 非法类别 {cat!r} (idx={r.get('idx')}), 拒收重试")
                        result = accepted
                    for r in result:
                        idx = r.get("idx")
                        if idx is not None and idx in batch_saved_idx:
                            continue  # 已有,跳过重复
                        if idx is not None:
                            batch_saved_idx.add(idx)
                        all_classifications.append(r)

                # 判断缺失条目: 只认本批次已保存的 idx (含此前 attempt 的成果),
                # 避免"上次已答+这次全被拒收"时误判齐全 (2026-12-11)
                if batch_saved_idx:
                    new_pending.extend(e for e in sub if e.get("_idx") not in batch_saved_idx)
                elif not result:
                    # 完全无结果且无历史 idx: 整批重发(兼容不带 idx 的旧模型)
                    new_pending.extend(sub)

            pending = new_pending

        if pending:
            # 重试耗尽: 兜底归"其他", 保证 100% 覆盖, 不阻塞整轮写入 (2026-12-11)
            print(f"  [WARN] 批次 {batch_num}: {len(pending)} 条重试耗尽, 兜底归「其他」")
            for e in pending:
                all_classifications.append({
                    "idx": e.get("_idx"),
                    "app": e["app"],
                    "title": e["representative_title"],
                    "category": "其他",
                    "reason": "AI 重试耗尽, 兜底归类",
                })

    return all_classifications


def _call_api_once(config, batch, batch_num, sub_label="", rules_prompt="",
                   api_cfg=None, prompt_template=None):
    """单次 API 调用,尝试解析 JSON,失败返回 None.
    api_cfg 由调用方传入, 不再重读 config.json.
    prompt_template 正常由 call_llm_api 传入; 为 None 时从 prompt.txt 装载."""
    api_key, model, base_url = _resolve_provider(config)
    if prompt_template is None:
        prompt_template = load_prompt_template()
    headers, payload = build_classification_request(
        batch, model, base_url, api_key, prompt_template,
        rules_prompt=rules_prompt, api_cfg=api_cfg)

    url = f"{base_url}/v1/chat/completions"

    label = f"{batch_num}{sub_label}"
    if api_cfg is None:
        api_cfg = config.get("api", {})
    _timeout = api_cfg.get("timeout_seconds", 180)
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=_timeout)
    except Exception as e:
        print(f"  [ERR] 批次 {label}: 网络错误 - {e}")
        return None

    if resp.status_code != 200:
        print(f"  [ERR] 批次 {label}: HTTP {resp.status_code} - {resp.text[:200]}")
        return None

    result = resp.json()
    content = result["choices"][0]["message"]["content"]

    if not content or not content.strip():
        # 空响应: 打印"前200字符"只会得到冒号后一片空白, 改为说明原因.
        # finish_reason=length 表示输出被 max_tokens 截断, 内容全花在思维链上.
        finish = result["choices"][0].get("finish_reason", "?")
        usage = result.get("usage", {})
        reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
        hint = ""
        if finish == "length":
            hint = (f" (输出被截断: finish_reason=length, 思维链占 {reasoning} tokens;"
                    f" 可增大 config.api.max_tokens 或减小 batch_size)")
        print(f"  [WARN] 批次 {label}: AI 返回空内容{hint}")
        return None

    # 尝试直接解析
    try:
        parsed = json.loads(content)
        classifications = parsed.get("classifications", [])
        print(f"  [OK] 批次 {label}: {len(classifications)} 条")
        return classifications
    except json.JSONDecodeError:
        pass

    # 容错: 截断不完整 JSON 后尝试修复
    try:
        content_fixed = _fix_truncated_json(content)
        parsed = json.loads(content_fixed)
        classifications = parsed.get("classifications", [])
        print(f"    - 批次 {label}: 修复后获得 {len(classifications)} 条")
        return classifications
    except json.JSONDecodeError:
        pass

    # 最后手段: 正则从碎片中提取单个分类对象
    extracted = _extract_classifications_regex(content)
    if extracted:
        print(f"    - 批次 {label}: 正则提取 {len(extracted)} 条")
        return extracted

    # repr 让空白/换行可见, 避免"前200字符:"后面看着是空的
    print(f"  [WARN] 批次 {label}: JSON 无法修复 (长度{len(content)}), "
          f"前200字符: {content[:200]!r}")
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
    匹配形如 {"idx": N, "app": "...", "title": "...", "category": "...", "reason": "..."} 的对象,
    字段顺序不限; idx 缺失时置 None.
    """
    results = []
    # 先匹配整个 JSON 对象(非嵌套),再逐字段提取
    for obj in re.findall(r'\{[^{}]*\}', content):
        idx_m = re.search(r'"idx"\s*:\s*"?(\d+)"?', obj)
        app_m = re.search(r'"app"\s*:\s*"([^"]*)"', obj)
        title_m = re.search(r'"title"\s*:\s*"([^"]*)"', obj)
        cat_m = re.search(r'"category"\s*:\s*"([^"]*)"', obj)
        reason_m = re.search(r'"reason"\s*:\s*"([^"]*)"', obj)
        if not (app_m and title_m and cat_m):
            continue
        results.append({
            "idx": int(idx_m.group(1)) if idx_m else None,
            "app": app_m.group(1),
            "title": title_m.group(1),
            "category": cat_m.group(1),
            "reason": reason_m.group(1) if reason_m else "",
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
        print(f"  [OK] 创建新 bucket: {bucket_id}")
    else:
        print(f"  [WARN] 创建 bucket 返回 {resp.status_code}: {resp.text[:200]}")


def write_classifications(client, bucket_id, classifications, raw_events, grouped_entries,
                          excluded_apps=None):
    """
    将分类结果按每条原始事件写入 ActivityWatch. 
    每条分类事件保留原始事件的时间戳和时长,支持按天精确筛选. 
    匹配优先用 _idx 映射(AI 改写标题也不丢事件), 标题精确匹配仅作兜底. (2026-12-11)
    """
    now = datetime.now(timezone.utc)
    if excluded_apps is None:
        excluded_apps = set()

    # 1a. idx -> category 映射(权威): grouped_entries 的 _idx 是发送时的全局编号
    idx_map = {}
    for entry in grouped_entries:
        if "_idx" in entry:
            idx_map[entry["_idx"]] = (entry["app"], entry["representative_title"])
    # 1b. (app, simplified_title) -> category 兜底映射(预分类结果无 idx)
    cat_map = {}
    for cls in classifications:
        idx = cls.get("idx")
        if idx is not None and idx in idx_map:
            key = idx_map[idx]   # 用发送时的原始 app+title, 不信 AI 回传的
        else:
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
    #    按本次事件时间范围拉取旧数据, 替代经验数字 limit=9999 (2026-12-11 实测:
    #    时间范围查询 0.35s/5773条, 全量 limit=-1 3.8s/76308条, 且不受历史堆积影响)
    try:
        base_url = client.server_address
        ts_list = [e.get("timestamp") for e in raw_events if e.get("timestamp")]
        if ts_list:
            t_min, t_max = min(ts_list), max(ts_list)
            # 外扩1天, 覆盖分类事件时间戳与窗口事件微小偏移的情况
            def _shift(ts, days):
                if isinstance(ts, str):
                    dt = datetime.fromisoformat(ts)
                else:
                    dt = ts
                return dt + timedelta(days=days)
            old_events = client.get_events(
                bucket_id, start=_shift(t_min, -1), end=_shift(t_max, 1), limit=-1)
        else:
            old_events = []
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
            print(f"    - 清理 {deleted} 条旧数据")
    except Exception as e:
        print(f"  [WARN] 清理旧数据时出现警告: {e}")

    # 4. 为每条原始事件创建分类事件(保留原始时间戳和时长)
    events_to_insert = []
    skipped = 0
    excluded_skipped = 0
    for e in raw_events:
        app = e["data"].get("app", "unknown")
        if app.lower() in excluded_apps:
            excluded_skipped += 1
            continue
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
        print(f"  [WARN] {skipped} 条事件未匹配到分类(跳过)")
    if excluded_skipped > 0:
        print(f"    - 另有 {excluded_skipped} 条锁屏等排除事件, 按设计不写入")

    if events_to_insert:
        client.insert_events(bucket_id, events_to_insert)
        print(f"    - 写入 {len(events_to_insert)} 条分类事件到 {bucket_id}")


# ---------- 统计报告 ----------

def print_summary(classifications, grouped_entries, total_events, total_duration):
    """打印分类统计摘要"""
    print(f"\n{'='*60}")
    print(f"  --- 分类概览")
    print(f"{'='*60}")
    print(f"  处理事件数: {total_events}")
    print(f"  总时长: {total_duration / 3600:.1f} 小时")
    print(f"  识别活动: {len(classifications)} 个")

    # 建立 idx -> category 映射(权威), 与 write_classifications 同一套口径.
    # AI 会归一化/改写标题, 用 (app, title) 匹配会把已分类活动误报成"未分类".
    # 标题精确匹配仅作兜底(预分类结果不带 idx). (2026-12-11)
    idx_cat = {}
    cat_map = {}
    for c in classifications:
        idx = c.get("idx")
        if idx is not None:
            idx_cat[idx] = c.get("category", "未分类")
        cat_map[(c.get("app", ""), c.get("title", ""))] = c.get("category", "未分类")

    def _category_of(entry):
        idx = entry.get("_idx")
        if idx is not None and idx in idx_cat:
            return idx_cat[idx]
        return cat_map.get((entry["app"], entry["representative_title"]), "未分类")

    # 按类别统计时长
    cat_stats = defaultdict(float)
    for entry in grouped_entries:
        cat_stats[_category_of(entry)] += entry["total_duration_seconds"]

    print(f"\n    - 各类别时长分布:")
    for cat, dur in sorted(cat_stats.items(), key=lambda x: x[1], reverse=True):
        pct = (dur / total_duration * 100) if total_duration > 0 else 0
        bar = "█" * int(pct / 5) + "░" * (20 - int(pct / 5))
        print(f"  {bar} {cat:16s}  {dur/60:5.0f}min ({pct:4.1f}%)")

    # idx -> 时长(权威), 标题匹配兜底
    idx_dur = {e["_idx"]: e["total_duration_seconds"]
               for e in grouped_entries if "_idx" in e}
    title_dur = {(e["app"], e["representative_title"]): e["total_duration_seconds"]
                 for e in grouped_entries}

    print(f"\n  Top 10 活动:")
    for i, cls in enumerate(classifications[:10], 1):
        # 找对应的时长
        idx = cls.get("idx")
        if idx is not None and idx in idx_dur:
            dur = idx_dur[idx]
        else:
            dur = title_dur.get((cls.get("app"), cls.get("title")), 0)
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

    print(" ActivityWatch AI 分类器")
    print(f"   启动时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # 1. 加载配置(所有分类口径在此校验齐全, 有问题立刻停, 不连服务器不调 API)
    config = load_config()
    known_apps, browser_apps, service_patterns = load_runtime_tables(config)
    prompt_template = load_prompt_template()
    lookback_hours = args.hours or config.get("lookback_hours", 12)
    if args.init:
        lookback_hours = 168  # 7 天
    min_duration = config.get("min_duration_seconds", 5)
    api_key, model, _ = _resolve_provider(config)
    provider_name = config.get("providers", {}).get(config.get("provider", ""), {}).get("name", config.get("provider", "?"))
    print(f"   AI 提供商: {provider_name} / {model}")
    print(f"   分类口径: config {len(known_apps)} 个已知应用 / "
          f"{len(browser_apps)} 个浏览器 / site-patterns {len(service_patterns)} 条站点规则")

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
        since = now - timedelta(hours=168)
        print(f"     - 初始化模式: 回溯 7 天")
    elif args.force:
        since = now - timedelta(hours=lookback_hours)
        print(f"     - 强制模式: 回溯 {lookback_hours} 小时")
    elif state.get("last_classification_time"):
        since = datetime.fromisoformat(state["last_classification_time"])
        # 最多回溯 7 天(168h),避免长时间未运行时超量拉取
        earliest = now - timedelta(hours=168)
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
    print(f"\n  - 拉取窗口事件 ({local_str(since)} ~ {local_str(now)})...")
    events = fetch_events(client, bucket_id, since, now)
    print(f"   拉取到 {len(events)} 条事件")

    if len(events) == 0:
        print("   [WARN] 没有新事件,跳过分类")
        return

    # 4.5 类别白名单与排除名单(口径同样来自 config)
    valid_categories = set(config.get("category_colors", {}).keys())
    if not valid_categories:
        raise ConfigError(
            "config.json 里的 category_colors 缺失或为空.\n"
            "         它是类别白名单的唯一来源(看板配色也用它), 缺了无法校验 AI 返回的类别.\n"
            '         修法: 补上, 形如 "category_colors": {"编程开发": "#4A90D9", ...}'
        )
    # 排除名单同样以 config 为唯一来源. 允许空数组 [] 表示"不排除任何应用",
    # 但字段本身必须在 —— 免得漏配时锁屏时间被静悄悄算进活动时长. (2026-12-11)
    excluded_raw = config.get("excluded_apps")
    if not isinstance(excluded_raw, list) or not all(
            isinstance(a, str) and a for a in excluded_raw):
        raise ConfigError(
            "config.json 里的 excluded_apps 缺失或格式不对.\n"
            "         它列出不计入统计、也不写入的应用(如锁屏 LockApp.exe).\n"
            '         修法: 补上, 形如 "excluded_apps": ["LockApp.exe"]\n'
            '         不想排除任何应用就写空数组: "excluded_apps": []'
        )
    excluded_apps = {a.lower() for a in excluded_raw}

    # 5. 预处理: 聚合去重
    print(f"\n  - 预处理事件(过滤 < {min_duration}s 的闪烁窗口)...")
    grouped = group_events(events, browser_apps, service_patterns,
                           min_duration=min_duration, excluded_apps=excluded_apps)
    total_duration = sum(g["total_duration_seconds"] for g in grouped)
    print(f"   聚合后: {len(grouped)} 个独立活动,总时长 {total_duration / 3600:.1f} 小时")

    if len(grouped) == 0:
        print("   [WARN] 过滤后无有效事件,跳过分类")
        return

    # 6. 预分类: 已知应用直接归类,其余交给 AI
    print(f"\n  - 预分类已知应用...")
    pre_classified, unknowns = pre_classify(grouped, known_apps=known_apps)
    print(f"   已知应用直接分类: {len(pre_classified)} 条")
    print(f"   需要 AI 判断: {len(unknowns)} 条")

    # 7. AI 分类(仅对未知条目)
    classifications = list(pre_classified)  # 从预分类结果开始

    if unknowns:
        provider_name = config.get("providers", {}).get(config.get("provider", ""), {}).get("name", "AI")
        print(f"\n[AI] 调用 {provider_name} API 进行分类...")
        try:
            ai_results = call_llm_api(config, unknowns, valid_categories=valid_categories)
            classifications.extend(ai_results)
        except Exception as e:
            print(f"   [ERR] 分类失败: {e}")
            return
    else:
        print(f"   [OK] 全部已知,无需调用 AI")

    if not classifications:
        print("   [ERR] 未获得分类结果")
        return

    total_ai = len(classifications) - len(pre_classified)
    print(f"   总计: {len(classifications)} 条分类 (预分类 {len(pre_classified)} + AI {total_ai})")

    # 7. 写入结果
    if args.dry_run:
        print(f"\n[DRY RUN] 预览模式,不写入数据")
        print_summary(classifications, grouped, len(events), total_duration)
    else:
        # 完整性检查：分类结果必须 100% 覆盖所有待分类条目
        expected = len(pre_classified) + len(unknowns)
        actual = len(classifications)
        if actual < expected:
            missing = expected - actual
            print(f"\n[WARN] 分类不完整: 应得 {expected} 条,实际 {actual} 条,缺少 {missing} 条")
            print(f"   已跳过写入,状态未保存,下次运行将自动重试本批次")
        else:
            print(f"\n  - 写入分类结果...")
            bucket_name = config["classification_bucket"]
            ensure_bucket(config)
            write_classifications(client, bucket_name, classifications, events, grouped,
                                  excluded_apps=excluded_apps)

            state["last_classification_time"] = now.isoformat()
            state["last_event_count"] = len(events)
            save_state(state)
            print(f"   [OK] 状态已保存")

    print(f"\n{'='*60}")
    print(f"  [OK] 分类完成!")
    print(f"  分类结果存储在 bucket: {config['classification_bucket']}")
    print(f"{'='*60}")


if __name__ == "__main__":
    try:
        main()
    except ConfigError as e:
        print(f"\n{'='*60}")
        print(f"  [ERR] 配置有问题, 已停止运行")
        print(f"{'='*60}")
        print(f"  {e}")
        print(f"\n  没有调用 AI, 也没有改动任何分类数据 —— 修好后再跑一次就行.")
        print(f"{'='*60}")
        sys.exit(2)
    except ValueError as e:
        # _resolve_provider 的 API Key / model / base_url 缺失等
        print(f"\n{'='*60}")
        print(f"  [ERR] 配置有问题, 已停止运行")
        print(f"{'='*60}")
        print(f"  {e}")
        print(f"\n  没有调用 AI, 也没有改动任何分类数据 —— 修好后再跑一次就行.")
        print(f"{'='*60}")
        sys.exit(2)
