# 声海回廊备份与恢复

## 运行与数据

纯本地启动使用 Python 3.12、仓库内的静态文件、requirements.lock 和 package-lock.json。无需登录、ECS 或同步服务。私有运行层使用独立的发布目录和数据目录。

- 代码位置建议为 /opt/sites/soundsea/releases/部署提交，current 指向选定版本。
- 正式 SQLite 在 SOUNDSEA_DATA_DIR/soundsea.sqlite3。默认 ./data。包括人设及其修订、模组和修订、内嵌世界书、提示词和修订、存档、会话、发言和记忆。存档固定引用创建时的模组修订。模型结果与手工记忆使用各自的类型保存。
- 图谱快照存在 SQLite 的 seiyuu_snapshots 表。保存源角色 ID、v1 协议、导入时间、返回字段和头像引用。用户编辑存在独立的人设修订，确认更新快照会保留本地人设。连接异常时，从原卡仍可读快照，头像缺件时显示状态。
- 持久附件在 SOUNDSEA_ASSETS_DIR。默认 ./assets。按数据库记录中的相对路径保存卡片和模组导入原件、图片、提示词附件和旧修订所需附件、外观参考图、姿态和共用素体。数据中保留已存在的材料，历史上未保存的原件由原文件重新补录。
- SOUNDSEA_CACHE_DIR 默认为 ./cache。import-previews 暂存预览原件，运维可在停服务后清理超过一天的目录。私有版 sync 子目录暂存已验证附件，交接完成后可清理。外观缩略图可由原图生成，缺缩略图时当前页面直接使用原图。姿态缩略图可能由用户上传，所以随正式附件保留。当前无向量索引、索引费用或独立 worker。
- 浏览器保存筛选、布局、字段隐藏、灵感篮等本地偏好。正文、附件、已提交对话和模型结果在服务端。编辑中的表单以保存为准。
- 非 root 服务用户建议为 soundsea。Linux 数据和附件放 /var/lib/soundsea/data 与 /var/lib/soundsea/assets，缓存放 /var/cache/soundsea。配置 /etc/soundsea/app.env 由运维管理，建议限制为 0600 或 root 与服务组可读。正式业务文件保留至站主删除。提示词历史当前持续保留。实例锁文件保留在数据目录，无需随归档。
- 变量 SOUNDSEA_DATA_DIR、SOUNDSEA_ASSETS_DIR、SOUNDSEA_CACHE_DIR、SOUNDSEA_HOST、SOUNDSEA_PORT 明确指定。SEIYUU_BASE_URL 默认为 ECS 回环 v1 地址，SEIYUU_TOKEN 由站主从图谱后台生成。MODEL_BASE_URL 和 MODEL_API_KEY 预留。网页当前保存已有生成结果，尚无自动推理或任务重放。图谱网络请求从对接状态页及主动检索、预览、确认入口产生。

安装并启动已有库。首次空库才执行 db init。

    python -m venv .venv
    .venv/bin/python -m pip install -r requirements.lock
    npm ci
    .venv/bin/python -m soundsea db init --data ./data
    .venv/bin/python -m soundsea serve --env ./app.env
    curl -f http://127.0.0.1:8100/healthz
    curl -f http://127.0.0.1:8100/readyz

Windows 使用 .venv/Scripts/python.exe。回环默认 8100，站主本机开发仍可指定 7100。生产域名、端口和目录由运维共享主机排期确认。单进程部署先为每端预留 256 MiB 内存，正式容量以运行测量为准。备份空间至少覆盖完整业务数据、附件和一个新暂存副本。保留历史份数由服务器统一加密归档策略决定。

## 快照作业

1. 停 Web 服务，等待在途请求结束。若未来加 worker 或计划任务，一同停写。应用启动与备份共用同一个目录锁。锁不涵盖绕过应用的 SQLite 客户端，维护脚本也须在停机窗口执行。
2. 由服务账号或有权限的备份账号执行。发布环境把实际部署提交通过 SOUNDSEA_APP_COMMIT 提供给备份进程。开发目录带有未提交代码时，回执以 +working-tree 标出。
3. 核对项目归档，再交 ECS 统一流程通过加密归档发布。i/o 时间随库和附件容量增长，实际停写时间由正式数据演练测量。

    python -m soundsea backup export --data /var/lib/soundsea/data --assets /var/lib/soundsea/assets --out /srv/backup-stage/soundsea-new
    python -m soundsea backup verify --archive /srv/backup-stage/soundsea-new
    python -m soundsea backup restore --archive /srv/backup-stage/soundsea-new --to /srv/recovery/soundsea-drill

导出使用 SQLite Online Backup API，停写覆盖数据库与文件复制。清单包含版本、提交、UTC 数据时点、大小和 SHA-256。导出和恢复先写入目标同级暂存目录，完整校验后再改名。截断、缺件、非法路径、大小不符、SQLite 损坏或版本引用失效均返回非零状态。突然断电或强杀后若存在 .incomplete-*，由运维核对后清理，拉取任务仅匹配正式命名的完成目录。SHA-256 校验传输完整性，来源由统一加密归档流程验证。快照目录上限为 100000 件、64 GiB，清单上限 16 MiB。解密和外层归档解包由服务器既有流程承担。

恢复后 SOUNDSEA_DATA_DIR 指向目标目录，SOUNDSEA_ASSETS_DIR 指向目标目录下的 assets，缓存另设新目录。先以回环和空图谱/模型配置启动演练。登录配置与同步凭据单独由授权运维取回或重新生成。验证通过后再由运维决定切换正式配置。账号、API Key、对接口令、会话 Cookie 和配置文件在运维受限加密凭据层单独恢复。

## 导入、迁移和回滚

- 批量或单张人设卡支持先预览再确认。相同原件按 SHA-256 识别，稳定来源 ID 重合时保留现有版。同名但 ID 不同的角色分别入库。模组按模组 ID 检查冲突，来源文件保存在正式附件；编辑现有模组用编辑入口产生新修订。
- `soundsea_card_group` JSON 包含 `main` 和 `versions`。每个版本包含 `name`、`card`，可用 `parent` 引用组内另一版本名。主卡与分卡使用现有卡体格式。预览允许显式挂接已有主卡；相同内容跳过，同名版本内容冲突时整组回滚。卡组导出含主卡、现行分卡和其角色卡正文，附件继续通过单卡 ZIP 保存。导入的版本可分别编辑和发布。
- v13 到 v14 增加提示词历史表，迁移把存量当前版本与附件作为首份可读记录。SQLite 事务提交迁移，低版本程序拒绝更新格式。升级前保留已验证旧快照。升级后已产生写入时先备份新版，保全新增数据后决定回滚范围；直接滚回旧代码仅适用于旧代码仍支持该格式的部署。
- 旧版全量快照可先离线校验再恢复，由相应版本启动并按迁移链升级。纯本地与私有版独立管理数据。跨版本传个人资料时用应用业务导出、导入和冲突预览。

## 验收命令

线材库的档案和拍摄记录随业务库备份、交接。已有数据库在启动时创建线材表。私有双端先将两端升级至同一公共提交及私有包，再录入线材，确保两端认识新增记录。需要从网页上传 NEF 时，反向代理需允许 `/filaments/<id>/captures` 请求容纳 64 MiB 原片与 8 MiB 预览图，可设为 80 MiB。

带登录保护的私有站点可以启用人设卡展览。部署时两端使用同一公共提交和配套私有包，均设置 `SOUNDSEA_SHOWCASE=1`，并使用已有的双端对接地址和口令。站主在持有写入权的一端登录后，通过「展览管理」预览并发布。访客通过 ECS 的 `/showcase` 浏览云端已确认收到的公开快照。本地写入权和业务库同步继续按原流程运行。

发布、撤回和设为私密都会在写入端留下持久待传记录。展览管理只在收到云端回执后更新确认状态，失败显示「待同步」，后台每五秒尝试重传，也可以手动重试。云端确认撤回前，访客仍可能看到最后一份已确认版本。有待确认展览操作时，先完成展览同步才能交接写入权。

待传记录、云端已确认的文字和精简图片随数据库备份。隔离恢复不开放展览。图片预览缓存位于 `SOUNDSEA_CACHE_DIR/showcase-v1`，可删除重建。反向代理将 `/sync/wire/showcase` 的请求体上限设为至少 8 MiB，并保留 `/showcase` 图片的 Cache-Control 和 ETag，把条件请求交给应用重新检查权限。回退至旧展览版本前在两端关闭展览开关。

    python -m scripts.check_ux
    python private-edition/check_acceptance.py
    python -m scripts.check_showcase
    python -m scripts.check_filaments
    python -m scripts.check_card_groups

第二条随私有交付提供，包含两台回环副本、合成账号、图谱替身、对话、记忆、旧存档、附件、故障注入和退出码检查。上线验收须另用 ECS HTTPS、手机和 E 盘实拉加密归档。
