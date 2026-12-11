---
name: kinetic2d-creator
description: Turns any character image or idea (humanoid, chibi, mascot blob, quadruped/pet, mecha, floating object or brand mascot) into a rigged Live2D-style 2.5D animated asset through an interactive 5-stage co-creation loop - pixel-locked AI art passes, layer slicing, rig.json bones/parameters/physics, Cubism PSD packing and audit, publishing to the shared Kinetic2D Studio workbench, and transparent WebP/APNG/GIF/sticker/embed export. Use this skill whenever the user wants to animate a character or mascot, make a Live2D / 2.5D / VTuber model, build animated stickers or 表情包, cut a character into layers, make a Cubism PSD, rig a PNG, or says things like "让这个角色动起来", "做个Live2D", "做动态表情包", "拆图层", "做个透明动图挂件", even if they never say "Kinetic2D".
---

# Kinetic2D Creator · 2.5D 角色共创工作流

把**任意形态**的角色（人形、Q版、软萌团子、四足宠物、机甲、漂浮物/品牌吉祥物）从一张参考图或一句想法，
共创为可实时驱动的 2.5D 网格变形角色（`rig.json` + 分层 PNG + Cubism PSD），发布到 [Kinetic2D Studio](https://github.com/leozanee/kinetic2d-studio) 工作台并导出成品。

> **核心原则：交互共创，不盲目一次性生成。** 每个 Stage 结束都要给用户看产物、拿到确认（或用户说"你决定"）再继续。
> 用户是导演，你是技术总监：问题要少、用大白话、永远带默认值。

## 目录速览（Progressive Disclosure）

| 何时读 | 文件 | 内容 |
|---|---|---|
| Stage 2 | `references/10-pixel-locked-art.md` | 像素锁定多轮出图 prompt、底层补全、法线/深度图 prompt |
| Stage 3 | `references/20-morphology-archetypes.md` | 6 种形态的分层、骨骼、网格密度、物理配方 |
| Stage 3 | `references/30-rig-contract.md` | `rig.json` / `manifest.json` / `head_morph.json` 完整规范 |
| Stage 4 | `references/40-visual-qa-and-pitfalls.md` | 视觉 QA 清单 + 全部踩坑：症状 → 根因 → 修复 |
| 任意 | `templates/` | brief 模板、cut plan 示例、人形/非人形 rig 骨架 |

所有脚本都是 Python 3.10+，均支持 `--help`，路径一律相对于本 skill 目录：`scripts/<name>.py`。

| 脚本 | 用途 |
|---|---|
| `doctor.py` | 环境自检（依赖、出图工具、工作台连通性、版本） |
| `align_check.py` | 变体图与 `base_neutral` 的锚区 MAE / 平移漂移检测（阈值 < 3.0） |
| `slice_layers.py` | 按 cut plan 切出去白边、去空腔、4px bleed 的直通 RGBA 图层 |
| `build_morph.py` | 多视角头部/身体光流形变包 `head_morph.json`（可选） |
| `build_lighting.py` | 归一化法线图、高光遮罩、校准 Z-depth（可选） |
| `pack_cubism_psd.py` | 按 `rig.json` 打包分组 Cubism PSD |
| `audit_rig.py` | 0-100 审计打分并写入 `manifest.json` |
| `publish.py` | 打包 `.zip` 上传到共享工作台，打印分享链接与透明嵌入链接 |

环境变量：`KINETIC2D_SERVER`（默认 `http://localhost:4173`，配套工作台：[kinetic2d-studio](https://github.com/leozanee/kinetic2d-studio)）、可选 `KINETIC2D_TOKEN`。

---

## 角色工作目录（Character Dir）

在用户当前项目下创建 `characters/<characterId>/`（`characterId` 用小写 kebab-case，如 `mochi-cat-01`）：

```
<characterId>/
├── brief.md                 # Stage 1 共创简报
├── .kinetic2d/session.json  # 会话状态（stage、决策、审批记录）
├── reference/               # 用户原图
├── generated/               # 像素锁定的 master、底层、表情、口型、动作、多视角、法线/深度原图
├── layers/                  # 切好的 RGBA 图层（紧裁 + 4px bleed）
├── multiview/               # 可选：多视角切图 + head_morph.json
├── lighting/                # 可选：normal_map / specular_mask / depth_*.png
├── backdrop/                # 可选：场景背景
├── rig.json  manifest.json
└── export/<characterId>-cubism.psd
```

`session.json` 结构（每个 Stage 结束都更新）：

```json
{
  "skillVersion": "1.0.0", "characterId": "mochi-cat-01", "morphology": "quadruped",
  "stage": 2, "destination": "sticker", "canvas": {"width": 1536, "height": 2048},
  "expressions": ["happy", "sleepy", "pout"], "actions": ["tail_wag", "hop"],
  "upgrades": {"multiView": false, "lighting": false, "depthBokeh": false, "backdrop": false},
  "approvals": {"brief": "2026-01-01T10:00:00Z", "art": null, "blueprint": null, "qa": null},
  "notes": []
}
```

---

## Stage 0 · Silent Doctor（静默自检）

```bash
python3 scripts/doctor.py --json
```

- 静默执行，**只在有问题时**告诉用户（一句话 + 修复命令），没问题直接进入 Stage 1。
- 检查：Python ≥ 3.10、Pillow / OpenCV / NumPy / psd-tools / SciPy、出图能力、`$KINETIC2D_SERVER/api/health`、`/api/skill/version`。
- 出图工具：脚本只能检测 API Key 环境变量；**你还要检查自己的工具列表**里是否有图像生成/编辑工具（Nano Banana 3 / Gemini image 等）。都没有时，告诉用户需要提供 Key 或改为"用户自备图"模式。
- 若本地 `VERSION` 与服务器 `/api/skill/version` 不一致：提醒用户更新 skill，但不阻塞流程。
- 工作台不可达：继续本地流程，Stage 4 再提示。缺依赖：给出 `pip install pillow opencv-python-headless numpy psd-tools scipy`。

## Stage 1 · Brief & Morphology Discovery（简报与形态识别 · 交互）

1. 观察参考图（或用户描述），判定形态 `morphology`：
   `humanoid`（正常比例人形）· `chibi`（2-3 头身 Q 版）· `mascot-blob`（无明显四肢的团子/果冻/豆子）·
   `quadruped`（四足/宠物/兽人）· `mecha`（机甲/机器人/硬表面）· `floating-object`（漂浮物/精灵/Logo 吉祥物）。
   拿不准时选更简单的那个，并在简报里说明理由。
2. **最多问 3 个问题**，一次性发出，每个都给出你的推荐默认值（用户回"你决定"就全部用默认）：
   1. **主要用途？** `微信/飞书透明表情包` · `Web或App透明挂件` · `PPT演示动图` · `VTuber实时驱动` · `Cubism PSD 交付`
      （默认：表情包）
   2. **招牌表情 & 微情绪**：根据**这个角色**的性格提出 3-5 个具体建议（例："委屈瘪嘴""得意眯眼""困到点头"），
      不要套用通用模板。
   3. **招牌动作 / 可选升级**：提出 1-3 个符合形态的招牌动作（团子：弹跳挤压；宠物：摇尾巴；机甲：护目镜扫描光；
      漂浮物：上下漂浮+自转），并询问升级项：九宫格多视角转头/转身？法线贴图动态打光？2.5D 景深虚化？自定义场景背景？
      （默认：不加升级，保证首版快速成品）
3. 用 `templates/brief.template.md` 写 `brief.md`，写 `.kinetic2d/session.json`（`stage: 1`），
   **把简报摘要给用户确认**后进入 Stage 2。

用途对技术决策的影响：

| 用途 | 画布 | 关键产出 | 注意 |
|---|---|---|---|
| 表情包 | 1024² ~ 1536×2048 | 表情 + 短循环动作 | 240px 预览也要读得清；动作幅度要大 |
| Web/App 挂件 | 1536×2048 | idle 循环 + 鼠标视线 | 透明嵌入 iframe；关注性能（网格不要过密） |
| PPT 动图 | 1536×2048 | 3-5 秒循环 | APNG/WebP，背景透明 |
| VTuber | ≥ 2048 高 | 完整视线、眨眼、AEIOU 口型、物理 | 参数必须用标准 Cubism Param ID |
| Cubism PSD 交付 | 原画分辨率 | 分组规范 PSD | 审计必须 100/100 |

## Stage 2 · Pixel-Locked Multi-Pass Art Synthesis（像素锁定多轮出图）

**先读 `references/10-pixel-locked-art.md`。** 顺序不可颠倒：

1. **Canonical Master**：生成无遮挡标准母版 `generated/base_neutral.png`——纯白 `#FFFFFF` 背景、正面/微侧、
   四肢/附件与躯干分离、无投影、全身入画、四周留白 ≥ 6%。**先给用户看并确认**，这张图锁定了整个像素网格。
2. **锁定网格**：之后所有图都以 master 为输入图做"编辑"，同尺寸、同构图，只改指定区域。
3. 依次生成：被遮挡底层（underlayers）→ 表情变体 → AEIOU 口型（visemes，若有嘴）→ 招牌动作关键姿态 →
   （可选）多视角转向 → （可选）法线图 & Z-depth 图。
4. 每一批生成后立刻校验：

   ```bash
   python3 scripts/align_check.py --base generated/base_neutral.png generated/*.png \
     --regions generated/regions.json --contact-sheet generated/_contact_sheet.png
   ```

   锚区 MAE ≥ 3.0（0..255）或平移漂移 ≥ 1px 的图一律 **重新生成**，不要手动"凑合"。
5. 把 `_contact_sheet.png` 给用户看，拿到 **"美术通过"** 后记录到 `session.json.approvals.art`。

## Stage 3 · Plain-Language Layer & Bone Blueprint（白话分层骨骼蓝图）

**先读 `references/20-morphology-archetypes.md` 和 `references/30-rig-contract.md`。**

1. 给用户一张**白话蓝图表**，不讲术语，讲"什么会动"：

   | 部件 | 呼吸时 | 转头/转身时 | 情绪反应时 |
   |---|---|---|---|
   | 耳朵（左/右） | 轻微跟随 | 视差偏移更大 | 竖起/耷拉 |
   | 身体 | 上下鼓胀 | 微侧移 | 挤压弹跳 |

   附上层数、骨骼数、物理链数量。用户签字（或"你决定"）后记录 `approvals.blueprint`。
2. 写 cut plan（参考 `templates/cut_plan.example.json`），切图：

   ```bash
   python3 scripts/slice_layers.py --character-dir <dir> --plan <dir>/cut_plan.json --update-rig
   ```

   产出直通 alpha（straight RGBA）、去白边（de-halo）、去封闭空腔（cavity clean）、4px bleed 的紧裁图层。
3. 从 `templates/rig.skeleton.<humanoid|mascot>.json` 起步写 `rig.json`：骨骼、图层、参数、绑定、物理、表情、动作、
   `variantToggle`、`quickActionIds`、`parameterGroups`。
4. 可选升级：

   ```bash
   python3 scripts/build_morph.py --character-dir <dir> --bbox X,Y,W,H --views front=...,left=...,right=... \
     --landmarks <dir>/multiview/landmarks.json --baked head_base,hair_front --overlay eye_l,eye_r,mouth
   python3 scripts/build_lighting.py --character-dir <dir> --normal generated/normal_map_raw.png \
     --depth generated/depth_raw.png --focus-box X,Y,W,H
   ```

5. 打包并审计（目标 **100/100**）：

   ```bash
   python3 scripts/pack_cubism_psd.py --character-dir <dir>
   python3 scripts/audit_rig.py --character-dir <dir> --strict
   ```

   未满分：读输出里每个失败项的 `detail`，对照 `references/40-visual-qa-and-pitfalls.md` 修复后重跑。

## Stage 4 · Interactive Publish & Visual QA Gate（发布与视觉 QA 闸门）

```bash
python3 scripts/publish.py --character-dir <dir>
```

- 上传到 `$KINETIC2D_SERVER/api/characters/import`（`application/zip`），打印在线链接
  `$KINETIC2D_SERVER/?char=<id>` 与透明嵌入链接。请用户打开链接（或你自己用浏览器工具打开）。
- **强制视觉 QA**（逐项过 `references/40-visual-qa-and-pitfalls.md` 的清单）。必查五项：
  1. 接缝缝隙（seam gaps）：默认参数下叠层与 master 无缝一致；极限参数下也无露底。
  2. 白边光晕（white halos）：切到深色/棋盘格背景检查发丝、轮廓、内凹处。
  3. 转向中途鬼影/半透明（mid-turn ghosting）：把 AngleX/AngleY 拖到 ±15° 停住看。
  4. 关节撕裂（joint tearing）：肢体/尾巴/附件旋转到极限，看连接处。
  5. 转头后景深边缘模糊（turned-head bokeh edge blur）：开景深后转头，轮廓应锐利。
- 每发现一个问题：记录到 `session.json.notes` → 修复 → 重新 audit → 重新 publish，直到全部通过并记录 `approvals.qa`。
- 工作台不可达时：用 `publish.py --dry-run` 产出 zip，告诉用户如何手动导入。

## Stage 5 · Product-Ready Export Handoff（成品导出交接）

引导用户打开 `$KINETIC2D_SERVER/?char=<id>`，点击 **Export Animated（导出动图）** 弹窗，按用途选择：

| 用途 | 推荐格式 |
|---|---|
| 微信/飞书表情包 | Transparent GIF（兼容）或 Animated WebP（体积小）；240-480px，≤ 3 秒循环 |
| Web/App 挂件 | Transparent Live Embed `<iframe>`（实时可交互）或 Animated WebP |
| PPT 演示 | APNG（透明 + 全色彩） |
| 游戏/引擎 | Sprite Sheet |
| 美术交付 | Cubism PSD（`export/<id>-cubism.psd`） |

最后给用户一份简短交付清单：在线链接、嵌入代码、导出建议、已知限制、下一步可迭代的升级项。

---

## 硬规则（Hard Rules）

- **不要跳 Stage，不要一次性盲出全部。** 每个 Stage 至少一次用户可见的确认点（"你决定"视为确认）。
- **一切以 master 像素网格为准**：所有图层 `bbox`/`pivot` 都在 canonical canvas 坐标系；默认参数叠层必须无缝复现 master。
- **不要把角色的特有元素写进通用流程**：表情、动作、背景都按 brief 为这个角色量身设计。
- 图层 PNG 必须是 8-bit straight（非预乘）RGBA；导出动图时才做 premultiplied 处理。
- Cubism ID 必须唯一、ASCII、以字母开头（`ArtMeshEarL`、`ArtMeshTailTip`）；参数优先使用标准 Cubism Param ID。
- 用户原图版权与隐私：不上传到工作台以外的任何外部服务，除非用户明确同意。
- 脚本报错时先读错误信息与 `--help`，不要绕过校验（例如调高 `align_check` 阈值来"通过"）。
