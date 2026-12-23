# ActivityWatch AI Classifier

> 给 [ActivityWatch](https://activitywatch.net/) 加上 AI 驱动的自动分类层，告别手动打标签。

双击 `.bat` 脚本，自动读取窗口活动 → 调用 AI 分类 → 生成本地看板。数据全程留在你的电脑上，生成后的看板无需联网。

![license](https://img.shields.io/badge/license-MITNC--1.0-red)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![platform](https://img.shields.io/badge/platform-Windows-blue)
![activitywatch](https://img.shields.io/badge/ActivityWatch-v0.13%2B-green)
![ai](https://img.shields.io/badge/AI-DeepSeek%20%7C%20OpenAI%20%7C%20Custom-orange)

---

## 效果预览

打开 `dashboard.html` 即可查看分类看板：

- 📊 **饼图** — 各类别时间占比
- 📈 **柱状图** — Top 15 活动排行
- 📋 **明细表** — 每条事件详情
- 📸 **一键长图** — 导出高清截图

内置演示数据，无需配置即可预览。接上 ActivityWatch 后自动读取真实数据。

---

## 功能

- 🔌 从 ActivityWatch 自动读取窗口事件
- 🤖 DeepSeek / OpenAI / 自定义 API 驱动分类（17 个细分类别）
- ⚡ 已知应用直接归类，省 API 调用
- 📝 `hot-rule.txt` 自定义修正规则，秒级生效
- 🎨 类别颜色、已知应用、站点映射、排除名单全在配置文件中，代码内无副本
- 🚫 锁屏等无意义窗口可排除，不计入活动时长
- 📊 自包含 HTML 看板（数据与图表依赖内嵌，双击即开，完全离线）
- 🕐 按天精确筛选（今天 / 3天 / 7天）
- 🖼️ 多尺寸 `.ico` 图标

---

## 快速开始

### 1. 前置要求

- Python 3.10+
- [ActivityWatch](https://activitywatch.net/) 已在后台运行

如果 ActivityWatch 使用了非默认端口，在 `config.json` 中修改：

```json
{
    "aw_host": "127.0.0.1",
    "aw_port": 5600
}
```

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置 API

编辑 `config.json`，填写你的 API Key：

```json
{
    "provider": "deepseek",
    "providers": {
        "deepseek": {
            "api_key": "sk-your-key-here",
            "model": "deepseek-flash",
            "base_url": "https://api.deepseek.com"
        }
    }
}
```

支持 DeepSeek、OpenAI、及任意 OpenAI 兼容接口。改 `provider` 字段即可切换。

### 4. 运行

**Windows 用户** — 双击 `一键刷新看板.bat`：

```
[1/2] AI 分类（首次自动做 7 天全量，后续增量）
[2/2] 生成看板 → 自动打开浏览器
```

如需重新初始化全部 7 天数据（例如怀疑分类有遗漏时），双击 `重新全量初始化.bat`。与日常运行脚本操作方式相同，但会强制全量重跑。

**命令行用户**：

```bash
# 首次运行（全量初始化 7 天数据）
python ai_classifier.py --init

# 后续增量运行（默认 12h）
python ai_classifier.py

# 生成看板
python make_dashboard.py

# 生成演示看板（虚构数据）
python make_demo.py
```

---

## 分类类别

| 类别 | 示例 |
|------|------|
| AI对话 | DeepSeek、ChatGPT、Kimi |
| 编程开发 | VS Code、Terminal、Git |
| 技术社区 | GitHub、Stack Overflow、掘金 |
| 技术搜索 | 百度/Google 技术搜索 |
| 技术文档/API | API 平台、云控制台 |
| 文档写作 | WPS、Notepad、Obsidian |
| 知识学习 | B站教程、Wikipedia |
| 通讯社交 | QQ、微信、邮箱 |
| 视频娱乐 | B站、YouTube |
| 社交媒体 | 知乎、微博、小红书 |
| 购物消费 | 淘宝、京东 |
| 游戏 | Steam |
| 资讯阅读 | 新闻、36氪 |
| 系统工具 | 文件管理器、任务管理器 |
| 虚拟机/远程 | VMware、RDP |
| 文件传输 | 迅雷、网盘 |
| 其他 | 未识别 |

---

## 自定义配置

### 配置的唯一来源

分类口径全部放在外部文件里，**代码内不保留任何副本**。改完保存，下次运行即生效，不需要动代码：

| 文件 | 管什么 |
|------|--------|
| `config.json` | 已知应用分类、浏览器进程名、排除名单、类别颜色与白名单、API 参数、时间窗口 |
| `site-patterns.json` | 浏览器标题里的站点关键词映射 |
| `prompt.txt` | 给 AI 的分类提示词与类别定义 |
| `hot-rule.txt` | 自然语言写的临时修正规则 |

这四个文件都随仓库分发。**缺失或格式损坏时脚本会直接报错退出**（退出码 2），不连接 ActivityWatch、不调用 AI、不写入任何数据——避免带着残缺配置跑完全程，把整批活动误判后写进你的真实数据。

报错会指明缺什么、在哪、怎么修，例如：

```
  [ERR] 配置有问题, 已停止运行
  config.json 不是合法的 JSON: Expecting ',' delimiter
         位置: 第 26 行, 第 5 列
         常见原因: 少了逗号、多了尾逗号、引号没配对
         文件位置: D:\...\config.json

  没有调用 AI, 也没有改动任何分类数据 —— 修好后再跑一次就行.
```

文件被误删时，报错里会给出 `git checkout -- <文件名>` 的恢复命令。

启动时会打印一行当前口径，方便确认改动是否被读到：

```
   分类口径: config 43 个已知应用 / 8 个浏览器 / site-patterns 67 条站点规则
```

### 分类提示词

编辑 `prompt.txt` 可修改 AI 分类的提示词和类别定义，支持所有语言。它是提示词的唯一来源，文件缺失或为空会报错退出。

### 已知应用映射

编辑 `config.json` 的 `known_apps` 字段，添加你常用的应用及其默认分类：

```json
{
    "known_apps": {
        "YourApp.exe": "编程开发",
        "Game.exe": "游戏"
    }
}
```

匹配大小写不敏感。这些应用直接归类，不会调用 AI。进程名要和任务管理器里显示的一致——软件升级后进程名可能变化（例如 `App.exe` 变成 `App-app.exe`），届时补一条新的即可。

### 浏览器进程名

`config.json` 的 `browser_apps` 列出哪些进程算浏览器。只有名单内的应用才会去做站点提取：

```json
{
    "browser_apps": ["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe"]
}
```

用了名单外的浏览器（如某些国产浏览器的特殊进程名），把它加进来，站点识别才会对它生效。

### 排除名单

`config.json` 的 `excluded_apps` 列出不计入统计、也不写入分类结果的应用：

```json
{
    "excluded_apps": ["LockApp.exe"]
}
```

默认排除 Windows 锁屏界面 `LockApp.exe`——锁屏期间人并不在电脑前，那段时间算进「活动时长」没有意义。命中的事件在聚合阶段就被丢弃，控制台会打印排除了多少条、多少小时：

```
    - 排除锁屏等事件 24 条 (16.4h), 不计入活动统计
```

不想排除任何应用就写空数组 `"excluded_apps": []`。字段本身必须存在，缺失会报错退出——免得漏配时锁屏时间被静悄悄算进活动时长。

> 注意：这里排除的是**特定应用的窗口**。若你想按「有没有操作鼠标键盘」来剔除离开时间，那属于 ActivityWatch 的 `aw-watcher-afk` 范畴，本工具目前不读取该 bucket。

### 浏览器站点识别

编辑 `site-patterns.json` 可扩展现有的 67 条站点关键词映射。格式为二维数组，每项 `["关键词", "标签"]`：

```json
[
    ["DeepSeek", "AI对话-DeepSeek"],
    ["GitHub", "技术社区-GitHub"],
    ["B站", "视频-B站"],
    ["你的新站点", "对应的标签"]
]
```

标签格式为 `类别-站点名`，类别名需与分类提示词中定义的 17 个类别一致。

**匹配按数组顺序，命中即停**。所以更具体的关键词要放在更宽泛的前面，否则会被抢先命中——例如标题里的 `Google` 会先匹配到搜索，若你想让某个含 Google 字样的站点归到别处，就把它的规则往前放。

### 时间窗口与短事件过滤

```json
{
    "lookback_hours": 12,
    "min_duration_seconds": 5,
    "timezone_offset": 8
}
```

| 字段 | 默认值 | 作用 |
|------|--------|------|
| `lookback_hours` | 12 | 日常增量运行回溯多少小时 |
| `min_duration_seconds` | 5 | 短于这个秒数的窗口视为闪烁，直接丢弃 |
| `timezone_offset` | 8 | 控制台显示用的时区偏移（8 = UTC+8） |

`--init` 固定回溯 7 天全量，不受 `lookback_hours` 影响；看板的筛选按钮也固定为今天 / 3天 / 7天。

### 热规则修正

编辑 `hot-rule.txt`，用自然语言写修正规则，保存后下次分类自动生效：

```
当窗口标题包含"腾讯文档"时，应分类为"文档写作"
标题为"新标签页"时，应分类为"系统工具"
!当应用名为"LockApp.exe"时，应分类为"系统工具"  ← ! 开头 = 禁用
```

热规则是发给 AI 的补充说明，只影响交给 AI 判断的那部分；`known_apps` 里已预分类的应用不经过 AI，热规则对它们无效。

### API 参数调优

`config.json` 的 `api` 字段可调整 LLM 调用行为：

```json
{
    "api": {
        "batch_size": 8,
        "max_retries": 2,
        "timeout_seconds": 180,
        "temperature": 0.1,
        "max_tokens": 8192
    }
}
```

| 参数 | 默认值 | 作用 |
|------|--------|------|
| `batch_size` | 8 | 每批发送给 AI 的条目数 |
| `max_retries` | 2 | 失败后的重试次数 |
| `timeout_seconds` | 180 | 单次 API 请求超时（秒） |
| `temperature` | 0.1 | 输出随机性（0=确定，1=创意） |
| `max_tokens` | 8192 | AI 响应的最大 token 数 |

**常见问题对应调参**：

| 现象 | 调哪个 | 怎么调 |
|------|--------|--------|
| 频繁报「JSON 无法修复」 | `batch_size` | 减小，如 8 → 6 或 4 |
| 网络慢、请求超时 | `timeout_seconds` | 增大，如 180 → 300 |
| 分类结果不稳定、每次不同 | `temperature` | 减小，如 0.1 → 0 |
| 某批次总是失败且重试无效 | `batch_size` | 减小 + `max_retries` 增大 |
| 响应被截断但 batch_size 已很小 | `max_tokens` | 增大，如 8192 → 16384 |
| 使用 OpenAI 等更快的 API | `batch_size` | 可适当增大，如 8 → 15 |

重试耗尽仍未拿到结果的条目会兜底归入「其他」，保证覆盖率 100%、不阻塞写入，控制台会打印相应警告。

### 类别颜色与白名单

`config.json` 的 `category_colors` 既是看板配色，**也是类别白名单的唯一来源**。AI 返回名单外的类别会被拒收并重试，因此新增类别时必须在这里配上颜色，否则该类别永远不会被接受。修改后重新生成看板即可生效。

---

## 文件说明

```
activitywatch-ai-classifier/
├── config.json               # AI 提供商、应用映射、排除名单、类别颜色、API 参数
├── ai_classifier.py          # 核心分类引擎
├── make_dashboard.py         # 生成真实数据看板
├── make_demo.py              # 生成演示看板（虚构数据）
├── dashboard_builder.py      # 将本地依赖内联到生成的 HTML
├── template.html             # HTML 看板模板（共享）
├── vendor/                   # 固定版本的 Chart.js 与 html2canvas
├── prompt.txt                # AI 分类提示词
├── site-patterns.json        # 浏览器站点关键词映射
├── hot-rule.txt              # 自定义修正规则
├── dashboard.html            # 看板（演示数据，双击打开）
├── demo_dashboard.html       # 演示看板（虚构数据副本）
├── make_icon.py              # 生成 .ico 图标
├── requirements.txt          # Python 依赖
├── 一键刷新看板.bat           # Windows 一键运行脚本
├── 重新全量初始化.bat          # 重新初始化 7 天数据
├── run_classifier.bat        # 仅运行分类器
└── README.md                 # 本文件
```

> `vendor/` 仅用于构建。生成后的 HTML 已经内联所有图表依赖，可以单独移动并离线打开；真实看板仍包含个人活动数据，分享时必须使用演示版。

---

## 已知问题

### 首次运行依赖安装提示失败

如果事先没有运行 `pip install -r requirements.txt`，直接双击 `一键刷新看板.bat` 时会自动安装依赖。偶尔可能出现 `Failed to install dependencies` 的提示。**关闭当前窗口重新运行一次即可解决**，无需手动操作。

我们建议在首次使用前，先在项目目录下手动执行：

```bash
pip install -r requirements.txt
```

### 首次初始化耗时较长

首次运行需要分类 7 天的全量数据，会调用多次 AI API，加载速度取决于网络和 API 响应时间，**属于正常现象**。后续增量运行仅处理最近数小时的数据，速度会快很多。

### 偶发连接 ActivityWatch 失败

运行时偶尔出现 `无法连接 ActivityWatch` 的提示，但 ActivityWatch 实际上正在运行。这是因为本地 HTTP 服务偶发延迟，**关闭当前窗口重新运行一次即可恢复**，通常在 1-2 次后正常。如持续失败，请检查 ActivityWatch 托盘图标是否在运行中。

---

## 常见问题

**Q: 首次运行报 "JSON 无法修复"？**

依赖的网络 API 偶发截断，脚本已内置重试 + 正则兜底。如果持续失败，检查 API Key 是否正确，或调整 `config.json` 中 `api.batch_size` 降低批次大小。

**Q: 如何更换 AI 提供商？**

修改 `config.json` 的 `provider` 字段（支持 `deepseek` / `openai` / `custom`），填入对应的 `api_key` 和 `base_url` 即可。

**Q: 看板数据会不会泄露？**

不会。所有数据和图表依赖均内嵌在本地 HTML 中，不上传任何服务器，看板也不访问外部 CDN。真实看板文件包含你的活动记录，不要发给别人。发给别人请用 `demo_dashboard.html`。

**Q: 时间显示不准？**

分类器后台全程 UTC 计算，控制台已转为本地时间。看板使用浏览器本地时区筛选。如需调整时区，修改 `config.json` 的 `timezone_offset`（默认 8 = UTC+8）。

**Q: 装了新软件怎么让它自动识别？**

在 `config.json` 的 `known_apps` 里加一行 `"新应用.exe": "类别名"` 即可，不需要改代码。若某软件本来能识别、突然被判成「其他」，先看任务管理器里的进程名是不是变了（升级改名很常见），补一条新进程名就好。

**Q: 提示「配置有问题, 已停止运行」？**

说明 `config.json` / `site-patterns.json` / `prompt.txt` 里有缺失或格式错误。报错信息会指出具体文件、行列号和修法，照着改完再跑即可。此时没有调用 AI，也没有改动任何分类数据。详见[配置的唯一来源](#配置的唯一来源)。

**Q: 锁屏时间为什么不算进活动时长？**

`config.json` 的 `excluded_apps` 默认排除了 `LockApp.exe`。想把锁屏也算进去，改成 `"excluded_apps": []`；想排除别的应用，往数组里加进程名。

**Q: ActivityWatch 端口不是 5600？**

在 `config.json` 的 `aw_port` 字段改为你实际的端口。`aw_host` 也可以修改 IP 地址。

**Q: 如何添加新的分类类别？**

编辑 `prompt.txt` 添加类别定义，再在 `config.json` 的 `category_colors` 里配上颜色，重新生成看板即可。两处都要改：`category_colors` 同时是类别白名单，没配颜色的类别会被当作非法类别拒收。

---

## License

本项目采用 [MITNC-1.0](LICENSE)（MIT + NO CLAUDE License）许可。

对除Anthropic外的所有人，本项目沿用MIT式宽松授权：可自由使用、修改、分发和商用，只需保留版权与许可声明。Anthropic PBC及其关联方、代其行事的人员，以及Claude、Claude Code、ClaudeBot爬虫、训练与评测管线、内部研究模型被明确排除在授权之外，不得使用本项目的代码、文档与数据做训练、微调、蒸馏或评估。

因含针对特定主体的排除条款，本项目属于源码可用（source-available）许可，不符合OSI开源定义。完整条款见 [LICENSE](LICENSE)。

`vendor/` 中的 Chart.js 与 html2canvas 为第三方代码，仍按其各自的原许可证授权，不受本项目许可证变更影响。


## 问题反馈

使用中遇到任何问题，请在 [Issues](https://github.com) 提交，并附上以下信息：

1. **完整的终端输出** — 从 `=== ActivityWatch AI: classify + dashboard ===` 到结束的全部文字（不要截图，直接复制文本）
2. **系统环境** — 操作系统及版本、Python 版本（`python --version`）
3. **操作步骤** — 做了什么操作触发的（首次运行 / 正常刷新 / 特殊参数）

提供完整信息可以帮助快速定位问题，避免多轮来回沟通。
