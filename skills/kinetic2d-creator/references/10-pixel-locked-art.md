# 10 · Pixel-Locked Multi-Pass Art Synthesis（像素锁定多轮出图）

适用于 Nano Banana 3 / Gemini image 等支持"输入图 + 文字编辑"的模型。核心思想：
**只生成一次构图（master），之后的每一张图都是对 master 的局部编辑**，从而让所有变体共享同一个像素网格，
切出来的图层天然对齐，无需手工配准。

## 0. 全局规则

| 规则 | 原因 |
|---|---|
| 所有图同一尺寸（等于 `rig.json.canvas`），同一取景、同一相机 | 图层 `bbox` 直接用 canonical 坐标，不做任何缩放 |
| 背景纯白 `#FFFFFF`、无地面投影、无渐变、无纹理 | `extract_fg_alpha` 依赖与边界连通的白色背景做抠图 |
| 平光（flat studio light），无强烈方向光、无环境遮蔽阴影落在背景上 | 动态打光由 `normal_map` 负责；烘焙阴影转动时会"贴脸" |
| 线稿/轮廓清晰，避免发光边、柔焦、景深 | 柔边会在去白边时变成半透明脏边 |
| 每次编辑只描述**一个**改动区域，并明确"其余像素保持完全一致" | 多点改动会让模型重绘整张图 → 漂移 |
| 输出 PNG（无损）。JPEG 会引入 1-2 的 MAE 噪声 | `align_check` 阈值是 3.0 |

## 1. Pass 1 · Canonical Master（标准母版）

目标：**无遮挡**——所有会独立运动的部件互不遮挡（或遮挡最少），便于切层与补底。

通用 prompt 骨架（中英双语任选，英文对模型更稳定）：

```
Full-body character illustration of <角色一句话描述 + 关键配色 + 关键配件>.
Canonical rigging master sheet: front-facing (or 3/4 if the design requires), neutral relaxed expression,
eyes open looking at the viewer, mouth closed.
Pose: <形态专属姿势，见下表>, every movable part clearly separated from the body with visible gaps,
no part overlapping the face.
Pure flat white #FFFFFF background, no floor, no cast shadow, no vignette, no text, no watermark.
Even flat studio lighting, crisp clean outlines, consistent line weight.
Whole character fully inside the frame with at least 6% empty margin on every side.
Canvas <W>x<H>, character centered.
```

形态专属姿势：

| morphology | 姿势要求 |
|---|---|
| humanoid / chibi | A-pose，双臂离开躯干约 20-30°，手指自然张开（**避免握拳/手指围成封闭圈**），双腿微分 |
| mascot-blob | 正面、身体对称、短小附肢（手/角/叶子）不贴身 |
| quadruped | 正侧或 3/4 侧，四肢全部可见不交叠，尾巴向外伸展不贴身，耳朵竖直 |
| mecha | 正面，关节处可见分件缝，武器/背包/天线不遮挡主体 |
| floating-object | 正面主体 + 附属漂浮件（光环、碎片、粒子）与主体留出空隙 |

**审批点**：master 必须先给用户确认。后面的全部工作都锁死在这张图上。

## 2. Pass 2 · Occluded Underlayers（被遮挡底层补全）

运动时会露出来的区域，必须预先补画。每张底层图 = master 去掉遮挡物后补全被遮部分。

通用编辑 prompt：

```
Edit the input image. Remove <遮挡物> completely and paint the <被遮挡部位> underneath it,
continuing its existing shape, colors, shading and outline naturally.
Keep EVERY other pixel identical to the input: same size, same position, same pose, same colors,
same line art, same white background. Do not move, resize, redraw or restyle anything else.
```

常见底层清单（按形态选取）：

| 底层文件 | 遮挡物 → 补全 | 用途 |
|---|---|---|
| `underlayer_face_clean` | 前发/刘海 → 额头、眉毛完整 | 刘海摆动时不露空 |
| `underlayer_eye_sclera` | 虹膜/瞳孔 → 完整眼白 | 虹膜在眼白内移动 + `clipTo` 裁切 |
| `underlayer_mouth_cavity` | 闭合嘴唇 → 口腔（深色内腔 + 牙/舌） | 张嘴时内腔 |
| `underlayer_body_core` | 头/颈/手臂/前肢 → 完整躯干、肩窝圆润 | 转头/抬臂时躯干不露洞 |
| `underlayer_back_limbs` | 前景肢体 → 后侧肢体完整 | 四足/机甲的远侧腿 |
| `underlayer_tail_root` | 尾巴/披风 → 臀部或背部 | 尾巴大幅摆动 |

规则：
- 补全要**超出**原遮挡边界 15-30px（以 1536 宽画布计），给 4px bleed 和形变留余量。
- 底层只补形状，不加新元素、不改光影方向。
- 对称部位（左右眼、左右耳）可以一次编辑同时补，但必须验证两边都对齐。

## 3. Pass 3 · Expressions & Micro-Moods（表情与微情绪）

每个表情一张图，只改脸部局部（眼、眉、嘴、腮红、汗滴/符号等特效）：

```
Edit the input image. Change ONLY the facial expression to "<表情名>": <眼睛怎么变>, <眉毛怎么变>, <嘴怎么变>,
<可选：腮红/泪滴/符号特效位置>. Keep the head outline, hair, body, pose, colors, line art and white background
pixel-identical to the input. Same image size.
```

通用必备变体（有对应部件时）：
- `variant_eyes_closed`：双眼自然闭合（弧线），用于眨眼。
- `variant_eyes_squint`：半眯（开心/疑惑共用）。
- 3-5 个角色专属表情（来自 brief）。表情用**参数组合**实现时，只需提供新增部件（例如特殊嘴型、符号特效）。

无脸角色（部分 floating-object / mecha）：用"灯光状态/屏幕图案/护目镜光带"代替表情，同样按局部编辑生成。

## 4. Pass 4 · AEIOU Visemes（口型）

用于麦克风实时口型（Web Audio）与 VTuber。每张只改嘴：

| 文件 | 口型描述 |
|---|---|
| `viseme_a` | 大张口，下颌下移，可见上排牙与舌 |
| `viseme_i` | 嘴角向两侧拉伸，齿缝窄 |
| `viseme_u` | 嘴唇前突成小圆 |
| `viseme_e` | 中等张开，横向略宽 |
| `viseme_o` | 圆形中等张开 |

动物/团子形态可简化为 `closed / half / open` 三档；无嘴形态跳过本 Pass。

## 5. Pass 5 · Signature Action Keyframes（招牌动作关键姿态）

只为**无法用网格形变表达**的姿态生成新图（例如手部换成另一个手势、道具出现、翅膀展开）。
这类姿态在 rig 中作为 `variantToggle` 的 B 组图层（或单独的可见性切换图层）。

```
Edit the input image. Change ONLY <部位> into <新姿态描述>. The rest of the character - head, face,
body, other limbs, colors, outline and white background - must stay pixel-identical. Same image size.
Keep the changed part fully separated from the face and body where possible (no new overlaps).
```

能用骨骼旋转 + 网格形变实现的动作（点头、摇尾巴、弹跳、挥手）**不要出图**。

## 6. Pass 6 (可选) · Multi-View Turns（多视角 4 向 / 9 宫格）

用于大角度转头/转身（`build_morph.py`）。只改目标区域（通常是头部），身体保持不变：

```
Edit the input image. Rotate ONLY the <head / upper body> to face <15-25 degrees to the character's left /
right / slightly up / slightly down>, as a true 3D turn of the same design (same proportions, same hairstyle,
same colors, same line weight). Keep the neck base position, body, pose and white background pixel-identical.
```

- 4 向：`view_left` `view_right` `view_up` `view_down`；9 宫格再加四个对角 `view_up_left` 等。
- 转角宁小勿大（15-25°），过大时光流无法建立对应关系。
- 每个视角需标注同序号的关键点（眼、鼻/口、下巴、两侧轮廓、头顶），写入 `multiview/landmarks.json`。

## 7. Pass 7 (可选) · Normal Map & Z-Depth Map（法线图与深度图）

**Normal map prompt：**

```
Convert the input character illustration into an OpenGL tangent-space normal map of the same character,
same size and exact same silhouette and position. Encoding: red = surface facing right (+X),
green = surface facing up (+Y), blue = facing the viewer (+Z). Flat areas facing the viewer are #8080FF.
Smooth rounded volumes for the body and head; fine detail for hair strands, folds and panel lines.
No lighting, no shading, no outline color, no text. Background filled with flat #8080FF.
```

**Z-depth prompt：**

```
Convert the input character illustration into a grayscale depth map of the same character, same size and
exact same silhouette and position. White = closest to the viewer, darker = farther away. Smooth continuous
gradients following the 3D volume; parts reaching toward the viewer are brightest. Background pure black #000000.
No outlines, no texture, no shading, no text.
```

生成后必须用 `build_lighting.py` 后处理：单位化法线、轮廓外置为 `(0,0,1)`、深度按 `--focus-box` 校准，
轮廓外深度严格为 0。

## 8. Anchor Verification（锚区校验）

`align_check.py` 对每张变体：
1. 尺寸必须与 base 一致；
2. 用相位相关（phase correlation）测整体平移，|shift| ≥ 1px 判 FAIL；
3. 在**锚区**（= 全图减去该变体被允许改动的区域）计算 MAE（0..255），≥ 3.0 判 FAIL。

`regions.json`：声明每个变体允许改动的矩形 `[x, y, w, h]`（canonical 坐标），`"*"` 对所有变体生效：

```json
{
  "*": [],
  "variant_eyes_closed": [[600, 520, 360, 120]],
  "viseme_*": [[660, 700, 220, 140]],
  "underlayer_body_core": [[380, 300, 780, 1100]]
}
```

**FAIL 的处理顺序**：
1. 重新生成（强调 "pixel-identical / same size / do not redraw"），通常 1-3 次可通过；
2. 若只是整数像素平移且 ≤ 2px、锚区内容一致：允许按 `align_check.py` 输出的 `suggestedIntegerShift` 平移校正后**重新检查**；
3. 仍然失败：缩小该次编辑的范围（拆成两次编辑），或者把变化部位单独生成后作为独立图层贴回。

永远不要调高阈值来让它通过。
