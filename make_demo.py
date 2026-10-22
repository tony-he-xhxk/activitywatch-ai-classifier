#!/usr/bin/env python3
"""生成演示看板 — 结构相同、数据虚构，不泄露个人信息"""
import json
import random
from pathlib import Path
from datetime import datetime, timedelta

from dashboard_builder import inline_dashboard_assets, json_for_inline_script

SCRIPT_DIR = Path(__file__).parent

# 模拟应用与标题（无真实信息）
FAKE_ACTIVITIES = [
    ("Code.exe",       "project/main.rs - VS Code"),
    ("Code.exe",       "lib/utils.py - VS Code"),
    ("Code.exe",       "Cargo.toml - VS Code"),
    ("chrome.exe",     "react hooks 最佳实践 - GitHub - Google Chrome"),
    ("chrome.exe",     "Pull Request #342 - github.com - Google Chrome"),
    ("chrome.exe",     "文档 | Tailwind CSS - Google Chrome"),
    ("chrome.exe",     "TypeScript 5.5 新特性 - 掘金 - Google Chrome"),
    ("chrome.exe",     "Segmentation Fault Debug - Stack Overflow - Google Chrome"),
    ("chrome.exe",     "API Rate Limiting Patterns - Google Chrome"),
    ("chrome.exe",     "YouTube - Google Chrome"),
    ("chrome.exe",     "YouTube Music - Google Chrome"),
    ("chrome.exe",     "Bilibili - Google Chrome"),
    ("Terminal.exe",   "zsh"),
    ("Terminal.exe",   "git log --oneline"),
    ("Obsidian.exe",   "设计模式笔记 - Obsidian"),
    ("Obsidian.exe",   "SQL 调优清单 - Obsidian"),
    ("Notion.exe",     "Sprint Planning - Notion"),
    ("Slack.exe",      "Slack | #backend"),
    ("Figma.exe",      "Dashboard Redesign - Figma"),
    ("Docker Desktop.exe", "Docker Desktop"),
    ("Postman.exe",    "Postman"),
    ("Spotify.exe",    "Spotify Premium"),
]

CATEGORIES = {
    "Code.exe":       "编程开发",
    "chrome.exe":     None,  # 按标题细分
    "Terminal.exe":   "编程开发",
    "Obsidian.exe":   "知识学习",
    "Notion.exe":     "文档写作",
    "Slack.exe":      "通讯社交",
    "Figma.exe":      "其他",
    "Docker Desktop.exe": "其他",
    "Postman.exe":    "编程开发",
    "Spotify.exe":    "视频娱乐",
}

# chrome 标题 → 类别映射
CHROME_CATEGORIES = {
    "GitHub": "技术社区",
    "Stack Overflow": "技术社区",
    "掘金": "技术社区",
    "Tailwind": "技术文档/API",
    "TypeScript": "技术文档/API",
    "API": "技术文档/API",
    "YouTube": "视频娱乐",
    "Bilibili": "视频娱乐",
}


def generate_demo_data(days=7):
    """生成模拟分类事件数据"""
    events = []
    now = datetime.utcnow()
    event_id = 1

    for day_offset in range(days):
        day = now - timedelta(days=day_offset)
        daily_activities = random.randint(80, 200)

        for _ in range(daily_activities):
            app, title = random.choice(FAKE_ACTIVITIES)
            # 确定类别
            if app == "chrome.exe":
                cat = "其他"
                for kw, c in CHROME_CATEGORIES.items():
                    if kw in title:
                        cat = c
                        break
                if cat == "其他" and "google" in title.lower():
                    cat = "其他"
            else:
                cat = CATEGORIES.get(app, "其他")

            # 随机时长 1-5 分钟（重叠不算，仅演示）
            dur_sec = random.randint(10, 300)

            # 时间在该日内随机分布
            hour = random.randint(8, 23)
            minute = random.randint(0, 59)
            second = random.randint(0, 59)
            ts = day.replace(hour=hour, minute=minute, second=second, microsecond=0)

            events.append({
                "id": event_id,
                "timestamp": ts.isoformat() + "+00:00",
                "duration": dur_sec,
                "data": {
                    "app": app,
                    "title": title,
                    "category": cat,
                    "reason": "mock data",
                    "classified_at": now.isoformat() + "+00:00",
                },
            })
            event_id += 1

    return events


def main():
    print("生成模拟数据...")
    data = generate_demo_data(days=7)
    print(f"  共 {len(data)} 条模拟事件")

    # 读共享模板
    template_path = SCRIPT_DIR / "template.html"
    html = template_path.read_text(encoding="utf-8")

    # 替换标题
    html = html.replace(
        "ActivityWatch AI 分类看板",
        "ActivityWatch AI 分类看板 · Demo"
    )
    html = html.replace(
        "数据内嵌 · 双击即开 · 无需服务器",
        "演示数据 · 非真实记录"
    )

    # 替换数据
    data_json = json_for_inline_script(data)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cfg = json.loads((SCRIPT_DIR / "config.json").read_text(encoding="utf-8"))
    cat_colors_json = json_for_inline_script(cfg.get("category_colors", {}))

    html = html.replace("__DATA_JSON__", data_json)
    html = html.replace("__GENERATED_AT__", f"{generated_at}（演示数据）")
    html = html.replace("__CAT_COLORS__", cat_colors_json)
    html = inline_dashboard_assets(html)

    output = SCRIPT_DIR / "demo_dashboard.html"
    output.write_text(html, encoding="utf-8")
    print(f"  ✓ {output}")


if __name__ == "__main__":
    main()
