# 30 · Rig Contract（`rig.json` / `manifest.json` / `head_morph.json` 规范）

Kinetic2D Studio 工作台按本规范加载角色。所有坐标都是 **canonical canvas 像素坐标**（原点左上，y 向下）。
`publish.py` 上传前、`audit_rig.py` 打分时都会按本规范校验。

## 1. `rig.json`

```ts
interface RigDocument {
  version: "1.0";
  characterId: string;            // 小写 kebab-case，与目录名一致
  name: string;                   // 展示名
  subtitle?: string;
  canvas: { width: number; height: number };   // = master 图尺寸
  bones: RigBone[];
  layers: RigLayer[];
  parameters: RigParameter[];
  physics: PhysicsRule[];
  expressions: ExpressionPreset[];
  motions: MotionClip[];

  // ---- Studio 升级字段（均可选） ----
  variantToggle?: RigVariantToggle; // A/B 或多形态姿态切换按钮
  quickActionIds?: string[];        // 左侧栏快捷动作按钮：motion 的 id（建议 2~4 个）
  parameterGroups?: string[];       // 参数分组显示顺序，例 ["Head","Eyes","Brows","Mouth","Body","Action","Physics"]
  creator?: string;                 // 作者/同事署名（可选）
  archetype?: string;               // 形态原型标签（可选）
  multiViewHead?: string;         // 相对路径，如 "multiview/head_morph.json"
  lighting?: RigLightingAssets;
  backdropImage?: string;         // 相对路径，如 "backdrop/scene.png"
}
```

### 1.1 Bones

```ts
interface RigBone {
  id: string;                     // snake_case，唯一
  name: string;
  parentId: string | null;        // 恰好一个 root（parentId = null）；不允许环
  pivot: { x: number; y: number };// canonical 坐标；旋转/缩放中心（关节位置）
  bindings: ParameterBinding[];   // 作用于整条子树
}
```

### 1.2 Layers

```ts
interface RigLayer {
  id: string;                     // snake_case，唯一，= 文件名
  cubismId: string;               // ASCII、唯一、字母开头，例 "ArtMeshEarL"
  name: string;
  group: string;                  // Cubism PSD 文件夹，例 "Face", "Eyes_L", "Body", "Tail"
  src: string;                    // "layers/<id>.png"
  zIndex: number;                 // 绘制顺序，越大越靠前；建议步长 10 便于插入
  depth: number;                  // -1..+1 视差深度
  bbox: { x: number; y: number; width: number; height: number }; // = PNG 实际尺寸与位置
  pivot: { x: number; y: number };
  boneId: string;
  clipTo?: string;                // 作为 alpha 遮罩的图层 id（遮罩层 zIndex 必须更小）
  meshGrid: [number, number];     // [cols, rows]
  defaultVisible: boolean;
  defaultOpacity?: number;        // 0..1
  blendMode?: "normal" | "multiply" | "screen";
  stanceGroup?: "always" | "relaxed" | "guard";
  bindings: ParameterBinding[];
}
```

`stanceGroup` 是引擎保留的**槽位令牌**（历史命名，与语义无关）：
- `"always"`（默认）：两种姿态都显示；
- `"relaxed"`：**姿态 A**（默认姿态）的图层；
- `"guard"`：**姿态 B**（`variantToggle` 打开时）的图层。

用户看到的名称由 `variantToggle.labels` 决定，例如 A = "收起翅膀"、B = "展开翅膀"。

### 1.3 Parameters & Bindings

```ts
interface RigParameter {
  id: string;                     // 标准 Cubism ID 优先（ParamAngleX…），自定义用 Param + PascalCase
  name: string;
  group: string;                  // 自由分组名，默认可用 "Head" | "Eyes" | "Brows" | "Mouth" | "Body" | "Action" | "Physics"
  min: number; max: number; default: number; step?: number;
}

interface ParameterBinding {
  param: string;
  property: "tx" | "ty" | "rotation" | "scaleX" | "scaleY" | "opacity" | "skewX" | "skewY"
          | "perspectiveX" | "perspectiveY" | "breatheExpand" | "swayBottom" | "squashY" | "arcBend";
  inputRange: [number, number];
  outputRange: [number, number];
  easing?: "linear" | "smooth" | "easeIn" | "easeOut";
}
```

`group` 是固定的 7 个槽位；`"Combat"` 槽位用于**招牌动作类参数**，通过 `parameterGroups` 改显示名：

```ts
interface ParameterGroupLabel { id: RigParameter["group"]; label: string; order?: number; hidden?: boolean }
// 例：[{ "id": "Combat", "label": "Action · 动作" }, { "id": "Physics", "label": "Physics · 物理", "hidden": true }]
```

绑定单位语义（引擎 `RigEvaluator` 实际解释方式）：

| property | 单位 | 说明 |
|---|---|---|
| `tx` `ty` | canonical 像素，叠加 | |
| `rotation` | 度，绕 owner pivot，叠加 | |
| `scaleX` `scaleY` | 乘法因子（中性 1）；默认参数处求值≈0 时视为增量 | |
| `opacity` | 乘法 0..1 | 用于表情/口型/闭眼层切换 |
| `skewX` `skewY` | \|output\| > 1 视为度，否则为剪切因子 | |
| `perspectiveX/Y` | 归一化转向，1.0 = 30° 偏航/俯仰；范围 > 1.5 视为度 | 圆柱投影 + depth 视差 |
| `breatheExpand` | 0..1 吸气量 | 躯干中段外扩 |
| `swayBottom` | 底行横向像素；±1.5 以内按区域高度归一化 | 头发/尾巴/飘带 |
| `squashY` | 0..1 向 pivot 压扁 | 眨眼、团子挤压 |
| `arcBend` | 抛物线弯曲像素（+ 两端上翘 = 笑）；±1.5 以内归一化 | 嘴角、眼睑弧度 |

### 1.4 Physics / Expressions / Motions

```ts
interface PhysicsRule {
  id: string; name: string;
  inputParams: { param: string; weight: number }[];
  outputParam: string;            // 必须是已声明参数，通常在 "Physics" 组
  stiffness: number;              // 30..260
  damping: number;                // 6..22
  scale: number; min: number; max: number;
}

interface ExpressionPreset {
  id: string; name: string; hotkey?: string; description?: string;
  params: Record<string, number>; // 只写与默认值不同的参数
}

interface MotionClip {
  id: string; name: string;
  duration: number;               // 秒
  loop: boolean;
  category: "idle" | "action" | "reaction" | "emote" | string;
  keyframes: { time: number; params: Record<string, number>; easing?: "linear" | "smooth" | "easeOut" | "easeInOut" }[];
}
```

循环动作：首尾关键帧参数必须相同，否则循环点会跳。至少提供一个 `loop: true` 的 `idle`。

### 1.5 `variantToggle`

```ts
interface RigVariantOption {
  id: string;                     // 唯一标识，例 "folded" / "spread"
  label: string;                  // 按钮展示名，例 "收起翅膀" / "展开翅膀"
  value: number;                  // 选中时写入该参数的数值，如 0 或 1
}

interface RigVariantToggle {
  label: string;                  // 区块标题，例 "Wings · 展翅" 或 "Stance"
  param: string;                  // 被驱动的参数 id（须在 parameters 中声明）
  options: RigVariantOption[];    // 2 个及以上可切换姿态
}
```

### 1.6 `lighting`

```ts
interface RigLightingAssets {
  normalMap: string;              // "lighting/normal_map.png"，canvas 尺寸，单位化，轮廓外 = (128,128,255)
  specularMask: string;           // R = 光泽，G = 湿润/特效高光，B = 轮廓光
  depthMapBase?: string;          // 姿态 A 的深度：白近黑远，轮廓外严格为 0
  depthMapGuard?: string;         // 姿态 B 的深度（槽位令牌同 stanceGroup）
}
```

## 2. `head_morph.json`（多视角光流形变包，可选）

```ts
interface HeadMorphBundle {
  version: "1.0";
  boneId: string;                 // 承载形变的骨骼，例 "head"（也可以是 "body" 做转身）
  bbox: { x: number; y: number; width: number; height: number };  // 所有视角共用的区域
  meshGrid: [number, number];     // [cols, rows]，通常 22×26
  frontSrc: string;               // "multiview/head_front.png"（bbox 尺寸 RGBA）
  views: Partial<Record<
    "left" | "right" | "up" | "down" | "up_left" | "up_right" | "down_left" | "down_right",
    { src: string; fwdFlow: number[]; revFlow: number[] }
  >>;
  bakedLayers?: string[];         // 已经画进视角图里的图层 id：形变激活时隐藏
  overlayLayers?: string[];       // 保持实时绘制并跟随形变位移的图层 id（眼睛、嘴、眉）
}
```

- `fwdFlow`：front → 该视角的位移，`(cols+1)×(rows+1)` 个网格顶点，按行优先展开为 `[dx0, dy0, dx1, dy1, …]`，
  单位为 bbox 局部像素，精度 0.01，范围 ±52。`revFlow`：该视角 → front。
- 数组长度必须等于 `(cols+1)*(rows+1)*2`。
- `bakedLayers` 与 `overlayLayers` 不能重叠；overlay 图层的表情/眨眼/口型仍由参数驱动，并通过形变位移跟随五官位置。

## 3. `manifest.json`（由 `audit_rig.py` 生成，勿手写）

```ts
interface CharacterManifest {
  characterId: string; name: string; subtitle: string;
  createdAt: string;              // ISO 8601
  thumbnail: string; referenceImage: string; baseImage: string;   // 相对路径
  rigFile: "rig.json";
  morphology?: "humanoid" | "chibi" | "mascot-blob" | "quadruped" | "mecha" | "floating-object";
  psdExport: { path: string; fileSizeBytes: number; layerCount: number; groupCount: number;
               canvas: { width: number; height: number }; verified: boolean } | null;
  cubismAudit: { score: number; status: "ready" | "needs_attention";
                 checks: { id: string; label: string; passed: boolean; detail: string }[] };
}
```

## 4. 校验清单（`audit_rig.py` 自动检查）

| check id | 规则 |
|---|---|
| `canvas_alignment` | PNG 尺寸 = bbox；bbox 在画布内（容差 20px） |
| `rgba_alpha` | 8-bit RGBA PNG |
| `cubism_naming` | cubismId 唯一、ASCII、字母开头；group 数 ≥ `--min-groups` |
| `rig_structure` | layer id 唯一；单一 root；无环；boneId / clipTo / binding.param / physics 参数均存在 |
| `clip_masks` | clipTo 目标存在、非自身、遮罩层在下方 |
| `edge_decontamination` | 半透明边缘亮白像素占比 < 12%（自动排除本身是白色的图层） |
| `cavity_cleanup` | 非白色图层内部无 ≥ 64px 的纯白封闭块（被困住的背景） |
| `seamless_composite` | 默认可见层叠加 vs master：前景覆盖缺口 < 0.5%、MAE < 14（有 master 时） |
| `motion_coverage` | ≥ 1 个循环 idle、≥ 1 个表情；循环首尾一致 |
| `optional_assets` | `multiViewHead` / `lighting` / `backdropImage` 引用文件存在且尺寸正确 |
| `psd_integrity` | PSD 层数 = rig 层数，画布尺寸一致 |
