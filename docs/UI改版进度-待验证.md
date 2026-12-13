# UI 改版进度（待验证）

> ⚠️ **历史存档（2026-12-11 标记）**：本文件记录的改动已全部验证并合入日常使用，内容已被 README.md 取代。
> 最新开发日志、注意事项与偏好见根目录 **README.md**，本文件仅作历史留档，不要再往这里更新。

更新于 2026-12-10。本文件记录 dev 分支上尚未提交、尚未验证的改动，供下一位接手者核对。

## 现状

- 所有改动都在工作区，没有提交，也没有推送。
- 代码没有跑过语法检查，页面也没在浏览器里看过。原因是自动模式审查 Bash 和浏览器工具时，请求 `claude-opus-5-5` 返回 HTTP 400，命令全部被拦下。文件读写不受影响，所以代码已经写完。
- 提交时只提交 `soundsea/` 和本文件。`temp/`（小渚的卡片 JSON）和 `.claude/`（本机预览配置）不入库，用户已确认。

## 本批改动

### 未分组筛选

用户反馈：原有的卡都没有分组，只给几张动漫角色加了分组，但「未分组」筛选结果不对。

- `soundsea/cards.py`
  - `list_cards` 的未分组条件改为 `TRIM(COALESCE(group_name, '')) = ''`，并排除样例卡 `card-sample`。
  - 按分组筛选时两边都做 TRIM。
  - `list_groups` 去掉空白分组名。
  - 新增 `group_counts(conn)`：`""` 为总数，`UNGROUPED`（`__none__`）为未分组数，其余为各分组数。不计回收站和样例卡。
  - `set_group` 保存前去掉首尾空白，空值存 NULL。
- `soundsea/app.py`：`sidebar()` 返回 `group_counts` 和 `ungrouped`。
- `soundsea/templates/_sidebar.html`：分组标签显示数量；切换分组时保留 `trash` 和 `q` 参数；左栏卡片链接带上 `?group=`，打开卡片后筛选不再丢失。
- `soundsea/templates/cards.html`：卡片链接带 `?group=`，标题显示「· 未分组」。
- `soundsea/static/app.js`：切换编辑模式时只增删 `edit` 参数，保留其他查询参数。

数据库没有查过。如果修完仍不对，先查 `cards` 表里 `group_name` 的实际取值。

### 导入失败改为右侧提示

用户反馈：导入小渚的卡时，页面直接显示 `{"detail":"不支持的 spec: 'soundsea_card'，需要 chara_card_v3"}`。

- `soundsea/app.py`
  - `_detect_kind`：按文件里的 `spec` 自动判断格式。`soundsea_card` 当框架格式，`chara_card_v3` 当 V3，所以选错类型也能导入。
  - 读取时用 `utf-8-sig`，兼容带 BOM 的文件。JSON 解析失败时给出中文说明。
  - 结构错误统一转成 400，并附可读的说明。
  - `_back_with_toast`：导入失败时跳回来源页，用 `?toast=` 带上提示文字。只接受同站地址，外站一律回 `/cards`，防止被用作跳转到外站。
- `soundsea/templates/base.html`：新增 `#toast-stack` 容器。
- `soundsea/static/app.js`：新增 `toast(message, kind)`，并挂到 `window.soundseaToast`。提示文字用 textContent 写入，不解析 HTML。错误提示 6.5 秒后自动消失，其他提示 3.5 秒，鼠标悬停时暂停计时。页面加载时读取 `?toast` 弹出提示，再把参数从地址栏清掉。
- `soundsea/static/app.css`：`.toast*` 样式。错误提示沿用箱庭的配色（边框 `#e6bc79`、底色 `#fff4df`、文字 `#704308`）。

### 资料页工具栏吸顶

用户需求：翻到页面下方也能直接点「编辑」，不用滚回顶部。

- `soundsea/static/app.css`：`.sheet-panel > .panel-head` 吸顶。宽屏下距顶部 66px，760px 以下距顶部 102px，对应顶栏换行后的高度。负边距和内边距都用 `clamp(16px, 2vw, 24px)`，与 `.panel` 的内边距一致。

### 字段目录侧栏

用户需求：放在卡片详情页右列（图片列）下半部分，从下往上占满，样式参照大纲目录侧栏。

- `soundsea/templates/_field_map.html`：整体重写为 `nav.toc[data-field-map]`。每个分组是一个可折叠的 `<details>`；每个字段是一个 `button.toc-item`，带 `data-jump="f-<key>"` 和 `data-fm-field`。角色书和生命形态点击后跳到 JSON 页。
- `soundsea/static/app.css`
  - 删除旧的 `.field-map` / `.fm-*` 样式。
  - 新增 `.toc-*` 样式：折叠箭头、竖向引导线、圆点（已填为实心，空字段为空心）、当前项高亮加蓝色左标记，以及隐藏字段的置灰加删除线。
  - `.gallery-shots` 最多占右列一半高度，其余高度给目录。
  - 1420px 以下右列不再吸顶，目录占满一整行，最高 420px。
- `soundsea/static/app.js`：替换旧的展开/跳转代码。
  - 点击目录项：切到资料页，滚动到对应字段，闪烁一下，编辑模式下自动聚焦输入框。
  - 用 IntersectionObserver 跟踪滚动，高亮当前字段，只滚动目录自身，不会带动整页。
  - 显示「已填数 / 总数」，样例卡隐藏字段变化时重新计算。

### 其他

- `.tile-grid` 最后一项是奇数位时占满整行，修掉样例卡三格布局里的空位。
- `soundsea/merge.py`、`_card_sheet.html`、`field_merge.html` 等来自前几轮（样例卡、字段合并），同样没有提交。

## 待验证清单

1. 语法检查：

   ```powershell
   python -m py_compile soundsea/app.py soundsea/cards.py soundsea/v3.py soundsea/merge.py
   ```

   ```powershell
   node --check soundsea/static/app.js
   ```

   模板改动较多，建议用 jinja2 逐个 parse `soundsea/templates/*.html`。

2. 重启 7100（`python -m soundsea serve --env app.env --reload`），逐页打开：
   - `/cards`、`/cards?group=__none__`：未分组的数量和列表是否正确，样例卡不在其中。
   - 从未分组列表打开一张卡，左栏筛选是否保留。
   - `/cards/card-sample`：字段目录、隐藏字段置灰、导出样例 JSON。
   - 任意一张有图的卡：图片在上、目录在下；滚动时目录高亮跟着变；点目录能跳到字段；工具栏吸顶，宽屏下左右贴到面板边缘。
   - `/fields/merge`：字段合并页能正常打开。
3. 导入测试：
   - 用 V3 类型导入 `temp/桐藤渚.soundsea_card.json`，应自动识别为框架格式并进入预览。
   - 导入一个截断的 JSON，应跳回原页面，并在右侧弹出错误提示。
4. 窄屏：分别在 1420、980、760px 宽度下检查右列和工具栏，760px 以下吸顶位置是否被顶栏遮住。

## 已知风险

- 760px 以下 102px 的吸顶偏移是按顶栏换行后的高度估算的，没有实测。
- 滚动高亮的 `rootMargin` 为 `-140px 0px -55% 0px`，字段很短时高亮可能跳得偏快。
- 右侧提示的位置 `top: 82px` 是按顶栏高度定的，窄屏下可能压到顶栏。

## 提交方式

只提交代码和本文件：

```powershell
git add soundsea docs/UI改版进度-待验证.md
```

`docs/声海回廊项目交接.md` 已在 `.gitignore` 中，不会被带上。
