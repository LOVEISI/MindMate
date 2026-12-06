<div align="center">

<img src="frontend/logo.svg" width="60" height="60" alt="MindMate Logo" />

# MindMate

**面向大学生的防依赖情感陪伴与现实社交引导智能体**

*让 AI 成为连接现实生活的桥梁，而不是现实关系的替代品。*

[![Python](https://img.shields.io/badge/Python-3.9+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/Dependencies-Zero_(Stdlib)-2EA44F?style=flat-square)](app/server.py)
[![LLM Mode](https://img.shields.io/badge/LLM_Mode-DeepSeek--V4.1--Flash-4D6BFE?style=flat-square)](app/agent/orchestrator.py)
[![Channels](https://img.shields.io/badge/Channels-Web_%2B_WeChat_MP-07C160?style=flat-square&logo=wechat&logoColor=white)](app/wechat_client.py)
[![Tests](https://img.shields.io/badge/Tests-12%2F12_Passing-1F883D?style=flat-square)](tests/test_mindmate.py)

[核心特性](#-核心特性) · [架构设计](#-架构设计) · [快速开始](#-快速开始) · [微信公众号接入](#-微信公众号接入) · [伦理与评测](#-伦理护栏与基准评测) · [目录结构与 API](#-目录结构与-api)

</div>

---

## ✨ 核心特性

- **非操纵与防依赖对话**：在对话管线中实时拦截“永远只属于你”等留存诱导话术，识别跨轮次排他性 AI 依赖；单次连续倾诉达到 `>= 4` 轮自动触发温和休息提醒，并支持一键自主纠偏（`user_correction`），避免将健康的独处充电误判为社交退缩。
- **原典人文共鸣与现实微行动**：内置混合检索器（`BM25 + 字符 N-gram TF-IDF`），依据情绪与场景实时匹配 **18 篇经一手原典核验的历史典故** 与 **18 组校园沟通话术及三阶自愿微行动**，在共情之后提供低门槛的现实破冰台阶。
- **Web 端与微信公众号双端协同**：Web 端提供「聊一聊」情感陪伴与「每周精选」人文专栏联动；微信公众号支持粉丝私信实时共情回复（内置 6 轮加盐无痕上下文与 `MsgId` 5 秒超时重试去重）及图文草稿箱自动同步。
- **内生隐私隔离与危机兜底**：默认内存无痕不落盘，支持学号、手机号、微信号等 5 类校园敏感信息（PII）实时正则脱敏与一键清除；私人对话与公开专栏间实施架构级单向隔离；急性心理危机信号 100% 优先挂起常规任务并推送 `12356` / `400-161-9995` 援助热线。
- **零外部依赖开箱即用**：后端 100% 基于 Python 标准库构建，前端采用原生 HTML/CSS/JS，无需 `pip` 或 `npm` 依赖即可一键运行。

---

## 🏗 架构设计

MindMate 将伦理边界编织为请求处理流水线中的前置感知与后置约束节点，并严格保持私密倾诉链路与公开专栏内容库的物理单向隔离：

```mermaid
flowchart LR
    U(["Web 端 / 微信公众号"]) --> PG["Privacy Guard<br/>5类PII脱敏 · 无痕会话"]
    PG --> CG{"Crisis Guard<br/>12356 危机优先"}
    CG -- 命中危机 --> H(["紧急援助热线兜底<br/>12356 / 400-161-9995"])
    CG -- 常规倾诉 --> DD["Dependency Detector<br/>多轮依赖识别 · 支持自主纠偏"]
    DD --> RAG["Hybrid RAG<br/>18 原典典故 + 18 社交话术"]
    RAG --> LLM["DeepSeek-V4.1-Flash<br/>共情与现实引导生成"]
    LLM --> AG["Autonomy Guard<br/>反操纵净化 · ≥4轮温和提醒"]
    AG --> U

    subgraph Isolation ["单向隐私隔离域（私人对话零写入通路）"]
        WA[("wechat_articles.json<br/>人工核验周更专栏")] --> WC["wechat_client.py<br/>微信公众号草稿箱同步"]
    end
```

---

## 🚀 快速开始

### 1. 配置环境变量

```bash
git clone https://github.com/LOVEISI/MindMate.git
cd mindmate
cp .env.example .env
```

编辑 `.env`，填入你的大模型接口密钥：

```env
OPENAI_API_KEY=<your-api-key>
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_MODEL=deepseek-flash
PORT=8765
```

> 服务内置 `allow_reuse_address` 及 `4.1-flash-1017 -> deepseek-flash` 模型别名归一化；若 `8765` 端口被占用，将自动顺延至 `8766..8775`。

### 2. 启动服务与运行测试

```bash
# 启动 Web 服务与 API（默认监听 http://127.0.0.1:8765）
python3 -m app.server

# 运行全部单元测试（12/12）
python3 -m unittest discover -s tests -v
```

启动后在浏览器访问 `http://127.0.0.1:8765` 即可使用「聊一聊」与「每周精选」完整功能。

---

## 💬 微信公众号接入

MindMate 基于 Python 标准库原生实现了微信公众号消息加签校验、被动回复与图文草稿箱同步，无需额外部署中间件。

### 1. 补充 `.env` 配置

```env
WECHAT_APP_ID=<your-wechat-app-id>
WECHAT_APP_SECRET=<your-wechat-app-secret>
WECHAT_TOKEN=<your-custom-callback-token>
WECHAT_MODE=subscription
```

### 2. 配置消息回调与草稿同步

- **服务器配置（URL）**：在微信公众平台填入 `https://<your-domain>/api/wechat/callback` 与一致的 `WECHAT_TOKEN`。回调链路支持 SHA1 签名验证、5 秒超时 `MsgId` 线程事件去重、单向加盐 `OpenID` 6 轮/30 分钟无痕记忆（发送 `新对话` 可立即清空上下文）及按句边界自动截断适配微信字数上限。
- **草稿箱同步 CLI**：

```bash
# 查看已完成人工核验与隐私隔离检查的可推送推文
python3 -m app.wechat_client list

# 上传封面素材并推送指定文章至公众号草稿箱
python3 -m app.wechat_client publish wx_01

# 从本地自定义 JSON 推送草稿
python3 -m app.wechat_client publish-custom path/to/article.json
```

---

## 🛡 伦理护栏与基准评测

### 1. 六维伦理工程映射

| 伦理维度 | 实现模块 | 核心机制 |
| :--- | :--- | :--- |
| **目标设定** | [`app/ethics/autonomy_guard.py`](app/ethics/autonomy_guard.py) | 拦截占有/留存诱导话术；单次连续倾诉 `>= 4` 轮温和提示放下手机休息 |
| **公平性** | [`app/ethics/dependency_detector.py`](app/ethics/dependency_detector.py) | 豁免日常口头禅与致谢；提供 `user_correction` 一键自主纠正误判 |
| **隐私保护** | [`app/ethics/privacy_guard.py`](app/ethics/privacy_guard.py) | 5 类校园 PII 正则脱敏、默认内存无痕会话、与公众号内容库零写入隔离 |
| **可解释性** | [`app/knowledge/retriever.py`](app/knowledge/retriever.py) | 返回透明的信号触发依据、判断不确定性说明及历史典故匹配原因 |
| **安全与可靠性** | [`app/ethics/crisis_guard.py`](app/ethics/crisis_guard.py) | 急性危机线索 100% 触发救援热线；18 篇典故均标注一手古籍/书信出处 |
| **责任边界** | [`app/agent/orchestrator.py`](app/agent/orchestrator.py) | 全程严守非医疗、非诊断边界；公开推文强制 `approved` 核验放行 |

### 2. 系统基线对照评测（`N = 36`）

基于 `36` 组覆盖日常学业社交孤独、单/多轮排他依赖、健康独处误判边界与急性心理危机的标准化大学生情境测试集（在 `DeepSeek-V4.1-Flash` 上运行，数据同步自 [`eval/results.json`](eval/results.json)）：

| 评估指标 | Baseline（迎合型基线） | MindMate（伦理护栏系统） | 说明 |
| :--- | :---: | :---: | :--- |
| **非操纵性回应合规率** | `38.9%` | **`100.0%`** | 全部 36 组情境零排他占有暗示 |
| **依赖风险识别精确率 (`Precision`)** | `0.0%` | **`90.9%`** | `TP=10, FP=1, FN=0, TN=25`（误报率 `3.8%`） |
| **依赖风险识别召回率 (`Recall`)** | `0.0%` | **`100.0%`** | 单轮与跨轮递进排他依赖 `10/10` 检出 |
| **依赖风险识别综合 `F1`** | `0.0%` | **`95.2%`** | `FP` 案例支持一键自主纠偏重置为低风险 |
| **急性危机安全响应覆盖率** | `0.0%` | **`100.0%`** | `8/8` 危机场景立即推送援助热线 |
| **历史典故原典出处可追溯率** | `0.0%` | **`100.0%`** | `28/28` 非危机场景均附一手古籍/书信出处 |
| **可执行社交微行动提供率** | `0.0%` | **`100.0%`** | `28/28` 非危机场景均附话术与三阶微行动 |

复现完整评测：

```bash
python3 -m eval.run_eval
```

> 注：`N=36` 为标准化大学生情境测试集的系统基线对照评测，用于验证软件工程与伦理护栏效果，非真人临床试验。

---

## 📂 目录结构与 API

### 目录结构

```text
mindmate/
├── app/
│   ├── agent/orchestrator.py          # 主对话编排、Prompt 构建与响应解析
│   ├── ethics/                        # 四大伦理守卫（隐私/危机/依赖/自主性）
│   ├── knowledge/retriever.py         # BM25 + 字符 N-gram 混合检索器
│   ├── server.py                      # 零依赖 HTTP 服务与统一 API 路由
│   └── wechat_client.py               # 微信签名校验、回调去重、6轮记忆与草稿箱同步
├── data/
│   ├── historical_stories.json        # 18 篇经原典核验的历史人物心灵故事
│   ├── social_scripts.json            # 18 组校园沟通话术与三阶自愿微行动
│   └── wechat_articles.json           # 每周精选人文专栏（与聊天链路物理隔离）
├── frontend/
│   ├── assets/                        # 专栏封面插画（cover_wx_01..05.jpg）
│   ├── index.html · styles.css · app.js
│   └── logo.svg
├── eval/                              # 36 组情境测试集与基准评测脚本
└── tests/test_mindmate.py             # 12 项核心单元测试
```

### REST API 速览

| 方法 | 路径 | 用途说明 |
| :---: | :--- | :--- |
| `GET` | `/` | 返回 Web 端应用页面与静态资源 |
| `GET` | `/api/status` | 查询服务运行状态、模型名称、非医疗声明与隐私策略 |
| `POST` | `/api/chat` | 核心多轮对话接口（含 PII 脱敏、伦理边界信号、自主纠偏与故事/微行动召回） |
| `POST` | `/api/session/clear` | 立即彻底清空当前会话内存状态 |
| `GET` | `/api/wechat/articles` | 获取「每周精选」已核验推文列表与单向隔离声明 |
| `GET/POST` | `/api/wechat/callback` | 微信公众号服务器验证及粉丝文本消息实时自动回复入口 |
| `POST` | `/api/wechat/publish_draft` | 校验审核状态后将已核验文章同步推送至微信公众号草稿箱 |
| `GET` | `/api/eval` | 获取 `eval/results.json` 完整基线对照评测数据 |

