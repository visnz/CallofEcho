# 声海回廊（CallofEcho）

部署与灾备命令见 [备份与恢复](docs/deployment-recovery.md)。

个人「人设、模组、记忆库」站点，单人私人站设计。定位是**通用的人设卡/模组管理中心**：外貌、性格、背景、说话方式等是顶层通用字段，不迎合任何下游格式；Garden（箱庭）等下游项目从这里提取子集、自行做格式化适配（声海回廊不反向兼容下游的格式变化）。

设计稿：`docs/design-v1.md`（页面结构、数据模型、路线图）
交接背景：`docs/声海回廊项目交接.md`（已加入 .gitignore，不入库）

> **本 README 即交接文档**：开发日志、设计完成度、注意事项、用户偏好都在此维护。改动功能时同步更新对应小节。

## 当前状态（2026-12-12）

本地开发站点已运行在 `http://127.0.0.1:7100`。此前实测 `/readyz` 返回 `data_version=9` 与 `storage_ok=true`，首页、人设卡、模组、外观、姿态、提示词、记忆、全局设置和样例 JSON 均响应成功。姿态页在浏览器中实际渲染了 Hana 蒙皮素体。版本管理功能新增 v9→v10 迁移，旧库将在应用连接时补齐角色版本记录；本轮先在隔离数据库验证迁移，不据此宣称正式库已升级。服务仅监听回环地址，本轮没有启动 7101 或公开部署。当前应用版本 `0.2.0`。

源码在 `dev` 分支。按用户约定，只有用户明确要求时才创建提交。不要用清理工作区、重置或覆盖的方式处理用户改动。

**人设卡**

- 卡片 CRUD、revision、克隆、分组/重命名、置顶、回收站、检索和标签。左侧列表支持列表、大图两列、小图四列。卡片墙含头像与昵称视图。
- 同一人物以“总卡”和命名派生版本管理。详情页标签可切换版本，从当前版本独立派生、改名和编辑；派生会复制字段、词条与视觉资源，并记录来源版本。人物列表只展示总卡，旧卡迁移后默认成为总卡。
- 详情为管理栏、资料编辑器、视觉栏三部分。编辑入口固定在侧边管理栏，页面内切换编辑状态。支持字段编辑与原始 JSON 模式。
- 全卡私密开关。私密卡在列表中有明显标识，默认从常规展示中过滤，可切换查看。
- 视觉栏含头像、立绘、表情和角色插画等槽位，并能加自定义图。图片支持选择、粘贴与拖拽。
- 统一范例卡可克隆为可编辑卡。范例包含角色资料写作指引、多来源研究提示词和亲密行为参考。亲密行为与一般行为反应均为逐行纯文本字段。
- 导入 V3、声海回廊框架 JSON 和自由 JSON，先预览确认。导出 V3 JSON、Markdown、ZIP 和 SillyTavern JSON，文件名包含中文名称、版本和 ID。`simple_chat`、`coc7` 目前是占位适配器。

**模组卡**

- `garden_module` 导入、编辑、克隆范例、删除与打包导出。模组角色表引用人设库中的卡，导出时按当前卡片版本重建 `cards{}`。
- 编辑布局为世界设定主栏和角色阵容、物品侧栏。含视觉图和封面、创作者备注、AI 创作提示词、可扩展世界观可能性，以及分开的硬约束和软约束字段。
- 全模组私密开关。范例模组只读，克隆后编辑。

**提示词库**

- 左侧名称列表、分组和全文检索，中间编辑正文并复制，右侧附件与手填摘要。支持置顶、回收站与恢复。附件与文字一起保存。PNG、JPEG、WebP、GIF、BMP 可预览，单图上限 8 MiB。GLB 和其他文件按原文件名下载，单文件上限 64 MiB，旧页面提交会检测版本冲突。
- 数据保存在 prompts、prompt_images 表和 assets/prompts/。不调用外部模型。

**外观库**

- 复制或下载 `/appearance/sample.json`，将范例与参考图交给生图助手。按范例的 `_instructions` 生成主图和一份 `soundsea_appearance` 1.0 元数据。新增只需 JSON 和主图，可另附来源图。JSON 内的 sources 只记录来源名称，不会读取本机文件。
- 每项可导出 JSON。编辑时可手工修改基础字段，或展开「回填 JSON」读取当前内容、粘贴或拖入文件。回填按顶层键更新，未提供的扩展字段保留。缺少分类或类型时可能按服装特征、视角数自动识别，保存前查看预览。外部 asset_id 仅是附加数据，私密状态由本地开关控制。

- 专用于图片灵感素材，不存姿态模型。主图支持 PNG、JPEG、WebP、GIF、BMP；每张图片上限 8 MiB。支持选择、粘贴或拖拽上传，可附最多 6 张来源参考图。
- 每项可写名称、描述和自由标签，主分类包含整体造型、头部、身体特征、服装与配饰、腿足、道具与载具、配色与材质；媒介类型包含三视图、四视图、其他多视图、插画、局部特写、参考拼图、配色/材质样本和实物照片。
- 支持搜索、筛选、分页（每页 20 项）、单项私密开关，以及“灵感篮”多选后批量关联到人设卡。
- 当前数据中已录入第一套服装「猫咪印花 T 恤 · 黑白街头套装」。

**姿态库**

- 从姿态库下载当前 Mixamo 共用素体 GLB 和范例 JSON（`/poses/sample.json`）。把它们交给制作姿态的 AI，并用返回的 GLB 和 `soundsea_pose` 1.0 元数据创建姿态卡。范例包含制作与回填说明，省略长提示词。
- 每张姿态卡可以下载 GLB 和导出 JSON。编辑中的「回填 JSON」支持读取现有内容或直接补填，按顶层字段更新，省略字段沿用原值。

- 独立于外观图库。一个共用蒙皮素体加姿态 GLB 卡片，姿态卡包含名称、骨架/动画模型、静态缩略图、可选参考图、姿态描述和用途推荐。范例为 T-pose。
- 通过 Three.js 在左侧单一大视窗显示素体，选择右侧姿态卡后把对应姿势套到素体上；可旋转、缩放。若模型有可映射的动画片段，页面提供片段选择、播放和停止控件。
- 使用 glTF 2.0 `.glb`。上传模型最多 32 MiB，需内嵌贴图/缓冲，拒绝 Draco、Meshopt、KTX2 压缩扩展。姿态/素体采用 Mixamo 骨架命名校验，样本素体有 65 根骨骼。缺省生成结构缩略图，卡片参考图可选。姿态支持每页 20 项和每卡隐藏。
- 已在真实浏览器中确认 T-pose 和带蒙皮素体能渲染。当前 Hana 示例 `clip_count=0`，所以本轮没有实测动画播放或外部动画重定向。

**其他与限制**

- 顶栏七个入口是人设卡、模组卡、外观、姿态、提示词、记忆、全局设置。记忆库仍是占位页面，持久化记忆/对话流程尚未开发。
- `/monitor`、`/api/status`、`/settings/integration` 用于运行、存储、请求和声优图谱对接状态。当前私有配置没有设置 `SEIYUU_TOKEN`，图谱对接状态为 disabled。跨站真实导入、公共部署均未验收，也不在这次本地运行范围内。
- 持久数据位于 `data/soundsea.sqlite3` 与 `assets/`，缓存放在 `cache/`。数据迁移由 `soundsea.db.migrate()` 升级至版本 11。启动时不得随意指向新空库或运行 `db init` 覆盖当前目录。

## 快速开始

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # pypi 超时加 -i https://pypi.tuna.tsinghua.edu.cn/simple
.venv/Scripts/python -m soundsea db init --data ./data   # 首次显式初始化
cp app.env.example app.env                                # 按需填写
```

日常启动：

```bash
start.bat                                                    # Windows 控制台，开发模式自动重启
.venv/Scripts/python.exe scripts/dev_serve.py --port 7100    # 后台或 agent 环境
```

启动后：页面 `http://127.0.0.1:7100/`，实时监控 `http://127.0.0.1:7100/monitor`。

当前本地实例使用 7100。打开页面空白时先检查 `http://127.0.0.1:7100/readyz`、`/monitor` 与开发日志，再确认浏览器地址是否指向 `127.0.0.1` 和 7100。程序只绑定 `127.0.0.1`，局域网其他设备不能直接访问。

## 架构总览

FastAPI + SQLite（WAL）+ Jinja2 服务端渲染 + 原生 JS（`static/app.js`），无前端构建步骤。

| 模块 | 职责 |
| --- | --- |
| `soundsea/__init__.py` | 版本号（0.2.0）、`DATA_VERSION = 10` |
| `soundsea/config.py` | env 加载；找不到旧库报错不静默建库；assets/cache 缺失自动补齐 |
| `soundsea/db.py` | connect（WAL+FK）、init_db、`migrate()` 幂等迁移 v1→v11，包含私密、姿态、图库、提示词、模组图片、样例标记和人物版本 |
| `soundsea/cards.py` | 卡片 CRUD、revision、总卡与派生版本、列表（置顶优先/分组筛选/回收站隔离）、`list_avatars`（批量取视觉图供列表头像）、克隆、资产（8 MiB 上限，`save_asset`/`delete_asset`/`list_gallery`）、词条（text/lore/image/file）、图谱快照 |
| `soundsea/v3.py` | 通用卡模型 soundsea_card v1；`lift_payload`；`validate_card` 结构校验；parse/build V3；`scaffold()`/`sample_framework()` 框架 JSON；`parse_freeform` 自由 JSON 映射；`parse_kv_lines` 键值行解析；render_markdown/build_zip |
| `soundsea/modules.py` | garden_module 导入/编辑/删除/导出。导入时内嵌角色卡按 `garden_card_id` 去重入人设库，模组 `cast` 改写成库内 `card_id` 引用（不再把角色卡原样复制进模组存储）；导出时 `build_export` 按引用从人设库取每张卡的**当前**版本重建 `cards{}`（库里改过的卡导出时带最新内容走） |
| `soundsea/exporters.py` | 单卡导出格式注册表（2026-12-11 新增）。`v3`/`sillytavern` 已实现（同构，复用 `build_v3`）；`simple_chat`/`coc7` 是占位接口（`NotImplementedError`），还没遇到真实场景 |
| `soundsea/library.py` | 外观图片图库，含分类、媒介类型、标签、参考图、隐藏标记、分页、缩略图与人设卡引用 |
| `soundsea/poses.py` | GLB 骨架验证、Mixamo 检查、姿态卡、共用蒙皮素体、层级缩略图与样例卡 |
| `soundsea/static/poses.js` | Three.js 共用素体预览、Mixamo 同名骨骼姿态套用、可映射动画片段播放 |
| `soundsea/seiyuu.py` | 图谱 v1 客户端 + 401/404/502/503 降级分类 |
| `soundsea/backup.py` | export/verify/restore（SQLite Online Backup + manifest SHA-256） |
| `soundsea/app.py` | 全部路由、PAGE_GROUPS/WIDE_FIELDS/KV_FIELDS/GALLERY_SLOTS 编辑结构定义、`/api/status` + `/monitor`、`build_app()` 工厂、`static_v` 静态版本号 |
| `soundsea/__main__.py` | CLI：db init / serve / backup export\|verify\|restore；serve 打印中文启动横幅 |
| `scripts/dev_serve.py` | 开发监督进程：subprocess 起服务 + 轮询源码 mtime 整体重启（替代会挂死的 uvicorn --reload） |
| `scripts/e2e_check.py` / `e2e_check2.py` | 端到端回归（见「测试」） |

### 通用卡模型 soundsea_card v1（顶层字段）

`name, nickname, species, gender, identity, age, birthday, appearance, background, personality, inner_core, highlight_moments, speech_style, description, scenario, first_mes, mes_example, player_relationship, player_address, player_calls_character, intimacy_response, behavior_response`，外加 `alternate_greetings[]`、`tags[]`、`custom_fields[]`（每项包含 label 和 value）、`character_book`、`life_form`、`extensions{}`。

- 加新顶层字段的完整清单：`v3.CORE_TEXT` → `GARDEN_KEYS`（V3 导出保留）→ `SAMPLE_TEXT`（写作引导）→ `app.PAGE_GROUPS` + 按需 `WIDE_FIELDS`/`KV_FIELDS` → `FREEFORM_FIELD_MAP` 别名 → 范例卡点「更新字段」生效。
- V3 导出时 GARDEN_KEYS 里的字段进 `extensions.garden`；V3 标准可选键（assets/group_only_greetings/creation_date/modification_date）导入时进 `extensions.v3_extra` 白名单保留。

### 导入三通道与结构校验

所有导入/保存必须经过 `v3.validate_card`：spec/spec_version 校验、顶层键类型校验（对象/数组不得进文本字段，报「字段类型不匹配：X 期望字符串，实际是对象」）、未知键点名、name 必填（导入时）、custom_fields 需 label/value、character_book.entries 需 keys/content。错误经 `_back_with_toast` 右上角弹出，**绝不静默污染数据**（2026-12-11 导入事故复盘后的硬规则）。

- **V3 角色卡**（spec=chara_card_v3）→ `parse_v3`
- **框架 JSON**（spec=soundsea_card）→ `parse_framework`。`_instructions` 里有给 AI 的格式硬要求：文本字段必须是字符串，禁止嵌套，内容多用换行组织在同一个字符串里。
- **自由 JSON**（无 spec，AI 自由车卡）→ `parse_freeform`：`FREEFORM_FIELD_MAP` 认得的键（中英文别名）进对应字段，嵌套结构 `_flatten` 成可读文本；identity 对象里的 name/nickname 自动提取；认不得的整节进 custom_fields（`FREEFORM_LABELS` 给中文标题）；card_version/updated 等元信息进 `extensions.soundsea.freeform_meta` 留痕。信息不丢、无需人工逐张映射。
- 侧栏「导入卡片」面板除选文件外还有**「从剪贴板读取」**（2026-12-11）：JS `navigator.clipboard.readText()` → 包成 File 塞进 file input → `requestSubmit()`，与选文件完全同路（沿用 gallery 上传弹窗的 DataTransfer 模式），后端零改动；读不到权限/空剪贴板走右上角 toast。

### 视觉栏与资源

- 四槽位定义在 `app.GALLERY_SLOTS`（avatar/portrait/expression/illustration），资源 kind 同名；词条引用的图片归词条区，其余 kind=image 与 kind=custom 进自定义区。
- avatar 上传时 PIL 居中裁方 + ≤512px（`_square_avatar`）；非图片拒绝；`/assets/{id}/delete` 删库删文件并清理词条引用。
- 模板：`card_detail.html` 右列 `details.gslot` 折叠槽位（有图默认展开，无图收起不占位），表情组/自定义区 `.gslot-masonry` 两列瀑布流。
- 上传弹窗 `#upload-dialog`：`app.js` 里 data-upload 开弹窗（在 summary 里要 preventDefault 阻止折叠）、paste/drop 都走 DataTransfer 塞进 file input 后 `requestSubmit()` 自动提交。

### 键值字段（KV）

- `KV_FIELDS = ("intimacy_response", "behavior_response")`（app.py）。两者均为普通长文本框，逐行建议写成「情境｜反应」，全角竖线与半角竖线均可由兼容解析器识别。
- **当前 UI 是普通文本框，不是键值表格或逐项卡片编辑器。** 字段标签旁显示简短格式提示。
- `v3.parse_kv_lines(text)` 保留供导入/导出使用；当前详情页不依赖专用编辑器。后端 `_payload_from_form` 也兼容旧式 `{field}__k`/`{field}__v` 提交。
- 语义约定：`intimacy_response` = 与好感度挂钩的互动反应（不限恋爱）；`behavior_response` = 与好感度无关的习惯性反应。

## 页面与路由

| 页面 | 路径 | 说明 |
| --- | --- | --- |
| 人设卡 | `/cards`、`/cards/{id}`、`/cards/{id}?edit=1` | 三段式工作区；卡片墙为大头贴横版 tile（左图右信息） |
| 新建 | `/cards/new` | 页面模式表单 |
| 模组卡 | `/modules`、`/modules/{id}`、`/modules/{id}?edit=1` | 左列表 + 中心世界设定 + 右侧阵容与物品 |
| 外观库 | `/appearance` | 图片素材、分类与类型筛选、搜索分页、灵感篮和卡片关联 |
| 提示词库 | `/prompts` | 提示词编辑、附件、摘要与复制 |
| 姿态库 | `/poses` | 共用素体 GLB 与姿态/动画 GLB 管理及 Three.js 预览 |
| 记忆库 | `/memories` | 占位，持久化工作流未实现 |
| 全局设置 | `/settings` | 监控、对接状态、备份说明入口 |
| 监控 | `/monitor` | 进程/存储/计数/图谱状态/请求日志 |
| 对接状态 | `/settings/integration` | 图谱连通性与错误分类 |
| 声优图谱导入 | `/import/seiyuu` | 依赖服务端配置及可用的图谱 API |

关键 API：`/healthz`、`/readyz`（含 data_version）、`/api/status`、`/cards/framework.json`、`/cards/sample.json`（含标准字段、恋爱互动参考和多来源资料检索提示的统一样例）、`/cards/sample-love.json`（兼容重定向到统一样例）、`/cards/{id}/export(.json|.md|.zip)`、`/modules/{id}/export.json`。

管理操作（POST）：`/cards/{id}/pin|group|delete|restore|clone|edit|gallery`、`/cards/{id}/versions`、`/cards/{id}/version-name`、`/cards/{id}/entries`、`/entries/{id}/delete`、`/assets/{id}/delete`、`/modules/{id}/edit|delete`、`/import/card(/confirm)`、`/modules/import(/confirm)`。

## 测试

```bash
.venv/Scripts/python scripts/e2e_check.py    # 第一轮：V3 导入/导出/幂等
.venv/Scripts/python scripts/e2e_check2.py   # 第二轮：迁移/双模组/去重/图片列/框架JSON/置顶/回收站/全页面200
```

这两个脚本会通过 HTTP 修改服务端数据，禁止对正式库运行。当前 `e2e_check.py` 将目标固定为 `http://127.0.0.1:7100`，**仅设置 `E2E_BASE` 不会隔离这个脚本**。`e2e_check2.py` 可用 `E2E_BASE` 指向隔离实例。先读脚本确认目标，再准备数据库与 assets 副本及独立实例；不要在本地用户站运行回归。本轮未对本地正式库运行 E2E。示例 V3 卡在 `examples/character_card_v3.json`；统一人设卡样例可通过 `/cards/sample.json` 下载。

**验证纪律（用户技能仓库要求）**：真实行为验证优先——改完必须实际跑一遍（curl/浏览器 DOM/截图），不能只读代码下结论；改完跑相关回归，用例失效要同步更新。

## 已知坑（Windows 本机验证过）

- **uvicorn --reload 在无控制台的后台进程里会挂死**：StatReload 检测到改动但新子进程永远不 spawn（日志停在 "Reloading..."）。控制台里用正常（start.bat）；后台/被 agent 拉起的场景必须用 `scripts/dev_serve.py`（subprocess + mtime 轮询整体重启）。判断方法：对比 python 子进程的 CreationDate 是否更新。
- **浏览器旧缓存导致「改了代码页面不变」**：静态资源链接已加 `?v={{ static_v }}`（app.css/app.js 的 mtime，`app.render()` 计算），改代码必然拉新文件，不要再写死版本号。
- **端口残留或连到旧实例**：在 Windows 用 `Get-NetTCPConnection -LocalPort 7100 -State Listen` 查监听 PID，再查 `Win32_Process.CommandLine` 确认服务指向的仓库和数据库。用 `http://127.0.0.1:7100/readyz` 确认实际 `data_version` 和 `storage_ok=true`。不要盲目终止占用端口的其他程序。
- **npm scripts 在 Windows 必须反斜杠**：`.venv\\Scripts\\python.exe`。
- **Jinja 没有 `enumerate`**，用 `loop.index`；**`m.items` 撞 dict 方法名**，用 `m.get('items')`。
- **`request.form()` 返回 starlette 的 UploadFile**，`isinstance(x, fastapi.UploadFile)` 恒 False。用 `starlette.datastructures.UploadFile` 判断并检查 `upload.filename` 非空。
- **starlette Jinja2Templates 与新版 Jinja2 缓存键不兼容**（unhashable dict），已改为自建 `jinja2.Environment`，不要改回去。
- **start.bat 必须保持纯 ASCII**：cmd 按代码页解析 .bat，UTF-8 中文会乱码。中文启动横幅由 Python `print(flush=True)` 输出；reload 模式下必须 flush。
- **`<summary>` 里放按钮**：点击会触发 details 折叠，按钮 handler 里要 `e.preventDefault()`。
- **pypi 直连超时**，用清华镜像。
- 项目 venv 没有 requests/bs4，验证脚本用 urllib + html.parser，或放 temp/ 用托管 Python 跑。

## 设计意图与偏好（用户反馈记录，新agent必读）

**合作方式**：做一个原型 → 用户逐项指出问题 → 顺势推进迭代。可回退的小改动直接做不用问；**commit 必须由用户发起指令**，不主动问。进度用简短中文汇报。

**人设卡与模组写作（新 agent 必读）**

- 为沉浸式 RP 制卡时，先以用户提供或已确认的人设卡为准。角色性格、背景、社团和行为不凭空补写，用户留白的字段保持开放。
- 需要把来源作品角色转换为独立、可适配模组的角色卡时，将作品剧情抽象成角色自身经历和关系角色（如前男友、情敌、旧友），保留推动行为的情绪因果，移除作品名、原作人物专名、集数与时间线、作者与声优信息、读者评价等场外资料。关系反应字段也使用抽象关系称谓。
- 用人物当下可观察的言行体现阶段状态（如失恋后一至两周），避免把角色卡写成作品考据说明或读者评论。地点、年级、社团等由当前模组提供。主角性别开放、支持同性恋爱等设定只在用户明确提出时采用，不自行默认。

**AI 与使用者操作指南（朋友和新 agent 必读）**

- 先在人物卡详情页确认当前选中的版本，再开始编辑。总卡作为人物资料基准；改编、缩短上下文或适配特定模组时，先选中合适的来源版本，再用「添加版本」创建副本。版本各自独立，改动不会自动同步。派生卡可用「管理版本」改名，总卡名称固定。
- 建议用清楚的名字标记用途，例如「剧情脱敏卡」「简短卡」「失恋后一两周」「离冬远行专用」。要给模组角色表使用时，先切换到希望模组读取的版本，再引用该版本。
- 接到改卡任务时，先确认目标版本和要保留的内容。以用户提供或确认的人设为准，空白字段保持开放；不要替角色补写未经确认的背景、社团或行为。角色卡描述角色自身，不写作品考据、读者评价或“某作品情境”之类的场外说明。
- 将来源作品角色整理成可独立适配的角色卡时，把原作关系转换为「前男友」「情敌」「旧友」等关系身份，保留影响角色行为的经历和情绪因果，删除作品名、原作人物专名、集数、时间线、作者、声优与读者评价。不要在关系字段中残留原作专名。
- 玩家主角的性别、恋爱对象范围和关系走向由用户决定。只有用户明确要求时，才加入性别开放或同性恋爱设定；不要默认玩家性别或替玩家写重大选择与内心。
- 交给 AI 的卡片应来自当前选中版本的导出或用户粘贴内容。说明版本名称、用途和修改范围；AI 返回后核对完整字段与 JSON 格式，再写回对应版本，避免把派生内容覆盖到总卡。

可直接复制给 AI 的任务说明：

```text
请修改我提供的人物卡。
目标版本：填写版本名
用途或时间阶段：填写用途
保留：填写必须保留的设定
调整：填写本次需要修改的内容

以我提供的人设和已确认设定为准，空白字段保持开放，不自行补设定。
请把来源作品中的专名与剧情语境转换成角色自身经历和关系身份，移除集数、作品评价等场外资料。
不要替玩家决定性别、内心或重大选择。返回可回填的完整 JSON，并简要列出改动点。
```

**界面结构（当前）**：顶栏七项（人设卡/模组卡/外观/姿态/提示词/记忆/全局设置）；监控、对接状态等收进全局设置。人设卡详情三段式：左列=卡片管理操作，中列=metadata 条+资料编辑器，右列=视觉栏。人物版本在详情页顶部以标签切换。

**审美与交互偏好（都是被否决的试错换来的，不要再犯）**：

- 拒绝平铺大表单、宽行长文：长文本走 `.form-grid-long` 双列报栏，框边距要疏朗。
- 拒绝空占位符：没内容的区域（如空图片槽位）折叠成一行，不占视觉。
- 可折叠优先：视觉槽位用 `details` 折叠，有内容默认展开、无内容收起，左侧 ▸ 展开符。
- 图片要「一眼看全」：表情组不做封面+点击展开，直接两列瀑布流平铺。
- 列表卡片要大头贴：头像大图是识别卡片的最高效方式，首字色块只是无图兜底。
- 操作反馈走右上角 toast（`_back_with_toast`），不用横幅、不用弹窗确认页（导入预览除外）。
- 保存按钮顶部常驻，不要只在表单底部。
- 左列列表只显示 名字（绰号），副信息（rev/来源/时间）没用，进详情 metadata 条。
- 编辑是详情页内联切换，不做独立编辑页。
- 配色参考 Garden 蓝水色系（`--blue:#5fb1fd`、`--ink:#173453`、`--line:#d9e9f7`、`--pale:#f3f9fe`），Inter / Microsoft YaHei UI。
- 语义建模要和用户讨论后再做（如「亲密=好感度挂钩、不限恋爱」这类定义），不要自行拍脑袋定字段语义。

## 开发日志

- v11 增加姿态 JSON 元数据与提示词附件原文件名，保留现有路径。旧图片附件继续预览。

### 2026-12-12 · 外观 JSON

- v9 在 appearance_details 增加 metadata_json，已有图片、引用和私密状态不变。可检索扩展内容，默认标签列表排除仅私密素材使用的词。私密开关与灵感篮勾选互相独立。
- `python -m scripts.check_ux` 覆盖范例、旧格式导入、预览后回填、普通编辑、错误恢复、私密过滤和扩展字段往返。

### 2026-12-12 · 图片、批量导入与提示词

- 空视觉图标题旁的箭头按完整卡名打开 Google 图片。人设卡支持多选 JSON（每次最多 100 个），逐文件预览错误，有效卡一次确认写入，重复确认不重复建卡。详情可复制 V3 JSON，导出页可复制文本格式。
- 图片与文件输入统一支持选择、拖放和粘贴。模组固定视觉图与封面位置，可按名称新增图片词条。更新图片区保留未保存正文。外观库使用大图横卡、来源缩略图和独立编辑面板。
- 数据库 v8 迁移保留原 module_assets 记录与路径，新增 custom:名称 类型及提示词表。升级前备份，回退旧版需恢复 v7 快照到空目录，注意另存升级后的新增内容。
- 隔离回归用 `python -m scripts.check_ux`，在临时目录创建独立数据库。

- **2026-12-10**：后端底座 + 前端初版完成（三段式、模组、导入导出、备份、监控）；dev 分支首次提交；start.bat 中文横幅。
- **2026-12-11 上午**：导入/保存严格校验上线（validate_card）；修复 starlette UploadFile 判断导致的图片上传失败；长文本双列报栏排版；静态资源 `static_v` 缓存根治；`scripts/dev_serve.py` 解决后台 reload 挂死。
- **2026-12-11 下午**：视觉栏四槽位 gallery（上传弹窗三方式：点选/粘贴/拖拽；槽位折叠；表情瀑布流；逐张删除）；视觉图应用到卡片墙大头贴与左栏列表；自由 JSON 导入通道（parse_freeform）；框架 JSON `_instructions` 增加禁止嵌套的格式硬要求；新增 `behavior_response` 字段；鎧塚霙卡「猶豫或疲倦」移入一般行为反应。
- **2026-12-11 晚**：KV 卡片编辑器历经 5 版（表格→芯片→卡片→两列瀑布流→双 UI）全部被否，用户拍板回退为**普通长文本框**（「一个框放全部」），kv-* 模板/CSS/JS 全删；教训：编辑入口是「编辑」按钮**原地解锁不换页**（data-edit-start → setEditing），任何字段的特殊 UI 都必须兼容这条路径；CSS 选择器 `.field > .field-label` 不要改回 `label.field >`（div 容器会漏匹配）。

## 路线图

| 批次 | 内容 |
| --- | --- |
| 当前 | UI 细节迭代（用户高频反馈中）；记忆库未开工 |
| 下一批 | 记忆库（手工+生成记忆）、对话持久化、V3 回填合并（字段级 diff 逐条确认）、`simple_chat`/COC7 导出适配器实现（等真实场景出现） |
| 后续 | `/backup` UI、PNG/CHARX 容器、图谱在线搜索、创作向导 |
| 远期构想（仅记录，勿动工） | **声音/声纹模型**：用户计划未来训练角色声纹并生成台词语音，可能作为卡片的新资源类型接入（与图片槽位平行的「语音」区）。目前只是意向，等用户明确再设计 |

## 数据与配置清单

- 正式数据：`data/soundsea.sqlite3`（连接时由 `db.migrate()` 升级到代码支持版本 11）、`assets/`（图片、GLB、缩略图及附件原件，相对路径引用）、`cache/`（可重建）。
- 私有配置：`app.env`（gitignored）：`SOUNDSEA_HOST/PORT/DATA_DIR/ASSETS_DIR/CACHE_DIR`、`SEIYUU_BASE_URL`、`SEIYUU_TOKEN`。仓库只放 `app.env.example`。
- 备份 CLI：`python -m soundsea backup export --data ./data --assets ./assets --out <新目录>`，verify/restore 见 `--help`。
