# 声海回廊设计稿 v1

状态：设计稿待审。技术栈已确认：Python 3.11+ / FastAPI / SQLite（WAL）。本文回答《声海回廊项目交接》和《声海回廊设计交接》要求回传的五项内容。

## 0. 设计原则（验收主线）

1. **已保存资料离线可读**：声优图谱和模型服务都不可达时，人设卡、模组、对话、记忆、必要附件照常打开。打开旧存档不触发重新抓取、批量图片请求或付费推理。
2. **私有数据可完整导出**：CLI 提供导出 / 离线校验 / 恢复到空目录三个操作，失败非零退出码，清单含应用 commit、数据格式版本、UTC 时间、文件大小、SHA-256 和排除项。
3. **换机器可恢复**：恢复先写入新目录，校验通过后才切换正式数据；恢复环境默认关闭后台抓取、索引重建和付费推理。

## 1. 首版页面与操作路径

首版为服务端渲染页面（Jinja2），无前端构建步骤。页面分三档：原型交付（A）、设计中（B）、计划后续（C）。

| 人设卡列表 | `/cards` | A | **三段式工作区**：左列固定管理列（检索、分组圆角筛选、全部卡片操作：新建/导入/编辑切换/克隆/置顶/设分组/导出/回收站/恢复），列表仅显示 名字（绰号），为上百张卡规模设计；中列详情，右列图片呈现。 |
| 人设卡详情 | `/cards/{card_id}` | A | 顶部 **metadata 条**（编号、来源模组、rev、创建/更新时间、分组/置顶/回收站状态）；「资料 / JSON 原格式」分段 tab；阅读模式默认，内部分两个小栏排版；右列图片画廊（头像/立绘/图片词条）。 |
| 人设卡新建 / 编辑 | `/cards/new`、`/cards/{id}?edit=1` | A | 编辑内联于详情页，一键切换；**双模式编辑器**：页面模式（分字段表单）与 JSON 原格式；保存按钮顶部常驻（sticky）+ 底部操作行；保存生成新 revision。 |
| 框架 JSON | `/cards/framework.json` | A | 下载 soundsea_card 空模板发给 AI 填写，回填后经 `/import/card` 预览确认入库。 |
| V3 / 框架导入 | `/import/card` | A | 入口在人设卡 tab 内；上传 → 字段预览 → 明确确认 → 入库（幂等）。 |
| 模组列表 / 导入 | `/modules`、`/modules/import` | A | 与人设卡同构的左列管理列：模组列表 + 导入入口（先预览后入库）；garden_module JSON 入库，内嵌角色卡映射通用卡并去重。 |
| 模组详情 / 编辑 | `/modules/{id}`、`/modules/{id}?edit=1` | A | 顶部 metadata 条 + 分节折叠（世界与风格/开场/阵容/地点/物品/版本历史）+ JSON 原格式 tab；编辑内联，页面模式覆盖 manifest/开场/世界最小集，结构改动走 JSON 源码；保存产生新 module revision；操作行含导出 JSON、删除（卡保留）。 |
| 记忆库 | `/memories` | 占位 | tab 保留占位页，功能随对话批次进入。 |
| 全局设置 | `/settings` | A | 监控（`/monitor`）、图谱对接状态（`/settings/integration`）、图谱导入入口（次要）、备份说明。 |
| V3 回填 | `/import/v3?mode=merge` | B | 按 `source.card_id` 定位原卡，对照 `source.revision` 检查改动，字段级 diff 合并，用户逐条确认。字段缺省 / 空占位 / 游玩替代文本不视为删除信号。 |
| 声优图谱导入 | `/import/seiyuu` | A | 选角色（列表 + 星级筛选 + 查询）→ 预览详情 → 明确确认 → 保存本地快照。重复确认 / 网络重试不产生重复卡（幂等键见 §3.4）。 |
| 声优图谱在线搜索 | `/import/seiyuu/online` | B | 用户主动触发的 Bangumi 搜索；上游失败且服务端返回 `stale: true` 时显示旧结果并标注。 |
| 模组库 | `/modules`、`/modules/{id}` | B | 模组与世界书、提示词的原始内容与版本列表；存档引用确切版本。 |
| 对话 | `/conversations`、`/conversations/{id}` | B | 会话列表与消息流，保留角色 / 存档引用。 |
| 记忆 | `/memories` | B | 手工记忆与生成记忆统一列表，标注类型与来源事件；含唯一内容的生成记忆按正式数据保存。 |
| 图片素材 | `/assets` | B | 卡片 / 自设的图片素材预览与删除；PNG/JPEG/WebP/GIF，单张 ≤ 8 MiB，每卡 ≤ 12 张。 |
| 对接状态 | `/settings/integration` | A | 声优图谱连通性、协议版本、最近错误（401/404/502/503 分类）、口令是否配置（不显示值）。 |
| 导出 / 恢复 | `/backup` | C | 首版用 CLI（§6）；UI 下载与导入预览后续建设。 |

全局约定：

- **离线横幅**：声优图谱健康检查失败时，所有页面顶部显示「图谱离线，展示本地快照」，不阻断任何已保存内容。
- **头像状态**：随快照保存的头像直接显示；未就绪显示占位图并标注状态；`503` 时前端按 `Retry-After` 延时重试，且仅在用户停留的导入流程内重试，不做后台轮询。
- **错误解释**：`401` 提示检查对接口令；`404` 结合请求路径区分接口停用与角色不存在；`502` 保留已有数据并显示可重试；`503` 显示图片等待。

## 2. 技术框架与运行形态

- FastAPI 应用，单进程（首版无独立 worker；后台抓取 / 索引重建 / 付费推理均为显式入口，默认关闭）。
- SQLite 单库 `soundsea.sqlite3`，WAL 模式；备份用 SQLite Online Backup API 纳入已提交 WAL 内容。
- Jinja2 模板 + 少量静态 JS；无 npm 构建。
- 健康检查：`GET /healthz`（进程存活）、`GET /readyz`（数据库可读、数据目录与附件目录可写、数据格式版本匹配）。
- 启动时校验配置显式给出的数据路径存在且可写；**找不到旧库时启动失败报错，绝不悄悄创建空库**（`--init` 显式初始化除外）。
- 数据格式版本 `data_version` 存于库内 `meta` 表，当前为 `2`（v1→v2：cards 增加 pinned/group_name、source_type 放开 module、存量 payload 提升为通用模型，迁移幂等且失败可重试）。格式变动交付迁移脚本与说明。

### 会产生网络调用或费用的入口（完整清单）

| 入口 | 触发方式 | 目标 |
| --- | --- | --- |
| 声优图谱列表 / 详情 / 头像 | 用户打开导入流程 | `SEIYUU_BASE_URL` 回环 HTTP |
| 声优图谱在线搜索 | 用户主动点击 | 同上（经图谱转 Bangumi） |
| 声优图谱导入确认 | 用户明确确认 | `POST /characters/{id}/import` |
| 创作向导模型拟稿 | 用户主动点击一次 | 配置的模型服务（首版可缺省，未配置时按钮置灰） |
| 其他所有页面 | 无 | 打开旧存档 / 卡片 / 对话 / 记忆不发起任何外部请求 |

## 3. 数据模型

库文件 `data/soundsea.sqlite3`，附件存 `assets/`（相对路径引用，不记录本机盘符或生产绝对路径）。

### 3.1 表结构（核心）

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| `meta` | `key`, `value` | `data_version`、库创建时间等。 |
| `cards` | `card_id`（站内稳定 ID，ULID）, `name`, `nickname`, `source_type` ∈ {`manual`,`v3`,`seiyuu`}, `current_revision`, `created_at`, `updated_at`, `deleted_at` | 人设卡与 AI 同伴统一实体。 |
| `card_revisions` | `card_id`, `revision`（递增整数）, `payload_json`（完整可编辑表示）, `created_at`, `change_note` | 不可追加修改的历史版本；原始卡不可中途编辑的约束靠「原件字段与编辑字段分栏 + 新版本号」实现。 |
| `card_assets` | `asset_id`, `card_id`, `kind`（人设图/立绘/头像原件）, `mime`, `bytes`, `sha256`, `rel_path`, `created_at` | 资源独立 ID 管理；复制卡片时新卡单独挂自己的图片。 |
| `card_entries` | `entry_id`, `card_id`, `entry_type`, `title`, `keys_json`, `content_text`, `asset_id`, `rel_path`, `mime`, `bytes`, `sha256`, `position`, `enabled`, `created_at`, `updated_at` | **跟随角色卡的可扩展词条**，详见 §3.5。 |
| `entry_types` | `type_name`, `schema_json`, `created_at` | 词条类型注册表；内置 `text` / `image` / `file` / `lore`，新增类型只插入注册行并附带校验 schema，不改表结构。 |
| `seiyuu_snapshots` | `snapshot_id`, `card_id`, `source_character_id`, `protocol_version`, `imported_at`, `payload_json`（白名单字段全量）, `avatar_asset_id`, `source_status` | 声优图谱角色快照，与站内编辑、备注、关系、记忆分表保存；同名角色按 `source_character_id` 区分。 |
| `v3_originals` | `card_id`, `rel_path`（原 JSON / PNG 原件）, `sha256`, `imported_at` | 导入原件的保留。 |
| `modules` / `module_revisions` | `module_id`, `revision`, `payload_json` | 模组、世界书、提示词的原始内容与版本；存档引用确切 `module_id@revision`。 |
| `saves` | `save_id`, `module_id`, `module_revision`, `created_at` | 存档；旧存档继续读取旧版本模组或走显式迁移。 |
| `conversations` / `messages` | `conversation_id`, `save_id`, `card_id`, … | 保留角色与会话引用；正文长期保存，不依赖重新调用模型。 |
| `memories` | `memory_id`, `kind` ∈ {`manual`,`generated`}, `source_event_id`, `payload_json`, … | 手工与生成记忆同为正式数据。 |
| `private_notes` | `owner_type`, `owner_id`, `body` | 私人备注仅本机库管理，不进导出、模组包、模型上下文、公开观览与诊断日志。 |
| `attachments` | `attachment_id`, `owner_type`, `owner_id`, `rel_path`, `sha256` | 必要附件随业务数据备份，稳定资源 ID 引用。 |
| `idempotency_keys` | `key`, `result_json`, `created_at` | 导入确认等写操作的幂等保障。 |

### 3.2 通用角色卡模型（soundsea_card v1）与适配器

**定位（已与站主确认）**：声海回廊是通用主库。外貌、性格、背景、说话方式等是**通用顶层字段**，不属于任何下游生态。下游（Garden / 箱庭）只通过**格式化适配器**从主库提取子集生成自己的特殊格式，适配器由下游维护以适配本库规范。

通用顶层字段（规范 spec：`soundsea_card` / `spec_version: "1.0"`）：

| 分组 | 字段 |
| --- | --- |
| 基础 | `name`、`nickname`、`species`、`gender`、`identity`、`age` |
| 人设 | `appearance`、`background`、`personality`、`inner_core`（精神内核）、`highlight_moments`（高光时刻）、`speech_style`、`description` |
| 情境 | `scenario`、`first_mes`、`alternate_greetings`、`mes_example` |
| 玩家关系 | `player_relationship`、`player_address`、`player_calls_character`、`friendship_response`（亲密好友）、`intimacy_response`（恋爱） |
| 扩展 | `custom_fields`（每项包含 label 和 value）、`life_form`、`character_book`、`system_prompt`、`post_history_instructions` |
| 分享 | `tags`、`creator`、`creator_notes`、`character_version` |
| 生态扩展 | `extensions.garden`（仅 Garden 特有）、`extensions.soundsea`（`source.card_id` / `source.revision` / `private`，整段往返） |

**框架 JSON（AI 协作工作流）**：`/cards/framework.json` 下载空模板（含 `_instructions` 填写说明），用户把它和角色资料发给 AI，AI 提炼填写后原样返回，经 `/import/card`（kind=framework）预览确认入库。未填字段留空即可。

**适配器**：

| 适配器 | 方向 | 规则 |
| --- | --- | --- |
| chara_card_v3 | 导入 / 导出 | 导入时 garden 扩展字段提升到顶层；导出时 appearance/background 合入 `description`，同时重建 `extensions.garden` 分栏供还原。 |
| garden_module | 导入 | `module` 原始内容整体存 `module_revisions`；内嵌 `cards[].template` 映射为通用卡（source_type=module），`extensions.garden_module.garden_card_id` 标记，重复导入按标记去重、模组 revision 递增。 |
| garden_module | 导出（后续） | 由 Garden 侧适配器从通用卡提取子集生成。 |

### 3.3 同源角色再次导入 / 变体 / 刷新来源

| 场景 | 处理 |
| --- | --- |
| 同一 `source_character_id` 再次确认导入 | 命中已有快照 → 提示「已导入」，展示现有卡与差异，不新建卡片。 |
| 用户主动创建变体 | 复制当前卡为新 `card_id`，`source_type` 保留来源标记，变体独立编辑，不回写源卡。 |
| 刷新来源 | 拉取源详情 → 与快照做字段级 diff → 页面展示差异，用户选择采用 / 跳过；刷新失败继续显示已有快照并记录 `source_status`。 |

### 3.4 导入幂等

确认提交携带一次性确认令牌（预览时签发，含源角色 ID 与字段哈希）；写库前查 `idempotency_keys`，重复确认或网络重试返回首次结果，不重复建卡。

### 3.5 可扩展词条模型（跟随角色卡）

后续会持续新增「跟随角色卡」的资料（图片、附件、设定词条、补充文件等）。为不改表结构就能扩展，统一收进 `card_entries`：

- **一张卡 = 任意数量、任意类型的词条**，词条类型由 `entry_types` 注册表声明（`type_name` + JSON Schema），新增类型只做一次注册插入，应用按 schema 校验入库，无 schema 的旧类型按原文保留、可导出。
- 内置类型：`text`（纯文本词条）、`image`（引用 `card_assets`，带 `rel_path`/`mime`/`sha256`）、`file`（任意附件，走 `attachments` 同一套资源 ID）、`lore`（带触发键 `keys_json` 的设定词条，对应 V3 `character_book` 条目语义）。
- 词条跟随卡的 revision 体系：卡片编辑产生新 revision 时，词条快照一并进入 `card_revisions.payload_json` 的引用清单；词条内容本身的变更记录在词条自身时间戳上。
- 复制卡片时词条与引用附件一并复制，新卡独立管理；删除卡不删被其他卡引用的共享附件。
- 必填完整性：`image`/`file` 词条的附件属于「卡片离不开它」的必要附件，随业务数据备份（§4）。

### 3.6 导出格式

角色卡导出三种格式，均在 `/cards/{id}/export` 页面选择：

| 格式 | 内容 | 规则 |
| --- | --- | --- |
| **V3 JSON**（`.json`） | `chara_card_v3` 3.0 完整卡片（标准字段 + `extensions.garden` + `extensions.soundsea`） | 这是规范交换格式，任何文本导出中嵌入的 JSON 块必须与其逐字段一致。 |
| **Markdown**（`.md`） | 人类可读排版：YAML frontmatter（`spec: chara_card_v3`、`spec_version: "3.0"`）+ 完整 V3 JSON 原文代码块 + 分栏正文（人设、性格、情境、开场、示例对话、词条列表） | **文本部分严格符合 V3**：frontmatter 与 JSON 块即合法 V3 卡，工具可从中直接提取导入；正文仅为阅读便利的再排版，不作为导入依据。图片词条以相对路径引用，纯 md 不含二进制。 |
| **ZIP 包**（`.zip`） | `character.json`（V3）+ `character.md`（同上）+ `entries/`（全部词条附件原始字节）+ `assets/`（人设图等）+ `manifest.json`（UTC 时间、每文件大小与 SHA-256、卡 revision） | 离线可读、可校验、可整体恢复的单元；包内路径白名单校验，防路径穿越。 |

回填合并仍以 `extensions.soundsea.source.card_id` + `source.revision` 为准，md 与 zip 导出同样携带该扩展。

## 4. 数据与配置清单

| 数据 | 位置（开发 / 生产） | 写入者 | 可重建 | 备份 |
| --- | --- | --- | --- | --- |
| 正式库 | `./data/soundsea.sqlite3` / `/var/lib/soundsea/data/` | 应用进程 | 否 | 完整备份（一致性快照） |
| 附件与头像 | `./assets/` / `/var/lib/soundsea/assets/` | 应用进程 | 否 | 完整备份 |
| 缩略图、检索索引、下载缓存 | `./cache/` / `/var/cache/soundsea/` | 应用进程 | **是**（保留原文 + 重建参数 + 模型版本） | 排除，清单记录排除项与重建方法、耗时、费用 |
| 浏览器重要草稿 | 首版不依赖 localStorage 存正式数据；编辑表单提供显式「保存草稿到服务器」 | — | — | 服务端草稿纳入正式库 |
| 私有配置 | `./app.env`（开发模板 `app.env.example`） / `/etc/soundsea/app.env` | 站主手工 | 否 | 仅经约定的加密凭据层保存必要材料 |

私有配置变量（仓库只放模板，回执只报状态与脱敏值）：

| 变量 | 用途 | 取回方式 |
| --- | --- | --- |
| `SOUNDSEA_DATA_DIR` / `SOUNDSEA_ASSETS_DIR` / `SOUNDSEA_CACHE_DIR` | 持久目录 | 配置文件 |
| `SOUNDSEA_HOST` / `SOUNDSEA_PORT` | 回环监听 | 配置文件 |
| `SEIYUU_BASE_URL` | 默认 `http://127.0.0.1:8765/api/integration/v1` | 配置文件 |
| `SEIYUU_TOKEN` | 对接口令（站主在声优图谱「数据概览 → 对接口令」生成） | 仅 `/etc/soundsea/app.env`，权限 600 |
| `MODEL_BASE_URL` / `MODEL_API_KEY` | 创作向导拟稿（可选） | 同上，未配置则功能置灰 |

## 5. 运行与部署

开发：

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
python -m soundsea db init --data ./data          # 显式初始化
python -m soundsea serve --env ./app.env          # 默认 127.0.0.1:8100
```

生产（待服务器侧核对首次接入、服务用户、Nginx、证书、端口）：

| 项 | 值 |
| --- | --- |
| 代码 | `/opt/sites/soundsea/releases/<commit>/`，`current` 链接 |
| 服务 | `soundsea.service`，非 root 用户，回环端口（建议 8100，待分配确认） |
| 域名 | 待站主分配（Nginx 统一 HTTPS，测试配置后才 reload） |
| 数据 / 附件 / 缓存 / 配置 | `/var/lib/soundsea/{data,assets}`、`/var/cache/soundsea`、`/etc/soundsea/app.env` |
| 健康检查 | `/healthz`、`/readyz`；systemd 启动失败即退出非零 |
| 资源需求 | 空闲内存预计 < 150 MiB，磁盘首年 < 2 GiB（不含模型），无独立 worker |
| 发布 | GitHub Actions 固定发布入口，发布确定的完整 commit；找不到旧库报错而非新建 |

## 6. 备份与恢复 CLI

```bash
python -m soundsea backup export --data ./data --assets ./assets --out <新私有目录>
python -m soundsea backup verify --archive <目录>
python -m soundsea backup restore --archive <目录> --to <空目录>
```

- `export`：短暂停写窗口内完成 SQLite 一致性备份（含 WAL）+ 附件复制；写 `manifest.json`（应用 commit、`data_version`、UTC 时间、每文件大小与 SHA-256、排除项清单）。输出目录必须不存在，失败非零退出。
- `verify`：核对清单哈希、数据库完整性（`PRAGMA integrity_check`）、数据版本、附件存在与引用关系、包内路径与文件类型白名单、大小上限。
- `restore`：写入新空目录 → 完整校验 → 输出安全摘要；恢复副本使用隔离配置，默认关闭后台抓取、索引重建、付费推理；切换正式数据由服务器侧统一协调，不在 CLI 内自动切换。
- 损坏归档 / 缺附件时明确报告失败项，退出码非零。

## 7. 联调与恢复验收计划

| 项 | 方式 | 现状 |
| --- | --- | --- |
| 声优图谱连通 | `GET {base}/health` 协议版本核对 + `/settings/integration` 状态页 | 待编码；临时验收口令已停用，正式联调由站主启用独立口令 |
| 合成数据演练 | 建自定义卡 ×1、带版本模组 ×1、图谱导入角色 ×1、引用模组的对话 ×1、记忆 ×1、附件 ×1 → 导出 → 恢复到空目录 → 断开图谱与模型 → 复查全部内容 → 重启再查 | 设计内，编码后执行 |
| 损坏归档 | 缺附件包、篡改哈希的包各恢复一次，确认报告失败 | 同上 |
| 跨站读取 | 声海回廊保存快照后，声优图谱侧重复导入保留原星级与备注（图谱侧已验收），本站读取快照待验收 | 待联调 |

## 8. 阶段划分

| 阶段 | 内容 |
| --- | --- |
| 原型（本次编码） | 数据模型与迁移、人设卡 CRUD + revision、**可扩展词条（text/image/file/lore + 类型注册表）**、V3 导入导出 + **Markdown / ZIP 导出**、声优图谱客户端（六接口 + 错误降级）+ 导入流程、`/healthz` `/readyz`、备份 CLI、对接状态页 |
| 第二批 | V3 回填合并、模组库、对话、记忆、图片素材页、在线搜索 |
| 第三批 | `/backup` UI、创作向导模型拟稿、创作向导校验改写、PNG/CHARX 容器 |
