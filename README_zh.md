<div align="center">

# Kinetic2D Skill (`kinetic2d-creator`)

**将任意单张角色图，通过交互式 AI Agent 工作流共创为 60fps 实时可动的 Live2D 风格 2.5D 资产。**

[English](./README.md) | **简体中文**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![配套工作台](https://img.shields.io/badge/Workbench-kinetic2d--studio-amber.svg)](https://github.com/leozanee/kinetic2d-studio)
[![Skill 版本](https://img.shields.io/badge/Agent_Skills-v1.0.0-emerald.svg)](./skills/kinetic2d-creator/SKILL.md)

[![Kinetic2D 演示预览](https://raw.githubusercontent.com/leozanee/kinetic2d-studio/main/docs/media/showcase-preview.webp)](https://github.com/leozanee/kinetic2d-studio/releases/download/v1.0.0/kinetic2d-showcase-promo.mp4)

*▶ 点击上方动图观看 28 秒 1080p60 完整带声演示视频（[MP4 直链](https://github.com/leozanee/kinetic2d-studio/releases/download/v1.0.0/kinetic2d-showcase-promo.mp4)）。*
*配套实时 WebGL 工作台：**[leozanee/kinetic2d-studio](https://github.com/leozanee/kinetic2d-studio)**。*

</div>

---

## 这是什么？

`kinetic2d-creator` 是一个开箱即用的 **AI Agent Skill**（兼容 Claude Code、Antigravity、Cursor、Codex 与 `skills` CLI），能够把**任意形态**的角色（人形、Q 版、软萌团子、四足宠物、机甲、漂浮品牌吉祥物）从一张参考图或一句描述，逐步产出为：

- **像素锁定的透明分层 PNG**（直通 Alpha、去白边光晕、去封闭空腔、4px 外扩防黑缝）
- **完整的 `rig.json` 绑定契约**（骨骼层级、细分三角网格形变、弹簧物理、表情预设、AEIOU 口型、循环动作）
- **100/100 自动审计通过的 Live2D Cubism 规范分组 PSD**（`export/<id>-cubism.psd`）
- **可选 2.5D 电影级升级**：九宫格光流共享网格转头（`head_morph.json`）、切线空间法线动态打光、校准深度景深虚化
- **一键发布到 [Kinetic2D Studio](https://github.com/leozanee/kinetic2d-studio)**，在浏览器 60fps 实时预览并导出透明 **Animated WebP / APNG / GIF / Sprite Sheet / 透明交互 `<iframe>`**

> **核心思路：** 传统 AI 拆图直接硬抠原图，头发和手臂挡住的底层根本不存在，一动就露馅。本 Skill 基于 **Nano Banana 3** 等支持强像素一致性的图生图模型（或手动供图），先锁定一张干净母版坐标系，再同坐标补全被遮挡底层、表情、口型、多视角和法线/深度图（漂移校验 < 2px），最后用确定性 Python 脚本完成切层、绑骨、打包 PSD 与 11 项自动审计。

---

## 安装方式

### 方式 1：`skills` CLI 一键安装（推荐）

```bash
npx skills add leozanee/kinetic2d-skill
```

### 方式 2：Claude Code / Antigravity / Cursor / Codex 手动安装

```bash
git clone https://github.com/leozanee/kinetic2d-skill.git

# Claude Code 全局安装
cp -r kinetic2d-skill/skills/kinetic2d-creator ~/.claude/skills/

# Antigravity 全局安装
cp -r kinetic2d-skill/skills/kinetic2d-creator ~/.gemini/config/skills/

# 或安装到当前项目
mkdir -p .claude/skills && cp -r kinetic2d-skill/skills/kinetic2d-creator .claude/skills/
```

### 方式 3：下载打包好的 Zip

前往 [Releases](https://github.com/leozanee/kinetic2d-skill/releases/latest) 下载 `kinetic2d-creator-skill.zip`，直接导入你的 Agent 客户端。

---

## 环境依赖

- **Python 3.10+** — 安装一次依赖，或直接用 `uv run` 运行（所有脚本均已内置 [PEP 723](https://peps.python.org/pep-0723/) 依赖头）：
  ```bash
  pip install pillow opencv-python-headless numpy psd-tools scipy
  ```
- **图像编辑/生成能力** — 推荐 Nano Banana 3（Gemini 图像编辑工具/API），也支持用户自备像素对齐图。
- **配套工作台（推荐）** — 本地运行 [leozanee/kinetic2d-studio](https://github.com/leozanee/kinetic2d-studio)（默认 `http://localhost:4173`），或通过 `KINETIC2D_SERVER` 指向你自部署的服务器。

随时执行自检：

```bash
python3 skills/kinetic2d-creator/scripts/doctor.py
```

---

## 使用流程（5 阶段交互共创）

装好后直接发给 Agent 一张角色图，说一句：
> 「帮我把这个角色做成可动 2.5D 资产，导出微信透明表情包和 Cubism PSD。」

Agent 会按 5 个阶段与你协作，每阶段都有确认点与自动化质检闸门：

| 阶段 | 核心产出 | 质检闸门 / 确认点 |
|---|---|---|
| **Stage 0 · 静默自检** | 检查 Python 依赖、出图工具与工作台连通性 | 自动执行 `scripts/doctor.py` |
| **Stage 1 · 简报与形态识别** | 识别 6 类形态（人形 / Q版 / 团子 / 四足 / 机甲 / 漂浮物），最多问 3 个带默认值的白话问题 | 确认 `brief.md` |
| **Stage 2 · 像素锁定多轮出图** | 先锁白底母版，再同坐标生成底层补全、表情、AEIOU 口型、动作关键帧与可选多视角/法线/深度图 | `align_check.py` 严控锚区 MAE < 3.0、漂移 < 1px + 拼图看样 |
| **Stage 3 · 切层、绑骨与 PSD** | 输出白话动效蓝图，脚本切出直通 RGBA 去白边图层，编写 `rig.json` 与可选光流/打光包，打分组 PSD | `audit_rig.py --strict` 冲击 **100/100 满分** |
| **Stage 4 · 发布与视觉 QA** | `publish.py` 一键推送到 Kinetic2D Studio，实测排查接缝、白边、转头重影、关节撕裂、景深糊边五大坑 | 实时 WebGL 视觉验收 |
| **Stage 5 · 成品交付** | 引导导出透明 WebP / APNG / GIF / Sprite Sheet / 透明嵌入 `<iframe>` / Cubism PSD | 输出交付清单 |

---

## 目录结构

```text
skills/kinetic2d-creator/
├── SKILL.md                               # 5 阶段交互共创主流程
├── VERSION                                # 1.0.0
├── references/
│   ├── 10-pixel-locked-art.md             # 像素锁定母版/底层/多视角/法线/深度 Prompt 指南
│   ├── 20-morphology-archetypes.md        # 6 大角色形态的分层、骨骼、网格与物理配方
│   ├── 30-rig-contract.md                 # rig.json / manifest.json / head_morph.json 完整规范
│   └── 40-visual-qa-and-pitfalls.md       # 视觉 QA 清单与全部踩坑排查手册
├── scripts/
│   ├── doctor.py                          # 环境与工作台连通自检
│   ├── align_check.py                     # 锚区 MAE 与像素漂移检测
│   ├── slice_layers.py                    # 去白边、去空腔、4px bleed 直通 RGBA 自动切层
│   ├── build_morph.py                     # 多视角光流共享网格变形包生成
│   ├── build_lighting.py                  # 法线图归一化、高光遮罩与校准深度图生成
│   ├── pack_cubism_psd.py                 # Live2D Cubism 分组 PSD 打包校验
│   ├── audit_rig.py                       # 11 项 0..100 自动审计打分器
│   ├── publish.py                         # 打包上传至 Kinetic2D Studio（支持 --dry-run）
│   └── k2d_imaging.py                     # 通用抠图与去白边工具库
└── templates/
    ├── brief.template.md
    ├── cut_plan.example.json
    ├── rig.skeleton.humanoid.json
    └── rig.skeleton.mascot.json
```

### 环境变量

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `KINETIC2D_SERVER` | `http://localhost:4173` | 目标 [Kinetic2D Studio](https://github.com/leozanee/kinetic2d-studio) 服务地址 |
| `KINETIC2D_TOKEN` | *(空)* | 自部署开启鉴权时的可选 Bearer Token |

---

## 关于演示视频素材说明

顶部展示视频呈现了使用本 Skill + Nano Banana 3 生成 38 层资产并在 [Kinetic2D Studio](https://github.com/leozanee/kinetic2d-studio) 中 60fps 实时交互的完整效果。由于视频里的拳击手原画属于第三方插画作品，本仓库**不分发**其原始素材；欢迎使用任意自有角色体验完整管线，或直接在 [kinetic2d-studio](https://github.com/leozanee/kinetic2d-studio) 中体验内置原创角色 **Kino**。

---

## 开源协议

[MIT](./LICENSE) © 2026 leozanee。Live2D® 与 Cubism® 为 Live2D Inc. 注册商标；本项目为独立开源工具集，支持导出兼容 Cubism 的规范分层 PSD。
