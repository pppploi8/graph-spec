---
name: graph-spec
description: Web 开发需求图规范（只服务 Web 开发）：用 .graph-spec/graph.json 作为唯一需求源，以多根 feature 和 page/controller/service/table 节点组织需求；每个节点只写自身职责，跨节点只用 link；测试项可选且必须可验证；多行文本使用真实换行；AI 只能通过 graph.py 读写并在修改后检查上下游、手动标记需复核；用户通过 HTTP 页面审核、查看 diff、填写决策与验收总览。适用于 Web 需求梳理、需求变更、继续细化需求图和按图测试验收。
---

# Graph Spec · Web 开发需求图

本 skill **只服务 Web 开发**。`.graph-spec/graph.json` 是唯一需求源；AI 只能通过 `scripts/graph.py` 读写，禁止手改 `graph.json`。HTTP 页面只通过 `/api/review` 写审核状态、通过 `/api/decision` 保存用户决策。

## 核心原则

1. **按节点推进，不限层数**：先建顶层 `feature` 骨架；用户点名哪个节点，就细化该节点及其所需整棵子树，可一次展开多层；只动被点名的分支。
2. **节点边界铁律**：完整需求由整张图的所有小节点拼成，每个节点只写自己的职责。节点正文（`content` / `summary` / `notes` / `questions`）和 `tests` 不得描述、复述、总结或预告其他节点的任务，哪怕提一嘴也不行；跨节点关系只用 `link`。局部变更只影响对应节点，避免牵连大片节点重审。
3. **审核与修订**：只有用户能确认节点；修改只自动重置被改节点本身，AI 必须查上下游并逐个手动判断需复核节点，禁止自动大面积重置。影响不超过 10 个节点的小范围修改（如仅影响附近 2~3 个节点）直接修改并说明影响；预计超过 10 个节点时，先说明范围、改动思路与影响并取得用户明确确认后再改图。
4. **测试项随节点走，可选**：每个节点可在自己的 `tests` 字段写本节点有意义的测试项，与设计一起审核；有可验证内容才写，没有就留空。测试阶段用 `set-test` 写入测试状态。
5. **文本用真实换行**：多行文本由 AI 直接提供含真实换行符的字符串，页面按换行显示并自动折行。
6. **待确认事项归用户拍板**：`questions` 由 AI 提出，`decision` 由用户在 HTTP 页面输入保存；AI 用 `get` 读取并决定是否采纳，采纳进节点内容后清空已采纳的 `decision`。

## 节点模型与连接规则

```text
feature（F-xx，顶层功能根，可多个；只写功能目标）
├── page（P-xx，页面布局与页面级说明；可再挂 page 子页面）
│   └── controller（C-xx，具体功能逻辑）
├── controller（C-xx，可直接挂在 feature 下）
├── service（S-xx，纯后台服务；可再挂 feature / service）
│   └── feature（F-xx，继续拆解复杂后台需求）
└── table（DB-xx，数据库表；必须直接挂在 feature 下）
```

节点类型只有这 5 种。

**父子规则（脚本强制）**：
- 顶层只允许 `feature`，可有多个根。
- `feature` 可挂 `page` / `controller` / `table` / `service`。
- `page` 可挂 `page` / `controller`。
- `service` 可挂 `feature` / `service`。
- `controller` / `table` 无子节点。
- `table` 必须直接属于某个 `feature`；公共后台能力建成 `service`，其他节点用 `link --type depends` 引用。

**link 规则（脚本按两端类型双向校验）**：

| 起点类型 | 允许连接的类型 |
| --- | --- |
| `feature` | `feature` / `page` / `controller` / `service` / `table` |
| `page` | `feature` / `page` / `controller` |
| `controller` | `feature` / `page` / `service` |
| `service` | `feature` / `service` / `controller` / `table` |
| `table` | `feature` / `service` |

禁止 `page—service`、`page—table`、`controller—table`、`controller—controller`、`table—table` 等越界连接；`link` 会直接报错，必须改到允许的节点，禁止绕过脚本手写 `graph.json`。`--type` 为 `depends|constrains|relates`，配简短 `--label` 只说明关系（如“提交转码任务”），不写对方内部逻辑。

### 各类型写什么

| 类型 | `content` 只写什么 | 禁止写什么 |
| --- | --- | --- |
| `feature` | **功能目标**：1~3 句话写清目标/解决什么问题，最多补一句范围边界；`summary` 也只能是目标摘要 | 任何实现细节：主流程/步骤、业务规则、校验、页面/区域/交互、接口/入参出参、字段/表结构、队列/缓存/持久化/并发/重试/异常/权限/隔离、技术方案；也不能列子节点清单或总结子节点内容 |
| `page` | **页面布局与页面级说明**：区域划分、元素位置、展示内容、交互入口、页面状态、页面级操作分工。每个独立界面/子页面（设置子界面、详情页等独立路由）单独建 `page`；页面上所有功能动作（查询、搜索、导出、导入、设置保存、确认/取消等）都要拆成该 page 下的 `controller`，不能漏 | 具体控制器逻辑、业务规则、校验、接口实现（属于 `controller`） |
| `controller` | **本控制器的具体功能逻辑**：动作/接口、输入输出与校验、业务规则、自身发起的调用动作、异常返回、权限与数据隔离；写行为与契约 | 代码结构、类名、方法名、代码分层；被调用 `service`/队列的内部机制（正文只写本节点发起什么调用，细节用 `link` 指向对应 service） |
| `service` | **纯后台服务自身机制**：队列生产/消费、异步任务、定时任务、外部集成、公共后台能力；写触发、输入输出、并发/顺序、重试/幂等、异常、数据与隔离 | 控制器/页面逻辑；代码实现；不属于本服务职责的内容 |
| `table` | **字段定义**：每行一个字段，固定 `字段名 \| 类型 \| 说明`；`notes` 写表级额外说明（存储引擎、字符集、索引、归档等） | 如何使用/查询、业务逻辑、建表 SQL、缓存或清理逻辑；字段挤成一行或用分号串联；存储/索引等补充只能写在 `notes`，不得描述其他节点任务 |

**数据表节点格式**：`content` 每行一个字段，固定三列 `字段名 | 类型 | 说明`（用英文竖线 `|` 分隔，三列都不能为空）。字段名用数据库列名（如 `id`、`album_id`），类型直接写数据库列类型（如 `INTEGER`、`VARCHAR(255)`、`TEXT`、`DATETIME`、`BOOLEAN`、`JSON`），说明写字段存什么、代表什么意思。`notes` 可选，写存储引擎、字符集、主键/唯一约束、索引、分表或归档策略等表级说明，没有就不写、不凑空话。

```text
id | INTEGER | 主键，自增 ID
title | TEXT | 歌名
album_id | INTEGER | 所属专辑 ID
```

**每个节点的 `tests` 字段（可选）**：只写**有意义的测试内容**——可复现的前置条件/操作/输入 + 明确可观察的预期结果，或语义化的真实过程；与节点 `content` 一起提交审核。不同节点只测自己职责：`feature`=功能目标验收；`page`=页面功能测试；`controller`=接口测试；`service`=后台单元测试；`table`=表结构/升级迁移等可验证项。
- 测试项必须能判定通过或失败：写清做了什么、观察什么结果；不能同义复述 `content`，不能写主观评价或空泛判断。
- **固定分两行书写**：`测试项：<前置条件/操作/输入>` 换行 `预期：<可观察的通过标准>`；多条测试项逐条换行（可空行分隔），禁止把多个测试项或多个判定塞成一段长文本。
- 禁止无意义测试：如“字段含义与预期一致 / 字段含义清晰”“功能正常”“显示正确”“符合需求”“内容完整”等没有具体操作和判定标准的句子。
- 没有可验证测试项就留空，不要凑数。例如数据表只有字段定义时可留空；确有必要时写“测试项：执行数据库升级`n预期：自动创建 songs 表，包含 id、title、album_id 字段”这类可执行、可判定的过程。

**边界自检（每次 `add-node` / `update-node` 前）**：正文或 `tests` 里是否出现“由 XX 负责 / 供 XX 使用 / 详见 XX / 后续 XX 会……”或对其他节点职责、流程、字段、机制的描述？有就删掉，把内容迁到对应节点，需要关联就加 `link`。假设其他节点都不存在，这段内容是否仍只说明本节点自己的工作？不是就说明越界。

## 文本与换行规则

- 节点字段（`content` / `summary` / `tests` / `notes` / `questions`）都是纯文本，直接写入含真实换行符 `\n` 的字符串；页面按真实换行显示（保留换行、自动折行）。`decision` 是用户在页面填写的临时决策答复文本，AI 采纳后清空，同样按真实换行保存和显示。
- 命令行传参：PowerShell 双引号字符串用 `` `n `` 表示换行（如 `--content "第一行`n第二行"`）；bash 用 `$'第一行\n第二行'` 或 heredoc。最终传给脚本的必须是含真实换行的参数值。
- 禁止用 `<br>`、HTML 标签、Markdown 表格/列表语法、字面量 `\n`、`\\n` 或分号拼成一行。
- 多行内容按语义分行，不要写成一大段：`feature.content` 的 `目标：...` 单独一行，有边界时 `边界：...` 另起一行；`page.content` 的 `页面定位`、`页面布局`、`交互入口`、`页面状态` 等各占一行，布局/状态条目以 `- ` 开头逐行；`controller` / `service.content` 首行写整体职责，后续规则、输入输出、异常、权限等条目以 `- ` 开头逐行；`questions` 每个问题及其影响、选项分行；`notes`、`summary` 多条分行；数据表 `content` 每个字段独占一行。

## 待确认事项与决策

每个节点有 `questions`（AI 提供的待确认事项）和 `decision`（用户在 HTTP 页面保存的具体决策结果）；`questions` 参与界面展示、审核与 diff；`decision` 只是待 AI 采纳的临时用户答复，不参与审核、diff 和 `previous`。
- `questions` 用 `--questions` 写入，不需要确认就留空。遇到需用户拍板的需求点，写清问题、可选方案及各自影响，不能替用户做决定，也不能把待确认内容藏进其他字段。
- `decision` 由用户通过页面 `/api/decision` 保存；CLI 不提供写入决策内容的参数，AI 不得改写或伪造用户决策，只能用 `get --id <ID>` 读取。用户保存决策不改变审核状态、不刷新页面。
- **采纳后清空**：用户告知已填写决策或 AI 从节点读取到 `decision` 后，AI 判断该决策是否引起需求变更：需要变更时按审核与影响范围规则把采纳结果写入节点内容本身（必要时同步相关节点并检查上下游），再用 `update-node --id <ID> --questions "" --clear-decision` 清空 `questions` 和 `decision`；即使决策不产生变更，也清空 `questions` 与 `decision` 即可。`decision` 已被采纳进节点内容后不应继续保留，避免节点里残留过时的用户答复。
- 采纳决策并修改节点内容或 `questions` 时，照常走审核、diff 与上下游检查（`previous` 不包含 `decision`）。仅用 `update-node --id <ID> --clear-decision` 清空已采纳的 `decision` 不算设计修改：无需 `--approved`，不改变审核状态与测试状态，也不产生 diff。

## 审核、diff 与修订

**审核状态**：`proposed` 未审核（新增默认）／`confirmed` 已审核／`needs_review` 需复核（也算未审核，由 AI 用 `reopen-node` 标记）。

- 新增节点一律 `proposed`，AI 不得自动 `confirm-node`。只有用户明确说“确认 / 通过 / 没问题”，或用户自己在 HTTP 页面点击审核，节点才可变为 `confirmed`；“看着还行”不算明确确认。
- **影响范围阈值**：按本次需求变更实际触及的唯一节点数计算，包括要新增/修改/删除的节点，以及因含义、边界或验收变化需 `reopen-node` 的上下游/关联节点。**不超过 10 个节点**属于小范围修改（如仅影响附近 2~3 个节点），直接动手修改，无需事先向用户确认，修改后在回复中说明范围与影响即可；**超过 10 个节点**属于大范围调整，必须先向用户说明涉及的功能、节点数量、改动方案和影响，得到明确确认后才能动手，确认前不得先改图；预计可能超过 10 个节点时同样先确认。
- 修改已审核节点（包括 `content` / `notes` / `questions` / `tests`；仅用 `--clear-decision` 清空 `decision` 不算设计修改）或删除已确认节点/子树时，按上述阈值判断：小范围修改直接执行，`update-node --approved` / `remove-node --approved` 表示确认覆盖已审核节点（修改后脚本保留旧值供 diff 并转 `needs_review`），无需事先征求用户确认；大范围调整先取得用户明确确认后再执行。
- **`update-node` 只自动重置被改节点本身**：`confirmed`→`needs_review`，未审核→保持 `proposed`，其自身测试状态→`pending`；绝不自动重置上下游或关联节点。`add-node` 新节点为 `proposed`，`remove-node` 只删除目标子树，都不改其他节点状态。
- **修改已审核节点保留 diff**：`update-node` 修改 `confirmed` 或 `needs_review` 节点时，脚本自动把实际变化字段的原值存入 `previous`，当前字段为新内容；页面详情顶部显示“修改对比（待复核）”，按行对齐并在同一修改行内做词语级对比（红色删除线为旧内容，绿色为新增内容）。用户再次标记已审核（或 `confirm-node`）后脚本自动删除 `previous`。AI 不手写、不删除 `previous`；同一字段多轮修改保留最早原值，改回原值则该项 diff 消失。
- **每次修改后必须查上下游**：凡 `update-node` / `add-node` / `remove-node` / `link` / `unlink` 之后（包括只改 `tests` 或 `questions`），立刻运行 `neighbors --id <相关节点>`，逐项查看 `upstream`、`downstream`、`linked`、`confirmed_candidates`。只对“这次改动确实改变其含义、边界或验收”的已审核节点逐个执行 `reopen-node --id <X>`；若其测试也受影响，再 `set-test --id <X> --status pending`。不能全标，也不能跳过不查。回复中必须列出“已标需复核的节点 + 原因”和“已检查但不需重审的候选”。
- `proposed` / `needs_review` 节点可直接 `update-node`；同一局部范围内可顺带修改受影响的上下游/关联节点，但触及节点总数仍受 10 个阈值约束。
- 不得替用户静默决定默认值：可写“建议方案/建议默认”，节点仍为 `proposed` 等用户审核；不适用内容不建节点或在所属节点写清边界，不写“此项不适用”空话。
- 节点字段（`title` / `content` / `summary` / `tests` / `notes` / `questions`）始终写最终版本，不写变更记录、过程或修订历史；`previous` 由脚本管理，`decision` 由用户保存、AI 采纳并写入节点内容后清空，不进入 `previous`。

## 测试状态

每个节点有 `test_status`：`pending` 未测（默认）／`pass` 通过／`fail` 不通过，`test_note` 记说明或失败原因。测试状态只能由 AI 在测试阶段用 `set-test` 写入，HTTP 页面只读展示。一个节点有多条测试项时全部通过才记 `pass`，任一失败记 `fail`，未测完记 `pending`；没有测试项时按实际验证过程记录。不能把未测写成通过；失败必须修复重测通过后再改 `pass`。需求内容或测试项修改后，被改节点测试状态自动重置，AI 判断受影响的上下游节点后用 `set-test --status pending` 重置并重新测试。审核状态覆盖节点设计、测试项与待确认事项。

## 常用命令

脚本路径按本机 skill 目录执行，以下用 `python graph.py` 简写；默认图文件为当前目录 `.graph-spec/graph.json`，可用全局参数 `--graph <路径>`（写在子命令前）指定图文件。

```powershell
# 初始化多个顶层功能根 / 启动 HTTP 审核服务 / 生成静态快照
python graph.py init --title "音乐播放器" --scope "项目目标与范围" --features "音乐库,歌单,正在播放,平台设置"
python graph.py serve --host 127.0.0.1 --port 8765
python graph.py view

# 读取现状与自查
python graph.py tree
python graph.py get --id F-01
python graph.py pending
python graph.py coverage
python graph.py stats

# 建节点：不传 --tests 表示没有可验证测试项；--notes / --questions 按需使用
python graph.py add-node --parent F-01 --type page --title "音乐库页面" --content "页面定位：本机音乐库主页面。`n页面布局：`n- 上方：搜索栏和操作栏`n- 中间：歌曲列表`n- 底部：播放控制条" --tests "测试项：打开音乐库页面`n预期：显示搜索栏、操作栏、歌曲列表和播放控制条，各入口可点击"
python graph.py add-node --parent F-01 --type table --title "songs" --content "id | INTEGER | 主键，自增 ID`ntitle | TEXT | 歌名`nalbum_id | INTEGER | 所属专辑 ID" --notes "主键：id`n索引：album_id" --tests "测试项：执行数据库升级`n预期：自动创建 songs 表，包含 id、title、album_id 字段"
python graph.py add-node --parent F-01 --type service --title "转码队列" --content "消费上传后的转码任务：..."
python graph.py add-node --parent P-01 --type controller --title "歌曲列表查询" --content "查询歌曲列表：支持关键词搜索、分页、排序。"
python graph.py add-node --parent S-01 --type feature --title "转码任务拆分" --content "目标：..."

# 关系 / 修改 / 审核 / 上下游
python graph.py link --from C-01 --to S-01 --type depends --label "提交转码任务"
python graph.py link --from S-01 --to DB-01 --type depends --label "读写歌曲元数据"
python graph.py unlink --from C-01 --to S-01
python graph.py update-node --id F-01 --content "目标：让用户方便地浏览、搜索和管理本机音乐库中的歌曲。`n边界：不包含歌词上传。"
python graph.py update-node --id C-01 --notes "额外说明第一行`n额外说明第二行"
python graph.py update-node --id C-01 --questions "1. 搜索无结果时展示空态还是推荐歌曲？`n影响：空态更明确，推荐更易继续浏览。`n2. 分页默认每页多少条？"
python graph.py update-node --id C-01 --tests "测试项：搜索“周杰伦”并翻到第 2 页`n预期：返回歌名或歌手匹配的歌曲，每页 20 条且第 2 页返回剩余结果"
python graph.py update-node --id C-01 --content "修改已审核节点后的完整内容" --approved
# 采纳用户决策后：把决策写进内容，并清空 questions 与 decision（已审核节点按影响范围规则带 --approved）
python graph.py update-node --id C-01 --content "已采纳决策后的完整内容" --questions "" --clear-decision --approved
python graph.py confirm-node --id F-01
python graph.py neighbors --id C-01
python graph.py reopen-node --id P-01
python graph.py remove-node --id P-02

# 测试状态
python graph.py set-test --id C-01 --status pass --note "实际测试结果..."
python graph.py set-test --id C-01 --status fail --note "失败原因..."
python graph.py set-test --id C-01 --status pending
```

`add-node` 省略 `--parent` 只用于新增顶层 `feature` 根节点；`--tests` / `--notes` / `--questions` 均可选，没有就不传；所有文本参数有换行时遵守“文本与换行规则”。

## 交互流程

### 1. 初始化

用户提出新功能/项目时，先提取可独立验收的顶层功能清单，用 `init --features "功能A,功能B,..."` 建多个 `feature` 根节点；已有图先 `tree` / `pending` 读现状，不覆盖。启动 `serve --host ... --port ...` 并把访问地址告诉用户；用户要求静态文件时再 `view`。如果用户只给项目目标没给功能拆分，询问用户或先给出可独立验收的功能拆分建议再 `init`，不要建一个巨大的总功能节点。信息足够时可直接把对应功能细化成完整子树（不限层数）；信息不足的节点先留空（`proposed`），不要硬编细节。

### 2. 收到“细化节点 X”

1. 匹配节点：有 ID 就 `get --id <ID>`；只有名称时用 `tree` 查唯一同名节点，不猜 ID。
2. 把 **X 及其所需子树**一次细化完整（不限层数，如 `feature → page → controller`、`service → feature → …`）；正文严格按“各类型写什么”表。补齐结构：`feature` 建齐所需 `page` / `controller` / `table` / `service`；`page` 把所有功能动作拆成 `controller`（独立子页面另建 `page`）；`controller` 需要后台能力时建或引用 `service` 并 `link`；`service` 复杂时再挂 `feature` 向下细化；`table` 按数据表格式写。已有子节点只补缺失部分，不重复创建；发现正文越界，先迁到对应节点再把本节点精简回职责。
3. 每新增一个节点执行一次 `add-node`（有可验证测试才带 `--tests`，有待确认事项才带 `--questions`）；遇到需用户决策的点写进对应节点的 `questions`，不擅自定案。完成后运行 `coverage` 自查。
4. 回复用户：按功能分组列出本次新增/修改的节点 ID + 标题；运行 `neighbors` 检查上下游并说明哪些节点已标需复核、哪些检查后不需重审；不自动 `confirm-node`，不自动展开用户没点名的分支；提醒用户可在页面“待确认事项”里填写并保存决策。

### 3. 收到修改意见

先按“审核、diff 与修订”的影响范围阈值判断并执行：不超过 10 个节点直接改，超过 10 个先说明并等用户确认；`proposed` / `needs_review` 直接 `update-node`，`confirmed` 小范围用 `update-node --approved`（删除用 `remove-node --approved`）。若用户已填写或告知决策，先 `get --id <ID>` 读取并按“待确认事项与决策”采纳进节点内容，再清空 `questions` 与 `decision`。修改后立即 `neighbors`、逐项判断并手动 `reopen-node` / `set-test pending`，回复中列出标记了哪些、为什么，以及检查过但不需重审的候选，并提示用户可在页面查看 diff 后重新审核；需要新增子节点时用 `add-node` 并同样检查上下游。执行中若发现影响节点数将超过 10 个，停止扩展并先向用户说明、取得确认后再继续。

### 4. 用户审核

用户在 HTTP 页面点击“标记为已审核 / 取消审核”时页面立即更新、不整页刷新，保留选中节点、缩放与滚动位置。审核节点即同时审核设计内容、测试项与待确认事项；有 `questions` 时可填写并保存决策（`/api/decision`），AI 采纳并清空后该区域自动隐藏。有待复核修改时详情顶部显示旧/新 diff，重新审核后旧快照自动删除。聊天中用户明确点名确认某节点时，AI 才运行 `confirm-node`，然后运行 `coverage`。

### 5. 测试阶段

- 测试前用 `coverage` 检查结构缺口（未写测试项不算缺口，不凑空话）。有 `tests` 按 `tests` 测；没有则按节点 `content` 与自身职责设计可复现、可判定的验证过程。
- 按 `tree` 遍历全部 `feature` 及子节点逐节点完整测试，不能抽样跳过。
- 每测完一个节点立刻 `set-test` 记录 `pass|fail|pending` 与真实 `note`；判定与重置规则见“测试状态”。
- 只有 `coverage` 的 `ready_for_test` 为 true（无结构缺口、无未确认节点）才建议完整测试；是否进入实现/测试由用户明确决定。
- 最终验收前用 `stats` 和 HTTP 页面“验收总览”核对全部节点的审核与测试状态，不能有未说明的未测/不通过项。

## 查看器与验收总览

- 左侧目录搜索；中间放射状关系图（每个顶层 feature 是一个入口中心向四面八方展开，多个顶层功能并排显示；滚轮/双指缩放、拖空白/单指平移，可拖拽节点调整位置并保存在本机，提供“重置布局”按钮；连接线标签过长会截断显示，鼠标悬停可通过 title 查看完整描述；移动端支持双指缩放）；右侧节点详情（含测试项、待确认事项与决策结果；有待复核修改时顶部显示旧/新内容 diff）。
- 详情操作：`标记为已审核 / 取消审核`（仅 HTTP 服务模式，重新标记已审核会清除旧内容快照）、`保存决策`（仅 HTTP 服务模式，保存到节点 `decision`，不刷新页面）、`复制节点名称`（复制 `节点ID 标题`）、`图中定位`。
- 顶部统计：已审核/未审核/需复核/测试通过/测试不通过/未测数量；“待审核”视图列出未审核节点；“验收总览”一页列出所有节点的审核与测试状态并可点击进入详情；“覆盖检查”列出结构缺口（功能未写目标、顶层功能未拆子节点、页面未写内容/未拆控制器或子页面、控制器未写逻辑、服务未写说明、数据表未写字段定义等；未写测试项不算缺口）。
- 节点**背景色**表示审核状态：绿=已审核、灰=未审核、黄=需复核；**边框和左侧圆点**表示节点类型（功能/页面/控制器/后台服务/数据库表）；右上角小圆点表示测试状态（蓝=通过、红=不通过、无点=未测）。AI 修改后页面自动同步最新内容，无需用户刷新。
- `view` 生成 `.graph-spec/graph.html` 静态单文件快照，用于离线查看，不能直接标记审核。

## 参考

- `scripts/graph.py`：完整 CLI 与本地 HTTP 服务，仅依赖 Python 标准库；HTTP 页面提供 `/api/review`（审核状态）与 `/api/decision`（用户决策）。
- `assets/viewer_template.html`：单文件查看器模板；`serve` 实时注入图数据，`view` 生成静态快照。
