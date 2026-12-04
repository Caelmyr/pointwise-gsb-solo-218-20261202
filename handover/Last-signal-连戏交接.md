# 《Last signal》连戏交接单 · CutLedger 工单 GSB solo 218

- 场景：**Last signal · continuity exercise**（`cutledger-last-signal-v1`，6 条 take × 5 原帧，640×360，24 fps，程序教学原片）
- 场景 ID：`8b264529d521436696145464617c758c`
- 本次实际采用的剪法（Paper edit 已存）：编辑记录 `77b0b40d840c4e2d8cc32b194f36dcb1`
- 连戏交接记录（Delivery 复验所绑定的合同与审计）：`3a760affa8524f61b403817c8d777de8`
- 数据目录：`/workspace/data/survey.sqlite3`（含 30 原帧、138 条带支持读数的 witnesses、31 条已存筛查、5 条剪法、1 份交接、10 条复验记录）
- 工作台：http://127.0.0.1:8441/ （README 约定端口；另有同库实例 http://127.0.0.1:8080/）

> 本单不是备选清单：采用剪法已经在 Paper edit 保存并绑定连戏合同，可随时重开；剪辑师交回的原件 ZIP 在 Delivery 的 **Continuity handover re-check · 连戏交接复验** 面板选择本交接后上传，先跑普通原件核验，再按实际出包的镜头、原格与顺序重读两人和灯的实证。

---

## 1. 本次签下并实际采用的剪法（正好 11 格 @24fps = 11/24 秒）

| # | 角色 | Take | 采用原格（原片从 1 数） | 0-based first–last | 源时间码 in–out(excl) | 成片记录位 | 格数 |
|---|------|------|--------------------------|--------------------|------------------------|------------|------|
| 1 | 开场 / 定关系 | **A01** Arrival · master（wide, side +1） | **第 1–2 格（头两格）** | 0–1 | `01:00:00:00 – 01:00:00:02` | `00:00:00:00–00:00:00:02` | 2 |
| 2 | 台词段 | **A02** Mira · radio line（mira, side +1） | **第 1–3 格**（从第 1 格起 ≥3；整句在该 take 前 5 格内） | 0–2 | `01:00:05:00 – 01:00:05:03` | `00:00:00:02–00:00:00:05` | 3 |
| 3 | 台词→反应之间的桥（重新交代左右） | **B02** Reverse two-shot（wide, side −1） | **第 1–2 格（连续 2 格）** | 0–1 | `01:00:20:00 – 01:00:20:02` | `00:00:00:05–00:00:00:07` | 2 |
| 4 | 接话反应（含实亮 Reply lamp 同框） | **B01** Eli · reverse reaction（eli, side −1） | **第 1–4 格（连续 4 格）** | 0–3 | `01:00:15:00 – 01:00:15:04` | `00:00:00:07–00:00:00:11` | 4 |

合计 **2 + 3 + 2 + 4 = 11 格**，帧率 24（NON-DROP），与工单「片长正好 11 格」一致。EDL、shots.csv、`cutledger-edit.json` 与去重原帧+蒙版 ZIP 见 `packages/adopt.zip`（由工作台 `GET /api/film/scenes/<scene>/edits/<edit>/evidence.zip` 导出，指纹 `e79a6b9e484cbfdda3353e648d90b8262bbe281bc63ec6ebaf2e13616da6f252`）。

## 2. 实证基线（全部来自原帧实测 + 既有 witnesses + 独立支持蒙版）

判定阈值（写进交接合同，引擎照此执行）：双人原点横差 **≥ 4 原像素**才算现场关系证据；视线横向位移绝对值 **≥ 4 px** 才算方向证据；换边需要插镜中 **至少连续 2 格** 都实测到两人、顺序一致且横差 ≥4。

### 2.1 开场 A01 第 1–2 格 → 定 Mira 画左、Eli 画右

| 原格 | Mira 演员原点（ costume 标记点，原 RGB） | Eli 演员原点（原 RGB） | 左右顺序 | 原点横差 | 支持 |
|------|------------------------------------------|--------------------------|----------|----------|------|
| A01 f1 | `[174,246]` RGB(232,137,86) | `[468,246]` RGB(79,163,181) | **Mira(左) → Eli(右)** | **294 px** | 两格均 100% support |
| A01 f2 | `[176,246]` RGB(232,137,86) | `[470,246]` RGB(79,163,181) | **Mira(左) → Eli(右)** | **294 px** | 两格均 100% support |

两人同框、两个原点都实测、横差 294 ≫ 4，开场关系成立：**Mira = 画左 L，Eli = 画右 R**。A01 内标出的视线也互相指向：Mira 眼点 `[202,181]→[214,186]` dx=+12（朝右）；Eli `[440,181]→[428,186]` dx=−12（朝左）。

### 2.2 台词 A02 第 1–3 格 → Mira 单人视线朝当前关系的对方（画右 Eli）

- A02 只有 Mira；原点 `[250/252/254,268]`（f1/f2/f3）均支持，标记色 RGB(232,137,86) 实读一致。
- 标出视线三格均为 `dx=+21 px`（f1 `[300,150]→[321,159]` 等），方向 **right（画右）**，横差远超 4 → 指向开场关系里在画右的 Eli。✓

### 2.3 桥 B02 第 1–2 格 → 连续两格干净双人反打，合法换边为 Eli 画左、Mira 画右

| 原格 | Eli 原点（左） | Mira 原点（右） | 顺序 | 横差 | 支持 |
|------|----------------|------------------|------|------|------|
| B02 f1（采用） | `[174,246]` RGB(79,163,181) | `[468,246]` RGB(232,137,86) | **Eli(左) → Mira(右)** | 294 px | 100% |
| B02 f2（采用） | `[176,246]` | `[470,246]` | **Eli(左) → Mira(右)** | 294 px | 100% |

连续 2 格、顺序一致、横差 294、原点全部通过实拍支持 → 观众在此之后知道新左右：**Eli = 画左 L，Mira = 画右 R**。B02 内视线与新顺序自洽（Eli dx=+12 朝右看 Mira；Mira dx=−12 朝左看 Eli）。

**已识别的缺证陷阱（未选入采用剪法）**：B02 第 3 格（0-based ordinal 2）的独立支持蒙版挖掉了 Mira 原点 `[472,246]` 周围 11×11（无支持区 bbox `[467,241]–[477,251]`，121 px），该格 Mira 原点 witness `usable=false`、像素不计测；B02 第 3 格不能计入「两人原点都实测」的连续格。B02 第 4、5 格（`[180/182,246]` 与 `[474/476,246]`）恢复全支持，是工单许可的等效换格窗口。

### 2.4 反应 B01 第 1–4 格 → Eli 朝右视线匹配换边后的关系，且与实亮紫色 Reply lamp 同框

- B01 只有 Eli；原点 `[250/252/254/256,268]`（f1–f4）均支持，标记色 RGB(79,163,181)。
- 标出视线四格均 `dx=+21 px`（f1 `[300,150]→[321,159]` … f4 `[306,150]→[327,159]`），方向 **画右** → B02 换边后 Mira 正在画右。✓ 连戏链闭合。
- **紫色 Reply lamp 原页实际效果标记复核**（对出包原帧做连通色检测，样本 RGB(206,109,218)、容差 40、最小 9 px；并对照既有 effect witness「Reply lamp」点 `[428,188]` note=Live reply）：

| B01 原格 | 紫色连通区域 | 中心 /  box | 灯点原 RGB | Eli 原点实测 | Eli+亮灯同框 |
|----------|--------------|-------------|------------|--------------|--------------|
| f1 | 0（灯未画/未亮，灯点读到背景 `[64,68,67]`） | — | (64,68,67) | ✓ `[250,268]` | ✗（无灯） |
| **f2** | **1 块 / 225 px** | 中心 `[428,188]`，box `[420,180]–[436,196]` | **(206,109,218)** | ✓ `[252,268]` | **✓** |
| **f3** | **1 块 / 225 px** | `[428,188]` | **(206,109,218)** | ✓ `[254,268]` | **✓** |
| **f4** | **1 块 / 225 px** | `[428,188]` | **(206,109,218)** | ✓ `[256,268]` | **✓** |
| f5（未采用） | 0（灯灭，`[66,70,69]`） | — | (66,70,69) | ✓ `[258,268]` | ✗ |

采用窗 B01 第 1–4 格内含 **3 个 Eli 与实亮紫灯同框格（f2–f4）**，满足「B01 有 Eli 和实亮的紫色 Reply lamp 同框才算留下接话反应」。任何 4 连续格窗口（f1–f4 或 f2–f5）都覆盖 f2–f4 三盏亮灯格。

## 3. 比较结论：为什么采用 B01 路径，以及留不下的部分

| 方案 | 连戏判定 | 承诺判定 | 结论 |
|------|----------|----------|------|
| **A01头2 + A02头3 + B02头2 + B01头4（本次采用）** | ✅ 开场关系→A02 同向→B02 两格合法换边→B01 朝右匹配新关系，0 error / 0 gap | ✅ 11 格整句起点保留；B01 Eli+亮紫灯同框 3 格 | **可发剪法，已存为交接 v1** |
| 等效换格：B02 第4–5 + B01 第2–5（`subst.zip`） | ✅ B02 f4/f5 连续两格干净反打；B01 f2–f5 朝右一致 | ✅ 4 格反应含 f2–f4 亮灯同框 | **工单许可的其他实格，复验接受** |
| A03 第1–4 + B03 第1–2（同侧安全路径，`a03_path.zip`） | ✅ A03 Eli 视线 dx=−21 朝左，接回 A01 的 Mira 左/Eli 右 同一侧 | ❌ **A03 全条无紫色 Reply lamp**，保不住本次签下的「Eli+实亮 Reply lamp 同框接话反应」 | 备选留档；复验**退回**（`reply_lamp_promise_missing_reaction`）。即「A03 能接回同一侧，但看不见这个反应」 |
| B03 第1–2 + B01 第1–4（`bad_b03.zip`） | ❌ B03 是只拍电台的插镜、无人，按规则不能清掉/更换 A01 关系；站立关系仍是 Mira 左/Eli 右，而 B01 Eli 四格均朝右（dx=+21）→ 4 条 `eyeline_conflicts_relation` | 灯在，但连戏链断裂 | **退回** |
| B02 第2–3（含蒙版 f3）+ B01 第1–4（`bad_mask.zip`） | ❌ 连续双人实测只剩 B02 f2 一格（f3 Mira 原点缺支持），换边不成立（`reestablish_run_too_short`）；f3 两条视线与旧关系冲突；B01 四格继续冲突（共 6 error + 2 gap） | 灯在，但桥镜实格没拍全 | **退回**；补证要求见 §5 |

## 4. Delivery 复验矩阵（普通原件核验 + 连戏交接复验，均已实际执行并存档）

普通核验（原工作台 `/api/film/delivery/verify`，校验清单连续性、指纹、ZIP 成员与 EDL/CSV 一致性）对下面 5 个包**全部通过**——这正是「来源和总长都对，仍可能因桥镜实格没拍到人而不能过」的场景：

| 返单包（`/workspace/handover/packages/`） | 普通原件核验 | 交接复验 verdict | 审计计数 (error/gap) | 触发判定码 |
|------|------|------|------|------|
| `adopt.zip`（本次采用剪法导出） | ✅ 11 格 / 11 原片 / 4 段 | **accepted** | 0 / 0 | — |
| `subst.zip`（许可换格 B02 f4–5 + B01 f2–5） | ✅ 11 / 11 / 4 | **accepted** | 0 / 0 | — |
| `bad_b03.zip`（B03 无人桥 + B01） | ✅ 11 / 11 / 4 | **rejected** | 4 / 0 | `eyeline_conflicts_relation` |
| `bad_mask.zip`（B02 f2–3 含蒙版格） | ✅ 11 / 11 / 4 | **rejected** | 6 / 2 | `eyeline_conflicts_relation`、`origin_without_support`、`reestablish_run_too_short` |
| `a03_path.zip`（A03 反应、无灯） | ✅ 11 / 11 / 4 | **rejected** | 1 / 0 | `reply_lamp_promise_missing_reaction` |

每包完整报告：`/tmp/cutledger-work/reports/<key>.json`（运行机临时目录）与数据库 `film_handover_review`（交接 `3a760aff…` 下现有 10 条复验记录，含通过浏览器 Delivery 面板实际上传的 adopt/bad_mask/a03 三条）。交接合同与采用剪法全量审计：`/workspace/handover/handover-record.json`；汇总：`/workspace/handover/workflow-result.json`。

浏览器实测（Playwright + 无头 Chromium，0 page error / 0 console error）：Paper edit 重开交接可见 4 个交切的关系 chip、逐格原帧读数与缺证位；Delivery 面板选本交接上传 `adopt.zip` 显示 ACCEPTED（普通核验摘要 + 8 项承诺全绿 + 关系链），上传 `bad_mask.zip` 显示 REJECTED 并逐条列出 B02 第 3 格 Mira 补证，上传 `a03_path.zip` 显示灯承诺未保住。截图存于运行机 `/tmp/cutledger-work/shots/01..07*.png`。

## 5. 给剪辑师/下一班的返单规则与补证指引

1. **必须保住本次签下的承诺**：11 格 @24fps；A01 头两格开场定关系；A02 从第 1 格起 ≥3 格（整句在前 5 格）；台词与反应之间最多一段连续 2 格桥；反应为连续 4 原格且走 **B01 + Eli 与实亮紫色 Reply lamp 同框**。
2. **允许换用工单许可的其他实格**，但规则不变：
   - B02 桥必须是**连续 2 格都有两人实测原点、顺序一致（Eli 左/Mira 右）、横差 ≥4 px 且支持完整**的窗口。干净窗口为 **B02 第 1–2 格**（本次采用）与 **第 4–5 格**；**第 2–3 格含第 3 格 Mira 蒙版缺证，不可用**（若坚持用，需补 B02 第 3 格 **Mira 原点 `[472,246]`** 的实测/支持）。
   - B01 反应可用 **第 1–4 格**（本次）或 **第 2–5 格**；两者都覆盖亮灯的第 2–4 格。换窗后引擎按实际顺序重算关系，无需手改左右。
   - 不得用 B03（无人电台插镜）承担换边；B03/空镜/单人镜可以保留在别的位置，但不能清除既有关系。
   - 若把反应换成 A03：方向连戏虽成立，但**紫色 Reply lamp 同框承诺被排除**，本交接复验一律退回——除非工单重新签署承诺。
3. **退回时的证据指向**：复验报告按 `slate + 原格号 + 演员 + 坐标` 指出需补的帧/人；无支持点与横差 <4 px 的视线不会被当作方向证据。
4. 返单 ZIP 必须是本工作台导出的原件包（含 `cutledger-edit.json`、`edit.edl`、`shots.csv`、`frames/<capture>.source/.mask` 及哈希）；不要合成画面、不要处理音轨。普通核验失败（哈希/顺序/成员不符）会先于连戏判定退回。

## 6. 如何重开已采用的剪法与本次结果

- 浏览器打开 http://127.0.0.1:8441/ （或 8080）→ 场景 **Last signal · continuity exercise** 会自动载入（全新浏览器也会经 `/api/film/demo` 幂等打开同一已播种场景）。
- **Paper edit** 页：右侧 Saved edits 有 5 条剪法（采用条标题以「Last signal · 采用连戏剪法 v1」开头）；下方 **Continuity handover · 连戏交接** 列出 `Last signal · 连戏交接 v1（本次实际采用的 11 格剪法 + 工单承诺）`，点击即重开：每个交切显示当时的左右关系 chip、关系建立/换边依据（格号、顺序、横差）、每格原点/视线/灯的原像素读数与支持状态、全部 findings、5 条承诺、4 个比较备选，以及历次 Delivery 复验记录（点记录可回看当次报告）。
- **Delivery** 页：下方 **Continuity handover re-check** 选择该交接 → 上传剪辑师交回的 ZIP → **Re-verify handover**；结果先给普通原件核验，再给连戏/承诺判定与逐帧证据，本次结果自动存入交接记录，重开可见。
- API 等价路径：
  - 读交接：`GET /api/film/scenes/8b264529d521436696145464617c758c/handovers/3a760affa8524f61b403817c8d777de8`
  - 对新包复验（multipart 字段 `package`）：`POST /api/film/scenes/8b264529d521436696145464617c758c/handovers/3a760affa8524f61b403817c8d777de8/verify`
  - 普通原件核验（保留的原功能）：`POST /api/film/delivery/verify`
  - 采用剪法下载：`GET /api/film/scenes/8b264529d521436696145464617c758c/edits/77b0b40d840c4e2d8cc32b194f36dcb1/evidence.zip`（另有 `edit.edl`、`shots.csv`、`edit.json`、`contact.png`）。

## 7. 换一组原片时的同法流程（可复用）

1. **Scenes → Import take**：按文件名顺序导入原帧与同序支持蒙版，指定 slate/24fps/起始 TC；在 Cut review 双画面对看里逐格读原 RGB、显示 Support，沿用/补标每位演员的 **actor 原点** 与 **eyeline 两端**（两个原生端点），实用灯用 marker 检查器给样本色+容差+最小连通像素并保存 effect witness。
2. 用 Screening 的 **Screen direction**（margin=4）与 **Locate a coloured marker** 保存候选证据；用 **Compare source frames** 对关键双人格做双画面对看。
3. Paper edit 里按角色段拼候选（开场双人定关系 → 台词 → ≤2 格桥 → 4 格反应），Check source ranges 后 **Save edit**；可并存多条候选剪法。
4. 在 Continuity handover 面板选已采用剪法、填交接名 → **Save handover audit**（服务端按 4/4/2 原生像素阈值与关系状态机生成合同审计；新工单可经 `POST /api/film/scenes/<scene>/handovers` 提交自定义 `contract`：actors、thresholds、segment_grammar、commitments（total_frames/rate/span_exact/span_window/role_span_limit/reaction_span/effect_coframe/relation_chain）与 signed_promises/alternatives）。
5. 导出原件 ZIP 交剪辑；返单在 Delivery 选同一交接上传复验；换选包后重复上传即按新文件复验并追加记录，重开交接能看到真正采用的原单与每一次结果。

## 8. 本目录文件

- `handover-record.json` — 交接记录全量（合同 + 采用剪法审计 + 指纹）。
- `workflow-result.json` — 本次 31 条筛查、5 条剪法、5 个包与全部复验矩阵的机器可读汇总（含各记录 ID）。
- `packages/adopt.zip` — **本次采用剪法的工作台原件导出**（可直接走 Delivery 普通核验与交接复验）。
- `packages/subst.zip` — 工单许可的等效换格返单（应 accepted）。
- `packages/bad_b03.zip` / `bad_mask.zip` / `a03_path.zip` — 三类典型退回返单（方向冲突 / 桥镜缺证 / 承诺缺失），供下一班对照复验。

*本练习原片为 `cutledger/demo.py` 程序化生成的教学静帧，不描绘真实人物；未合成任何不存在的画面，未处理音轨。*
