# 声海回廊（CallofEcho）

个人「人设、模组、记忆库」站点，单人私人站设计。定位是**通用的人设卡/模组管理中心**：外貌、性格、背景、说话方式等是顶层通用字段，不迎合任何下游格式；Garden（箱庭）等下游项目从这里提取子集、自行做格式化适配（声海回廊不反向兼容下游的格式变化）。

设计稿：`docs/design-v1.md`（页面结构、数据模型、路线图）
交接背景：`docs/声海回廊项目交接.md`（已加入 .gitignore，不入库）

> **本 README 即交接文档**：开发日志、设计完成度、注意事项、用户偏好都在此维护。改动功能时同步更新对应小节。

## 当前状态（2026-12-12）

本地开发站点已运行在 `http://127.0.0.1:7100`。本轮实测 `/readyz` 返回 `data_version=7` 与 `storage_ok=true`，首页、人设卡、模组、外观、姿态、记忆、全局设置和样例 JSON 均响应成功。姿态页在浏览器中实际渲染了 Hana 蒙皮素体。运行截图和请求日志可在本轮会话验证；服务仅监听回环地址，本轮没有启动 7101 或公开部署。当前版本 `0.2.0`，数据库结构版本 7。

源码在 `dev` 分支。按用户约定，只有用户明确要求时才创建提交。不要用清理工作区、重置或覆盖的方式处理用户改动。

**人设卡**

- 卡片 CRUD、revision、克隆、分组/重命名、置顶、回收站、检索和标签。左侧列表支持列表、大图两列、小图四列。卡片墙含头像与昵称视图。
- 详情为管理栏、资料编辑器、视觉栏三部分。编辑入口固定在侧边管理栏，页面内切换编辑状态。支持字段编辑与原始 JSON 模式。
- 全卡私密开关。私密卡在列表中有明显标识，默认从常规展示中过滤，可切换查看。
- 视觉栏含头像、立绘、表情和角色插画等槽位，并能加自定义图。图片支持选择、粘贴与拖拽。
- 统一范例卡可克隆为可编辑卡。范例包含角色资料写作指引、多来源研究提示词和亲密行为参考。亲密行为与一般行为反应均为逐行纯文本字段。
- 导入 V3、声海回廊框架 JSON 和自由 JSON，先预览确认。导出 V3 JSON、Markdown、ZIP 和 SillyTavern JSON，文件名包含中文名称、版本和 ID。`simple_chat`、`coc7` 目前是占位适配器。

**模组卡**

- `garden_module` 导入、编辑、克隆范例、删除与打包导出。模组角色表引用人设库中的卡，导出时按当前卡片版本重建 `cards{}`。
- 编辑布局为世界设定主栏和角色阵容、物品侧栏。含视觉图和封面、创作者备注、AI 创作提示词、可扩展世界观可能性，以及分开的硬约束和软约束字段。
- 全模组私密开关。范例模组只读，克隆后编辑。

**外观库**

- 专用于图片灵感素材，不存姿态模型。主图支持 PNG、JPEG、WebP、GIF、BMP；每张图片上限 8 MiB。支持选择、粘贴或拖拽上传，可附最多 6 张来源参考图。
- 每项可写名称、描述和自由标签，主分类包含整体造型、头部、身体特征、服装与配饰、腿足、道具与载具、配色与材质；媒介类型包含三视图、插画、局部特写、参考拼图、配色/材质样本和实物照片。
- 支持搜索、筛选、分页（每页 20 项）、每素材隐藏，以及“灵感篮”多选后批量关联到人设卡。
- 当前数据中已录入第一套服装「猫咪印花 T 恤 · 黑白街头套装」。

**姿态库**

- 独立于外观图库。一个共用蒙皮素体加姿态 GLB 卡片，姿态卡包含名称、骨架/动画模型、静态缩略图、可选参考图、姿态描述和用途推荐。范例为 T-pose。
- 通过 Three.js 在左侧单一大视窗显示素体，选择右侧姿态卡后把对应姿势套到素体上；可旋转、缩放。若模型有可映射的动画片段，页面提供片段选择、播放和停止控件。
- 使用 glTF 2.0 `.glb`。上传模型最多 32 MiB，需内嵌贴图/缓冲，拒绝 Draco、Meshopt、KTX2 压缩扩展。姿态/素体采用 Mixamo 骨架命名校验，样本素体有 65 根骨骼。缺省生成结构缩略图，卡片参考图可选。姿态支持每页 20 项和每卡隐藏。
- 已在真实浏览器中确认 T-pose 和带蒙皮素体能渲染。当前 Hana 示例 `clip_count=0`，所以本轮没有实测动画播放或外部动画重定向。

**其他与限制**

- 顶栏六个入口是人设卡、模组卡、外观、姿态、记忆、全局设置。记忆库仍是占位页面，持久化记忆/对话流程尚未开发。
- `/monitor`、`/api/status`、`/settings/integration` 用于运行、存储、请求和声优图谱对接状态。当前私有配置没有设置 `SEIYUU_TOKEN`，图谱对接状态为 disabled。跨站真实导入、公共部署均未验收，也不在这次本地运行范围内。
- 持久数据位于 `data/soundsea.sqlite3` 与 `assets/`，缓存放在 `cache/`。数据迁移由 `soundsea.db.migrate()` 升级至版本 7。启动时不得随意指向新空库或运行 `db init` 覆盖当前目录。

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
| `soundsea/__init__.py` | 版本号（0.2.0）、`DATA_VERSION = 7` |
| `soundsea/config.py` | env 加载；找不到旧库报错不静默建库；assets/cache 缺失自动补齐 |
| `soundsea/db.py` | connect（WAL+FK）、init_db、`migrate()` 幂等迁移 v1→v7，包含私密、姿态、图库、模组图片和样例标记 |
| `soundsea/cards.py` | 卡片 CRUD、revision、列表（置顶优先/分组筛选/回收站隔离）、`list_avatars`（批量取视觉图供列表头像）、克隆、资产（8 MiB 上限，`save_asset`/`delete_asset`/`list_gallery`）、词条（text/lore/image/file）、图谱快照 |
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

`name, nickname, species, gender, identity, age, birthday, appearance, background, personality, speech_style, description, scenario, first_mes, mes_example, player_relationship, player_address, player_calls_character, intimacy_response, behavior_response`，外加 `alternate_greetings[]`、`tags[]`、`custom_fields[]`（≤12 项，label+value）、`character_book`、`life_form`、`extensions{}`。

- 加新顶层字段的完整清单：`v3.CORE_TEXT` → `GARDEN_KEYS`（V3 导出保留）→ `SAMPLE_TEXT`（写作引导）→ `app.PAGE_GROUPS` + 按需 `WIDE_FIELDS`/`KV_FIELDS` → `FREEFORM_FIELD_MAP` 别名 → 范例卡点「更新字段」生效。
- V3 导出时 GARDEN_KEYS 里的字段进 `extensions.garden`；V3 标准可选键（assets/group_only_greetings/creation_date/modification_date）导入时进 `extensions.v3_extra` 白名单保留。

### 导入三通道与结构校验

所有导入/保存必须经过 `v3.validate_card`：spec/spec_version 校验、顶层键类型校验（对象/数组不得进文本字段，报「字段类型不匹配：X 期望字符串，实际是对象」）、未知键点名、name 必填（导入时）、custom_fields ≤12、character_book.entries 需 keys/content。错误经 `_back_with_toast` 右上角弹出，**绝不静默污染数据**（2026-12-11 导入事故复盘后的硬规则）。

- **V3 角色卡**（spec=chara_card_v3）→ `parse_v3`
- **框架 JSON**（spec=soundsea_card）→ `parse_framework`。`_instructions` 里有给 AI 的格式硬要求：文本字段必须是字符串，禁止嵌套，内容多用换行组织在同一个字符串里。
- **自由 JSON**（无 spec，AI 自由车卡）→ `parse_freeform`：`FREEFORM_FIELD_MAP` 认得的键（中英文别名）进对应字段，嵌套结构 `_flatten` 成可读文本；identity 对象里的 name/nickname 自动提取；认不得的整节进 custom_fields（`FREEFORM_LABELS` 给中文标题，超 12 项报错）；card_version/updated 等元信息进 `extensions.soundsea.freeform_meta` 留痕。信息不丢、无需人工逐张映射。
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
| 姿态库 | `/poses` | 共用素体 GLB 与姿态/动画 GLB 管理及 Three.js 预览 |
| 记忆库 | `/memories` | 占位，持久化工作流未实现 |
| 全局设置 | `/settings` | 监控、对接状态、备份说明入口 |
| 监控 | `/monitor` | 进程/存储/计数/图谱状态/请求日志 |
| 对接状态 | `/settings/integration` | 图谱连通性与错误分类 |
| 声优图谱导入 | `/import/seiyuu` | 依赖服务端配置及可用的图谱 API |

关键 API：`/healthz`、`/readyz`（含 data_version）、`/api/status`、`/cards/framework.json`、`/cards/sample.json`（含标准字段、恋爱互动参考和多来源资料检索提示的统一样例）、`/cards/sample-love.json`（兼容重定向到统一样例）、`/cards/{id}/export(.json|.md|.zip)`、`/modules/{id}/export.json`。

管理操作（POST）：`/cards/{id}/pin|group|delete|restore|clone|edit|gallery`、`/cards/{id}/entries`、`/entries/{id}/delete`、`/assets/{id}/delete`、`/modules/{id}/edit|delete`、`/import/card(/confirm)`、`/modules/import(/confirm)`。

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
- **端口残留或连到旧实例**：在 Windows 用 `Get-NetTCPConnection -LocalPort 7100 -State Listen` 查监听 PID，再查 `Win32_Process.CommandLine` 确认服务指向的仓库和数据库。用 `http://127.0.0.1:7100/readyz` 确认 data_version=7 和 `storage_ok=true`。不要盲目终止占用端口的其他程序。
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

**界面结构（当前）**：顶栏六项（人设卡/模组卡/外观/姿态/记忆/全局设置）；监控、对接状态等收进全局设置。人设卡详情三段式：左列=卡片管理操作，中列=metadata 条+资料编辑器，右列=视觉栏。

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

- 正式数据：`data/soundsea.sqlite3`（data_version=7）、`assets/`（图片、GLB、缩略图及附件原件，相对路径引用）、`cache/`（可重建）。
- 私有配置：`app.env`（gitignored）：`SOUNDSEA_HOST/PORT/DATA_DIR/ASSETS_DIR/CACHE_DIR`、`SEIYUU_BASE_URL`、`SEIYUU_TOKEN`。仓库只放 `app.env.example`。
- 备份 CLI：`python -m soundsea backup export --data ./data --assets ./assets --out <新目录>`，verify/restore 见 `--help`。
