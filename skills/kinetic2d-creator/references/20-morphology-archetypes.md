# 20 · Morphology Archetypes（形态原型配方）

每个原型给出：图层分解、骨骼层级、网格密度 `meshGrid`、绑定配方、物理链、推荐表情/动作。
数值基于 1536×2048 画布；画布不同时，像素量按比例缩放（角度、归一化值不变）。

## 通用约定

- **骨骼根链**：`root → body_base(hip) → body(torso) → neck → head`。非人形可省略中间节点，但始终保留 `root`。
- **depth（2.5D 视差）**：`-1.0` 最远（后侧肢体、后发、尾根）… `0` 躯干 … `+1.0` 最近（前发、鼻尖、前伸附件）。
  转头时同一骨骼下的图层按 depth 差产生视差，是"立体感"的主要来源。
- **meshGrid 密度**（cols × rows）：

  | 用途 | 推荐 | 说明 |
  |---|---|---|
  | 刚性小件（饰品、按钮、符号） | 2×2 ~ 4×4 | 只做平移/旋转 |
  | 眼睛、眉、嘴 | 6×4 ~ 8×6 | `squashY`、`arcBend` 需要横向细分 |
  | 脸/头主体 | 12×14 ~ 16×18 | `perspectiveX/Y` 圆柱投影需要密网格 |
  | 躯干 | 10×12 | `breatheExpand` |
  | 头发、尾巴、裙摆、飘带 | 6×10 ~ 8×16 | `swayBottom` 需要纵向细分 |
  | 肢体 | 4×10 | 关节附近需足够行数以免折角 |

  单个角色网格顶点总数建议 < 25k（Web 挂件 < 12k）。
- **标准参数（尽量使用）**：`ParamAngleX/Y/Z`、`ParamBodyAngleX/Y/Z`、`ParamEyeLOpen/ParamEyeROpen`、
  `ParamEyeBallX/Y`、`ParamBrowLY/ParamBrowRY`、`ParamMouthOpenY`、`ParamMouthForm`、`ParamBreath`、
  `ParamHairFront/ParamHairSide/ParamHairBack`（物理输出）。自定义参数用 `Param` 前缀 + PascalCase。
- **呼吸**：`ParamBreath` 0..1 → 躯干 `breatheExpand`；头部 `ty` 随之 -2..-6px；肩/前肢轻微 `ty`。
- **视线**：`ParamEyeBallX/Y` → 虹膜 `tx/ty`（±8~14px），虹膜 `clipTo` 眼白。
- **物理**（`PhysicsRule`）：输入通常是 `ParamAngleX`(权重 0.6~1.0) + `ParamBodyAngleX`(0.4~0.8)，
  输出摆动参数，再由该参数驱动 `swayBottom`/`rotation`。轻柔物（头发、耳朵）`stiffness 60-120, damping 8-14`；
  重物（尾巴、披风）`stiffness 30-60, damping 6-10`；硬件（天线、线缆）`stiffness 150-260, damping 14-22`。

---

## 1. `humanoid`（正常比例人形）

**图层（后 → 前）**：后发 · 后侧肢体 · 腿 · 躯干底层 · 躯干 · 颈 · 前臂/上臂（左右） · 手 · 脸底 · 耳 ·
眼白 · 虹膜（clipTo 眼白） · 上眼睑 · 闭眼 · 眉 · 鼻 · 嘴（闭/开/口型） · 腮红 · 侧发 · 前发 · 前景配件

**骨骼**：
```
root → hip → torso → neck → head
               ├─ arm_l_upper → arm_l_lower → hand_l
               ├─ arm_r_upper → arm_r_lower → hand_r
               └─ (可选) accessory
hip → leg_l / leg_r（全身入镜且需要动腿时）
```

**关键绑定**：
- 头骨骼（参数范围 ±30）：`ParamAngleX → perspectiveX (±0.62)` + `tx (±5px)`、
  `ParamAngleY → perspectiveY (±0.52)` + `ty (+4..-4px)`、`ParamAngleZ → rotation (±10°)`。
  这些是实测稳定值；perspective 超过 ±0.8 会让脸部边缘拉伸明显，大角度请用多视角形变（`build_morph.py`）。
- 脸部件 depth 0.3~0.6，前发 0.8，后发 -0.6 → 转头自然视差。
- 躯干：`ParamBodyAngleX → skewX/tx`，`ParamBreath → breatheExpand`。
- 眨眼：`ParamEyeLOpen 0..1` → 上眼睑 `squashY 1..0` + 闭眼层 `opacity 1..0` + 眼白/虹膜 `opacity 0..1`。
- 嘴：`ParamMouthOpenY` → 开嘴层 opacity；`ParamMouthForm → arcBend`（微笑/撇嘴）。

**物理**：前发、侧发、后发各一条；长发/飘带再加一条低刚度链。
**推荐动作**：idle 呼吸 + 眨眼、点头、挥手（上臂 rotation + 前臂 rotation 相位差）、歪头。

## 2. `chibi`（2-3 头身 Q 版）

与 humanoid 同结构，但：
- 头占画面 45-60%：脸网格加密到 16×18，`perspectiveX` 可放大到 ±0.75（大头更"圆"）。
- 四肢短小：前臂与上臂可合并为单层单骨骼（`arm_l`），网格 3×6。
- 动作夸张：弹跳用躯干 `squashY` + `root.ty`，头部延迟 0.06~0.1s（motion 关键帧错开）。
- 表情更依赖符号层（汗滴、怒筋、星星眼）——作为独立图层用 opacity 开关。

## 3. `mascot-blob`（团子/果冻/豆子/云朵）

**图层**：阴影底（可选）· 身体 · 高光 · 眼（白/瞳/闭） · 嘴 · 腮红 · 附件（叶子/角/小手）· 前景装饰

**骨骼**：
```
root → body → face
          ├─ appendage_l / appendage_r
          └─ top_accessory（头顶叶子/角/呆毛）
```

**关键绑定**：
- 身体是主角：网格 14×14，`ParamBreath → breatheExpand`（幅度比人形大 1.5-2 倍），
  自定义 `ParamSquash (-1..1) → squashY`（±0.18）+ `scaleX`（反向 ±0.12，体积守恒）。
- 面部整体作为 `face` 骨骼的子层，`ParamAngleX → tx (±18px) + perspectiveX (±0.6)`——团子"转头"是脸在身体表面滑动。
- 身体自身 `ParamAngleX → perspectiveX (±0.35)` 与脸同向，制造球体感。

**物理**：头顶附件 1 条（高刚度短摆）；如有长附件再加 1 条。
**推荐动作**：弹跳（squash→stretch→落地 squash，0.6s 循环）、左右摇摆、开心旋转（`rotation ±8°`）、融化/瘫软（`squashY` 0.35）。

## 4. `quadruped`（四足宠物/兽类）

**图层（后 → 前）**：远侧后腿 · 远侧前腿 · 尾巴（根/中/尖，或单层多行网格） · 身体 · 近侧后腿 · 近侧前腿 ·
颈/鬃毛 · 头 · 远侧耳 · 眼/鼻/嘴 · 近侧耳 · 胡须/毛簇

**骨骼**：
```
root → body → neck → head → ear_far / ear_near / jaw
          ├─ leg_front_near / leg_front_far
          ├─ leg_back_near / leg_back_far
          └─ tail_base → tail_mid → tail_tip
```

**关键绑定**：
- 远侧部件 depth -0.4 ~ -0.8，近侧 +0.3 ~ +0.6；正侧视角下 `ParamAngleX` 主要驱动头 `perspectiveX` + 颈 `rotation`。
- 尾巴：自定义 `ParamTailSway (-1..1)` → 每节 `rotation`（±8° / ±12° / ±16° 递增）+ 尾尖 `swayBottom`。
  尾巴分节时每节 pivot 放在与上一节重叠区的中点，重叠 ≥ 12px（防关节撕裂，见 40 号文档）。
- 耳朵：`ParamEarL/R (-1..1) → rotation (±15°)`，情绪用耳朵表达（竖起=警觉，后压=害怕，耷拉=委屈）。
- 呼吸：身体 `breatheExpand` + 腹部方向（下方）幅度更大。

**物理**：尾巴（低刚度长链）、双耳（中刚度）、长毛/鬃毛（可选）。
**推荐动作**：摇尾巴、歪头、竖耳、趴下（身体 `ty` + 腿 `squashY`）、伸懒腰。

## 5. `mecha`（机甲/机器人/硬表面）

**原则**：硬表面**不要软形变**。网格仅用于 perspective 与轻微 skew；外壳只做刚体旋转/平移，避免"果冻铁皮"。

**图层**：背包/推进器 · 远侧臂 · 躯干内骨架（关节可见处）· 胸甲 · 腰 · 头盔 · 面罩/护目镜 · 发光件（eyes / visor glow，
`blendMode: "screen"`）· 近侧臂（肩甲/上臂/前臂/手）· 天线/线缆

**骨骼**：
```
root → pelvis → chest → neck → head → visor / antenna_l / antenna_r
                   ├─ shoulder_l → arm_l_upper → arm_l_lower → hand_l
                   ├─ shoulder_r → ...
                   └─ backpack → thruster_l / thruster_r
```

**关键绑定**：
- 外壳网格 2×2 ~ 6×6；只有线缆/布料/软管用 8×12 以上 + `swayBottom`。
- 关节处放"内骨架"底层（被外壳遮住的圆形关节件），旋转时外壳下露出的是关节而不是空洞。
- 发光：自定义 `ParamGlow (0..1) → opacity`；扫描线：`ParamScan → ty`（clipTo 护目镜）。
- 呼吸改为"待机伺服"：`ParamBreath → ty (±2px)` 于胸甲 + 推进器 `opacity` 微闪。

**物理**：天线（高刚度）、线缆/飘带（低刚度）。
**推荐动作**：扫描（护目镜光带扫过）、启动（发光从 0 到 1 + 轻微后坐）、待机伺服抖动、挥手。

## 6. `floating-object`（漂浮物/精灵/品牌 Logo 吉祥物）

**图层**：光晕/投影（`blendMode: "screen"` 或 `multiply`）· 主体背面 · 主体 · 主体高光 · 表情（如有）·
环绕件（光环、碎片、星点）各自独立层

**骨骼**：
```
root → float（整体漂浮）→ core（主体）→ face（如有）
                     └─ orbit_1 / orbit_2 / ...（环绕件，各自 pivot 在主体中心）
```

**关键绑定**：
- 漂浮：自定义 `ParamFloat (-1..1) → float.ty (±16px)`，idle motion 2-3 秒正弦循环；
  投影层反向 `scaleX`（主体越高投影越小、越淡）。
- 自转错觉：`ParamAngleX → core.perspectiveX (±0.5)` + 高光层 `tx` 反向（高光不随主体转，显得立体）。
- 环绕件：`ParamOrbit (0..1) → rotation (0..360)`，深度按位置设置前后两层（同一环拆成 front/back 两张图）。
- Logo 吉祥物：**品牌形状不能形变**——主体只允许整体刚体变换 + 很小的 `perspectiveX (≤0.25)`。

**物理**：飘带/尾焰（低刚度）；环绕件可用物理输出制造滞后感。
**推荐动作**：漂浮循环、点亮（发光 + 缩放 1.0→1.06）、旋转展示、惊讶弹跳。

---

## 蓝图表模板（Stage 3 给用户看的白话版）

| 部件 | 图层数 | 呼吸时 | 转头/转身时 | 情绪/动作时 | 物理摆动 |
|---|---|---|---|---|---|
| 例：耳朵 | 2 | 轻微跟随 | 远侧耳视差更大 | 竖起 / 耷拉 | 有（中等弹性） |

表格之后一句话总结：`共 N 个图层、M 根骨骼、K 条物理链；预计可做的表情：…；招牌动作：…`。
