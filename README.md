# 声海回廊（CallofEcho）

个人「人设、模组、记忆库」站点，单人私人站设计。定位是**通用的人设卡/模组管理中心**：外貌、性格、背景等提升为顶层通用字段，不迎合任何下游格式；Garden（箱庭）等下游项目从这里提取子集、自行做格式化适配。

设计稿：`docs/design-v1.md`（页面结构、数据模型、路线图）
交接背景：`docs/声海回廊项目交接.md`（已加入 .gitignore，不入库）

## 当前状态（2026-12-10）

- **后端底座已完成并全链路验证**：卡片 CRUD + revision 体系、词条扩展、V3 适配、框架 JSON、模组导入/编辑/导出/删除、克隆、分组/置顶/回收站、导出（V3/md/zip）、备份 CLI、监控页、图谱客户端。
- **前端初版已完成**（Garden 风格三段式工作区），后续 UI 迭代由用户自己接手，详见「设计意图与偏好」一节。
- **尚未做首次 git commit**，等用户验收后提交。
- 记忆库 tab 为占位页；图谱真实联调待站主启用正式口令（`SEIYUU_TOKEN`）。

## 快速开始

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
.venv/Scripts/python -m soundsea db init --data ./data   # 首次显式初始化
cp app.env.example app.env                                # 按需填写
```

日常启动（二选一）：

```bash
start.bat            # Windows：开发模式，改动 soundsea/*.py 自动重启
npm run dev          # 等价；Kimi Work 预览卡片走这个入口
```

启动后：页面 `http://127.0.0.1:7100/`，实时监控 `http://127.0.0.1:7100/monitor`（每 3 秒轮询 `/api/status`）。

> 端口用 7100，不要用 8100——8100 在 Windows 上是系统保留端口（winerror 10013）。

## 架构总览

FastAPI + SQLite（WAL）+ Jinja2 服务端渲染，无前端构建步骤。

| 模块 | 职责 |
| --- | --- |
| `soundsea/__init__.py` | 版本号（0.2.0）、`DATA_VERSION = 2` |
| `soundsea/config.py` | env 加载；找不到旧库报错不静默建库；assets/cache 缺失自动补齐 |
| `soundsea/db.py` | connect（WAL+FK）、init_db、`migrate()` 幂等迁移 v1→v2 |
| `soundsea/cards.py` | 卡片 CRUD、revision（每次编辑递增）、列表（置顶优先/分组筛选/回收站隔离）、分组、克隆（含词条与图片附件）、资产（8 MiB 上限）、词条（类型注册表 text/lore/image/file）、图谱快照 |
| `soundsea/v3.py` | 通用卡模型 soundsea_card v1；`lift_payload`（旧 garden 扩展→顶层，幂等）；parse/build V3；`scaffold()` 框架 JSON（含 `_instructions` 供 AI 填写）/parse_framework；render_markdown/build_zip |
| `soundsea/modules.py` | garden_module 导入（原始 JSON 存 module_revisions，内嵌卡映射通用卡，按 `extensions.garden_module.garden_card_id` 去重，重复导入 revision 递增）、update/delete/list_revisions |
| `soundsea/seiyuu.py` | 图谱 v1 客户端 + 401/404/502/503 降级分类 |
| `soundsea/backup.py` | export（SQLite Online Backup + manifest SHA-256）/verify（哈希+integrity_check+附件引用）/restore |
| `soundsea/app.py` | 全部路由、`/api/status` + `/monitor`、`build_app()` 工厂（供 uvicorn --reload） |
| `soundsea/__main__.py` | CLI：db init / serve / backup export\|verify\|restore；serve 打印中文启动横幅 |

### 通用卡模型 soundsea_card v1（顶层字段）

`name, nickname, species, gender, identity, age, appearance, background, personality, speech_style, description, scenario, first_mes, mes_example, player_relationship, player_address, player_calls_character, intimacy_response`，外加 `alternate_greetings[]`、`tags[]`、`custom_fields[]`（≤12 项）、`extensions{}`（如 `garden_module` 标记）。V3 导出时 appearance/background/personality 合入 `description`，同时保留顶层字段。

### 工作流：框架 JSON

下载 `/cards/framework.json` → 发给 AI 提炼角色性格外貌 → 回填后从人设卡 tab 导入（上传→预览→明确确认→入库，幂等键防重复）。

## 页面与路由

| 页面 | 路径 | 说明 |
| --- | --- | --- |
| 人设卡 | `/cards`、`/cards/{id}`、`/cards/{id}?edit=1` | 三段式工作区：左管理列 / 中详情编辑器 / 右图片列 |
| 新建 | `/cards/new` | 页面模式表单 |
| 模组卡 | `/modules`、`/modules/{id}`、`/modules/{id}?edit=1` | 左列表 + 右分节折叠编辑器 |
| 记忆库 | `/memories` | 占位 |
| 全局设置 | `/settings` | 监控、对接状态、备份说明入口 |
| 监控 | `/monitor` | 进程/存储/计数/图谱状态/请求日志 |
| 对接状态 | `/settings/integration` | 图谱连通性与错误分类 |
| 图谱导入 | `/import/seiyuu` | 次要入口 |

关键 API：`/healthz`、`/readyz`（含 data_version）、`/api/status`、`/cards/framework.json`、`/cards/{id}/export(.json|.md|.zip)`、`/modules/{id}/export.json`。

管理操作（POST）：`/cards/{id}/pin|group|delete|restore|clone|edit`、`/cards/{id}/entries`、`/entries/{id}/delete`、`/modules/{id}/edit|delete`、`/import/card(/confirm)`、`/modules/import(/confirm)`。

## 测试

```bash
.venv/Scripts/python scripts/e2e_check.py    # 第一轮：V3 导入/导出/幂等
.venv/Scripts/python scripts/e2e_check2.py   # 第二轮：迁移/双模组/去重/图片列/框架JSON/置顶/回收站/全页面200
```

需要先启动服务（`serve`，非 reload）。两个模组样本在 `C:\Users\zyvis\Downloads\module-*.json`，示例 V3 卡在 `examples/character_card_v3.json`。

## 已知坑（Windows 本机验证过）

- **7100 端口残留**：`netstat -ano | findstr :7100` 找 PID，`taskkill //PID <pid> //F //T`（Git Bash 里必须双斜杠）；验证服务前先 `curl /readyz` 确认 data_version=2，避免请求落到旧进程。
- **uvicorn --reload 会起多个子进程**，调试端口冲突时用直接 `serve` 更干净；TaskStop 杀后台任务可能留子进程，需再查端口。
- **npm scripts 在 Windows 必须反斜杠**：`.venv\\Scripts\\python.exe`，正斜杠会报错。
- **Jinja 没有 `enumerate`**，用 `loop.index`；**`m.items` 会撞 dict 的方法名**，用 `m.get('items')`。
- **starlette Jinja2Templates 与新版 Jinja2 缓存键不兼容**（unhashable dict），已改为自建 `jinja2.Environment` 渲染，不要改回去。
- **start.bat 必须保持纯 ASCII**：cmd 按当前代码页解析 .bat，UTF-8 中文会乱码甚至被当命令执行（`chcp 65001` 写在文件里也不可靠）。中文启动横幅由 Python `print(flush=True)` 输出——Python 在 Windows 控制台直写 Unicode，不受代码页影响；reload 模式下必须 flush，否则横幅缓冲在 reloader 父进程里不显示。
- **pypi 直连超时**，用清华镜像：`-i https://pypi.tuna.tsinghua.edu.cn/simple`。

## 设计意图与偏好（用户反馈记录）

**合作方式**：做一个原型 → 用户逐项指出问题 → 顺势推进迭代。UI 部分用户将自行接手，agent 负责底座与文档。

**已确认的界面结构（2026-12-10 定稿）**：

- 顶栏：大标题「声海回廊」+ 三个 tab（人设卡 / 模组卡 / 记忆库占位）。监控、对接状态等收进**全局设置面板**。导入入口在各自 tab 内（人设导入在人设 tab）。
- 人设卡页三段式工作区：
  - **左列 = 全部管理**：检索、分组筛选（圆角矩形 pill）、卡片列表**只显示 名字（绰号）**（rev/source 等副信息没帮助，已去掉）、全部操作——新建、打开/关闭编辑模式、**克隆此卡（含词条图片）**、置顶、设分组（datalist 联想已有分组）、导出、移入回收站/恢复、框架 JSON 下载、回收站、导入。
  - **中列**：顶部 metadata 条（数据库编号、来源模组链接、rev、创建/更新时间、分组/置顶/回收站状态）；「资料 / JSON 原格式」分段 tab，默认阅读模式，内部分**两个小栏**排版；「打开编辑模式」就地切换，**保存按钮顶部常驻（sticky）**+ 底部操作行。
  - **右列**：图片呈现列（头像/立绘/图片词条画廊）。
- 模组页同构：左列表 + 右分节折叠（世界与风格/开场/阵容/地点/物品/版本历史）+ JSON 原格式 tab；编辑双模式（页面最小集 + JSON 源码）；操作行含导出 JSON、删除（卡保留）。
- 配色参考 Garden：蓝水色系（`--blue:#5fb1fd`、`--water:#9fd9fe`、`--ink:#173453`、`--line:#d9e9f7`、`--pale:#f3f9fe`），Inter / Microsoft YaHei UI。

**被否决的试错（不要再犯）**：

- 平铺大表单 + 宽行文字：框边距拥挤、一行太多字，不适合阅读 → 阅读正文收窄到 ~62ch、行距 1.85、双小栏。
- 保存按钮只在表单底部：要滚到底才能保存 → sticky 顶部常驻。
- 列表项塞副信息（rev/来源/时间）：对管理没帮助 → 只留名字（绰号），副信息进详情 metadata 条。
- 分组管理藏在别处：不方便 → 左列集中，pill 呈现，设分组用 datalist 联想。
- 编辑是独立页面（要点进去再回来）：操作逻辑割裂 → 详情页内联切换，阅读默认。
- 缺失克隆：左列要有「克隆一张卡来修改」。

## 路线图

| 批次 | 内容 |
| --- | --- |
| 当前 | UI 由用户接手迭代；首次 commit 待验收 |
| 下一批 | 记忆库（手工+生成记忆）、对话持久化、V3 回填合并（字段级 diff 逐条确认）、Garden 子集导出适配器 |
| 后续 | `/backup` UI、PNG/CHARX 容器、图谱在线搜索、创作向导 |

## 数据与配置清单

- 正式数据：`data/soundsea.sqlite3`（data_version=2）、`assets/`（图片与附件原件，相对路径引用）、`cache/`（可重建）。
- 私有配置：`app.env`（gitignored）：`SOUNDSEA_HOST/PORT/DATA_DIR/ASSETS_DIR/CACHE_DIR`、`SEIYUU_BASE_URL`、`SEIYUU_TOKEN`。仓库只放 `app.env.example`。
- 备份 CLI：`python -m soundsea backup export --data ./data --assets ./assets --out <新目录>`，verify/restore 见 `--help`。
