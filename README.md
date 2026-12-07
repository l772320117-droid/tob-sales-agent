# ToB Sales Agent · ToB 销售智能工作台

![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![Zero Core Dependencies](https://img.shields.io/badge/Core_Deps-Stdlib_Only-success)
![Offline + LLM](https://img.shields.io/badge/Engine-规则引擎离线_%2B_多模型增强-blue)
![License](https://img.shields.io/badge/License-非商业个人使用_(禁止商用·保留署名)-orange)

面向 **ToB 技术型销售**（默认内置半导体 · 电容行业示例，可零代码切换任意行业）的本地优先智能销售辅助系统。支持 **Web 三栏式工作台**、**Windows 独立桌面软件**、**CLI 命令行** 以及 **智能眼镜（HUD）实时提词推送**。

核心功能**仅依赖 Python 标准库**：未配置大模型时可通过内置**规则引擎 100% 离线运行**；配置大模型（DeepSeek / 通义千问 / OpenAI / Gemini / Claude）后自动增强对话复盘、话术建议、客户画像提取与销售陪练。

---

## 核心特性

- **三栏式 Agent 工作台（Web & 桌面端）**：
  - **左栏 · 客户会话管理**：独立持久化客户会话线程、公共线索池、成交状态筛选（跟进中 / 赢单 / 丢单）、部门工单（待处理角标）、习惯统计与经验蒸馏。
  - **中栏 · 全流程 7 大销售 Skills + 三模式切换**：内置线索挖掘、客户调研、破冰触达、SPIN 需求挖掘、方案与阶梯报价、异议处理、成交维护 7 个标准化 Skill；支持 **💬 Skill 对话** / **📊 聊天记录分析** / **🎭 销售陪练** 一键切换。
  - **右栏 · 产物与上下文面板**：结构化展示调研卡、报价单、异议方案、累计客户画像与成交旅程，支持**零外部依赖直出 Word（`.docx`）** 与智能眼镜预览。
- **机会窗口与回应强度量化**：自动识别询价、竞品、交期/库存、索样、项目节点与决策链信号，综合字数平衡、提问比例、轮次比与回复速度计算 `0~100` 回应强度分。
- **朋友关系独立模块**：针对线下拜访与非正式沟通（初始阶段 → 相互了解 → 建立共同利益 → 建立情感联系）提供独立阶段判断与话题战术检查表。
- **知识库闭环与工单回流**：支持上传 CSV / Excel 产品库存报价表、术语表、话术风格指南；未知技术/交期问题一键生成部门工单（支持飞书 / 企微 / 钉钉 Webhook），工单答复后**自动写回知识库**。
- **智能眼镜（HUD）实时辅助**：内置终端模拟与 TCP Socket 行协议推送（支持固定速度 `fixed` 与跟随读速 `follow`），雷鸟或自研 AR 眼镜只需实现轻量接收端即可接入线下会谈实时提示。
- **零代码换行业**：直接修改 `rules/*.json`、`skills/*/SKILL.md` 并上传贵行业产品表/术语表，无需改动 Python 源码即可适配电子元器件、工业自动化、SaaS、医疗器械等任意 ToB 赛道。

---

## 快速开始

### 方式一：下载免安装绿色桌面版（Windows 64 位）

无需安装 Python，前往本仓库右侧 **[Releases](../../releases)** 页面下载最新的 `ToB销售Agent_绿色版_Windows64.zip`，解压后双击 `ToB销售Agent.exe` 即可打开独立桌面窗口（首次运行自动导入示例产品库、术语表与话术风格）。

### 方式二：从源码运行（跨平台 Python 3.9+）

```bash
# 1. 克隆仓库
git clone https://github.com/l772320117-droid/tob-sales-agent.git
cd tob-sales-agent

# 2. （可选）安装 Excel / PDF / Word 知识库上传解析依赖；核心运行与导出 Word 无需安装任何第三方库
pip install -r requirements.txt

# 3. 初始化示例知识库（电容产品库、术语表、销售话术风格）
python -m tob_agent init

# 4. 启动本地 Web 三栏工作台（默认打开 http://127.0.0.1:8000/）
python -m tob_agent web
```

在 Windows 上也可以无地址栏独立软件窗口启动：

```powershell
python -m tob_agent desktop
```

---

## 命令行（CLI）速查

```powershell
python -m tob_agent init                                          # 导入示例产品库、术语库、话术风格
python -m tob_agent analyze -c 王工 -f samples/chat_wechat.txt     # 分析销售对话（不加 -f 可直接粘贴微信/飞书记录，输入 END 结束）
python -m tob_agent friend  -c 王工 -f samples/chat_friend.txt     # 朋友关系模块（独立阶段与战术）
python -m tob_agent live    -c 王工 -f samples/live_meeting.txt    # 模拟线下见面 + 智能眼镜实时提示
```

| 功能模块 | 命令示例 |
|---|---|
| **知识库管理**（产品/库存/报价、术语、话术风格、资料） | `kb add 文件... [--kind products/glossary/style/doc]`，`kb list`，`kb remove`，`kb search` |
| **销售对话全量分析**（阶段+环节+窗口+画像+术语+产品匹配+工单） | `analyze -c 客户 [-f 文件] [--hud] [--mode fixed/follow] [--json]` |
| **朋友关系分析** | `friend -c 客户 [-f 文件] [--hud]` |
| **线下实时辅助**（逐句分析并推送到眼镜） | `live -c 客户 -f 转写文本 [--interval 1] [--mode follow]` |
| **客户档案与历史** | `profile 客户`，`history 客户`，`customers` |
| **部门协同工单**（答复自动写回知识库） | `tickets`，`tickets reply ID "答复"`，`tickets close ID` |
| **行业术语解释** | `explain 术语` |
| **导出 Word 客户画像 / 对话纪要** | `export profile 客户 [-o 文件.docx]`，`export minutes 客户 [-n 最近N次] [--no-raw]` |
| **分析后直接导出 Word** | `analyze ... --export profile minutes`（或 `--export all`） |
| **智能眼镜调试与测速** | `hud demo [--mode follow]`，`hud calibrate`，`hud serve` |
| **Web 工作台 / 独立桌面窗口** | `web [--host 127.0.0.1] [--port 8000] [--no-browser]`，`desktop` |

---

## 大模型配置（可选）

推荐直接在 Web / 桌面界面左下角 **⚙ 设置 → 🤖 大模型** 中选择预设并填入 API Key，支持一键测试连接（配置与密钥仅保存在本机 `data/tob.db`）。

也可通过 `config.json` 与环境变量 `TOB_LLM_API_KEY` 配置：

```powershell
$env:TOB_LLM_API_KEY="你的API_Key"
# DeepSeek:  provider=openai_compatible, base_url=https://api.deepseek.com/v1, model=deepseek-chat
# 通义千问:  provider=openai_compatible, base_url=https://dashscope.aliyuncs.com/compatible-mode/v1, model=qwen-plus
# Gemini:    provider=gemini, model=gemini-2.5-flash
# Claude:    provider=claude, model=claude-sonnet-4-5
```

大模型未配置或网络调用超时时，系统会自动无缝回退到本地规则引擎。

---

## 智能眼镜（HUD）接入协议

眼镜端仅负责轻量显示，全部分析由 Agent 完成：

- `config.json` → `hud.device`：`terminal`（终端模拟）或 `socket`（TCP 推送至外部眼镜端，默认 `127.0.0.1:8765`）。
- **推送协议**（UTF-8，每行一个 JSON）：
  ```json
  {"title": "回应强 · 客户询价", "tips": ["报阶梯价前先确认年用量与交期节点"], "mode": "follow", "cps": 5}
  ```
- 本地联调：终端 1 运行 `python -m tob_agent hud serve`，将 `hud.device` 设为 `socket`，终端 2 运行 `python -m tob_agent analyze -c 王工 -f samples/chat_wechat.txt --hud`。

---

## 打包桌面端与云服务器部署

- **构建 Windows 桌面启动器与免安装绿色发行包**（需安装 `pyinstaller`）：
  ```powershell
  python scripts/build_desktop.py
  ```
- **Linux / VPS 云端一键部署**（支持 Caddy 自动 HTTPS 或 Cloudflare Tunnel 零端口冲突模式，1C1G 即可运行，实现手机与电脑实时同步）：详见 [deploy/README.md](deploy/README.md)。

---

## 目录结构

```text
tob-sales-agent/
├── config.json            # 默认配置文件（大模型 / 眼镜 HUD / 工单路由）
├── requirements.txt       # 可选依赖（仅解析上传的 xlsx/pdf/docx 时需要）
├── run_desktop.py         # 桌面窗口独立启动入口
├── rules/                 # 零代码可编辑规则（销售阶段、朋友阶段、机会窗口、全流程 Pipeline）
├── skills/                # 7 大标准化销售 Skills（含 SKILL.md 与参数定义）
├── samples/               # 示例电容产品库、术语表、话术风格指南与模拟聊天记录
├── scripts/               # Windows 图标生成与桌面双形态打包脚本
├── deploy/                # Linux VPS 一键部署脚本与部署指南
└── tob_agent/             # 核心源码包
    ├── agent.py           # 核心分析编排
    ├── pipeline.py        # 7 环节销售工作台与陪练引擎
    ├── skills.py          # Skill 加载与路由
    ├── insights.py        # 销售习惯追踪与高转化经验蒸馏
    ├── parser.py          # 微信 / 飞书聊天记录解析
    ├── signals.py         # 回应强度评分 + 机会窗口检测
    ├── stage.py           # 客户关系阶段 + 销售环节判定
    ├── friend.py          # 朋友模块阶段与战术检查
    ├── profile.py         # 企业层 / 个人层 / 需求层客户画像
    ├── kb.py              # 知识库检索 + 产品参数匹配 + 术语解释
    ├── tickets.py         # 部门协同工单与 Webhook 推送
    ├── docx_writer.py     # 纯标准库零依赖 .docx 生成器
    ├── export.py          # 客户画像与对话纪要 Word 导出
    ├── hud.py             # 智能眼镜显示（终端模拟 / TCP Socket）
    ├── llm.py             # 多厂商大模型统一适配层
    ├── desktop.py         # 独立桌面应用窗口宿主
    ├── cli.py             # 命令行入口
    └── web/               # 本地 / 云端三栏式 Web 工作台前后端
```

---

## 使用许可（License）

本项目采用 **[非商业个人使用许可协议（Non-Commercial Personal Use License）](LICENSE)** 公开源代码：

- **允许个人使用**：允许个人免费用于学习、学术研究、技术交流与非商业个人使用及修改；
- **禁止公司商用**：未经作者书面授权，**严禁任何公司、企业或商业团队将本软件用于企业内部销售业务、商业硬件/软件集成售卖或付费托管/SaaS 服务**；
- **必须保留署名**：任何复制、修改或分发行为均须完整保留原作者版权声明、项目来源与 [LICENSE](LICENSE) 协议全文。

如需企业内部部署或获取商业使用授权，请通过 GitHub Issues 或作者主页联系获取书面商业许可。
