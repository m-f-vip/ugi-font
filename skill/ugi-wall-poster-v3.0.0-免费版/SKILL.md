---
name: ugi-wall-poster
slug: ugi-wall-poster
display_name: "文化墙字（免费）"
display_name_en: "文化墙字（免费）"
displayName: "文化墙字（免费）"
summary: "文化墙字免费做：企业标语与价值观墙的大气透明大字。"
description: "办公室那面文化墙，标语字够不够提气很关键：一次 3–5 组，按骨架差异排序。给行政、HR、企业文化与展厅设计，生成后交给广告物料即可。常用「诚信 · 创新 · 共赢」「长期主义」「客户至上」，zw.* 云字库出图，直接叠办公空间文化墙；适合行政与HR；企业文化；展厅设计。免费卡仅限个人学习评估、不可商用，商用见 http://z-w.vip。"
description_zh: "办公室那面文化墙，标语字够不够提气很关键：一次 3–5 组，按骨架差异排序。给行政、HR、企业文化与展厅设计，生成后交给广告物料即可。常用「诚信 · 创新 · 共赢」「长期主义」「客户至上」，zw.* 云字库出图，直接叠办公空间文化墙；适合行政与HR；企业文化；展厅设计。免费卡仅限个人学习评估、不可商用，商用见 http://z-w.vip。"
description_en: "Free corporate culture wall slogan text-mask skill: turn a short Chinese line into 3-5 transparent PNG variants with distinct skeletons, zw.* UGI cloud fonts by default, 3px margin. Free card is for personal evaluation only; commercial licensing is handled at http://z-w.vip."
examples_zh:
  - "用 ugi font 把「诚信 · 创新 · 共赢」做成企业文化墙标语大字"
  - "展厅的主题口号出 3 组大气透明字"
  - "把价值观短句做成稳重大字贴到办公墙面"
examples_en:
  - "Use ugi font to make 'Integrity · Innovation' a culture wall slogan"
  - "Give me 3 grand variants for my showroom theme quote"
  - "Turn core values into steady bold text for the office wall"
version: 3.0.0
author: "z-w.vip"
category: "设计多媒体"
platforms: "workbuddy"
tags: [text-mask, cover-title, headline, ugi-font, ugi-wall-poster]
keywords: "ugi font, ugifont, UGI字体, 文化墙, 企业标语, 办公室标语, 价值观墙, 励志大字, 展厅, 大气, 标题字, 封面字, 花字, 文字蒙版, 透明底PNG, text-mask, 批量出组"
license: "Free skill; commercial font licensing at http://z-w.vip (see LICENSE.txt)"
allowed-tools: "Bash, Read, Write"
compatibility: "Python 3.9+ / Pillow (required), numpy & jieba (optional), Windows/macOS/Linux. 兼容 WorkBuddy / SkillHub 及支持 SKILL.md 的 Agent 平台。字库 = 纯云端 UGI-API（清单只返回字体名，不含格式/目录）；产物 1bit png；默认 zw.* 云字库。"
edition: "ugi-wall-poster"
scene_profile: "海报门店 · 企业文化墙标语标题字"
weight_hint: "F900"
documentation: "doc/README.md"
---

# 文化墙字（免费） · ugi font v3.0.0

**唯一任务：把文本渲染成 text-mask。** 产物是 **1bit PNG（纯白文字 / 黑底）** 的二值蒙版图，直接进设计、短视频、字幕、封面流程。

> **产物是 mask，不是成品图。** 需要在 PS / AE / 剪映 / 前端管线里当蒙版叠加材质、光影、渐变、描边、动效，才能得到最终画面。需要旧版 32 位 RGBA 时把 `config.json` 的 `mask_bits` 设成 `32`。

## 本壳做什么（文化墙字（免费） · 海报门店）

办公室那面文化墙，标语字够不够提气很关键。给行政、HR、企业文化与展厅设计，生成后交给广告物料即可。

- **适合**：行政与HR；企业文化；展厅设计。
- **不适合**：要现场安装；要整套空间设计；要效果图建模。
- **默认出组**：3 组（`tag_top_n` 可调 3–5 组），每组 1 张，按张由服务端扣次。
- **免费边界**：免费卡仅限个人学习评估、不可商用；商用按字体数目 / 包月在 http://z-w.vip 开通（注册送免费卡）。
- **场景语句池**：首次启动文本框已预置 3 条企业文化墙标语标题字样本，替换成自己的话即可。

## v3.0.0 统一口径

- **名称**：标准名统一为 `ugi font`（小写英文 + 空格），中文展示不再作为主名称；平台搜索统一输 `ugi font`，不要输 `ugifont` / `UGI字体`。
- **版本**：`3.0.0`；`author: z-w.vip`；兼容 WorkBuddy / SkillHub 及支持 SKILL.md 的主流 Agent 平台（SkillHub 本期暂不上架）。
- **默认出组**：本壳默认一次出 **3 组**（`tag_top_n` 可调 3–5 组）；每组 1 张、按张由服务端扣次，风格按骨架差异拉开，提高选中率。
- **默认字体**：优先调用 `zw.*` UGI 云字库；非 `zw.*` 云字体只作为小字说明，或用户明确指定时调用。
- **收费与授权**：本 skill 免费；注册 `http://z-w.vip` 送 UGI 免费卡，商用按字体数目 / 包月在网站开通。免费卡仅限个人学习评估、不可商用；开通后按授权范围用于自身作品，禁止转售、分发、嵌入、训练与再授权。

## 初始化 / 恢复出厂

三种入口：界面「参数」tab →「测试云接口」右侧的 **初始化** 按钮（弹窗二次确认，走 `/api/factory-reset`）、双击 `初始化UGI-Font.bat`、或 `python scripts/factory_reset.py --yes`。效果是清身份 / Key / 白名单 / 工作区，删除临时文件与废弃参数（`font_dir` / `recursive_fonts` / `channel` 等），先备份到 `factory_backup/<时间戳>/`。`--dry-run` 预览、`--keep-work` 保留工作区。下次启动自动领 UGI 免费卡；界面初始化后建议重启 UGI-Font 让改动完全生效。

## 快速开始

1. 运行 `python scripts/server.py --port 8766 --open`。启动后会自动做三件事：
   - 拉取云端字体清单，与 mtag 授权白名单取交集构建字库池（清单只返回字体名）；
   - 本地没有账号 + Key 时，自动调隐含 API `/newid` 领一张 **UGI 免费卡**（用户名、密码、Key），写进 `config.json` 的 `identity`；
   - 用当前 Key 向服务端拉白名单，覆盖 `assets/whitelist_usr.json`。
2. 工作台左侧「字库池」勾选字体 → 「加入 →」；右侧「当前选择字体」就是真正参与渲染的清单。
3. 文本池输入文本（一行一组）→ 点「生成 text-mask」→ 到 `d:\ugi-out` 取图（或脚本里指定的输出目录）。

全程不需要手动登录、不需要手抄 Key。

## 身份、Key 与白名单

这一版把「谁在用、能用哪些字体、还能出几张」全部交给服务端，本地不再自己记账。

### 三项配置

| 位置 | 字段 | 说明 |
| --- | --- | --- |
| `config.json` → `identity` | `id` / `username` / `password` / `key` | 首次启动 `/newid` 自动写入；有内置就直接用，不联网 |
| `config.json` → `api` | `base_urls` / `base_url` / `ugi_endpoint` / `api_url_new` | base 是**站点根**（含 3 个候选，探活自动选）；`ugi_endpoint=<root>/api/ugi`、`api_url_new=<root>/newid` 随之派生 |
| `config.json` → `api` | `ugi_key` | **用户可改的 Key 字段**（界面「API 设置 → 授权 Key」也是它） |

优先级：环境变量 `UGI_FONT_KEY` → `api.ugi_key` → `identity.key` → 空。
空 Key 是合法状态：服务端按匿名免费卡体验（每日 10 次、强制水印）；注册 `http://z-w.vip` 即送 UGI 免费卡，额度以服务端为准。

### 启动顺序（都不阻断界面）

```
本地白名单先建目录（秒开界面）
   └─ 后台线程：identity.ensure()  → 没 Key 就 /newid 领一套
                 identity.sync_whitelist() → 按 Key 拉白名单 → 覆盖本地文件 → 重建目录
```

失败只会记一条日志：网络不通、服务端挂了、Key 失效，都退回到本地已有的白名单继续可用。

### 开通商用 / 换 Key

在界面「API 设置」改 Key（或直接改 `config.json` 的 `api.ugi_key`），点一次「同步身份 / 白名单」，白名单会跟着 Key 变——**不需要重装 skill**。商用额度与字体数目在 `http://z-w.vip` 注册后按包月或按次开通；skill 内不收费、不含支付链路。

也可以走本机接口：

```bash
curl http://127.0.0.1:8766/api/identity                    # 当前身份 + 白名单状态
curl -X POST http://127.0.0.1:8766/api/identity/sync       # 重新同步白名单
curl -X POST http://127.0.0.1:8766/api/identity/sync -d '{"new":true}'   # 重新领一套套装
curl http://127.0.0.1:8766/api/identity/apilist            # 服务端 API 清单
```

## 服务端接口

`base url` 是**站点根**（默认 `http://z-w.vip`，界面是可编辑下拉框，启动并发探活自动选可用最快的一个）。三个新版候选入口：

```
http://z-w.vip
http://133023ip678th.vicp.fun/
http://8iblxx.cyj.8okm.com:30202
```

旧版 `ugiapi.z-w.vip` / `ugiapi2.z-w.vip` 与 `/v1/*` 已全部下线，不再出现在候选、探活与路径归一中。字体清单若只回缩水数量（部分网络仅 ~1700 套，低于当前授权白名单 80%），自动切到下一个新版入口取全量；出图同步跟随实际选中的入口。

路径分两层（与服务端挂载一致）：渲染 / 清单 / 额度 / 健康在 `<base>/api/...`，隐含的 `/newid` `/apilist` `/whitekey` 直接挂在 `<base>/...`。统一返回 `{"code":0,"msg":"ok","data":...}`，`code != 0` 即失败。

### 隐含 API（只在超管后台「隐含 API」页展示，挂在**域名根**而非 `/api`）

| 名称 | 路径 | 说明 |
| --- | --- | --- |
| `api-url-new` | `GET\|POST /newid` | 领一套新人 id：免费测试账号 + 密码 + Key，返回 `id/username/password/key/product/level/free_quota` |
| `api-list` | `GET /apilist` | 当前入口 + API 清单与参数（也支持 `/newid?list=1`、`/newid/api-list`） |
| `api-info` | `GET /newid/info` | 服务端可选的轻量探测（不建号）；本技能未封装专用调用，`clean_base` 会识别该后缀做入口归一，调不通不影响出图 |
| `api-whitekey` | `GET /whitekey?key=` | 按 Key 返回该账号可用 mtag 白名单（返回体 payload 内即 mtag 列表） |

> `/newid` 每个 IP 每小时 6 套，密码只在领取时返回一次；丢了就重领一套。这三个接在**域名根**（`http://z-w.vip/newid` …），不在 `http://z-w.vip/api` 下；`clean_base` 负责把用户粘贴的各种写法归一到正确位置。

### 渲染与额度（前缀 `/api`）

| 接口 | 用途 |
| --- | --- |
| `GET /ugi?f=&t=&o=file&g=&w=&sim=1&k=` | **本 skill 唯一渲染通道**（等价别名 `/truetype`）。服务端**字号固定 256**，留边 / 光学校正 / 字距都在 skill 本地处理；`o` 只认 `file`/`b64`，Key 可用 `k=`/`key=`/`X-API-Key` |
| `GET /listfonts?key=&tags=` | 字体清单（按 Key 限定套餐白名单，返回字体名清单与分组信息） |
| `GET /quota` | 额度快照（免费卡次数 / 包月次数 / 按次 API 次数 / 日上限）；收费规则在服务端 |
| `GET /quota/calc?t=` | 额度预估（见下） |
| `GET /health` | 健康检查（返回 `font_assets` / `traditional_fonts` / `zip_fonts`） |

> 服务端**没有** `/render`、`/mtags`、`/fonts` 公开路由（后两者只在 admin/panel 内部）。旧版 `render_v1()`（打 `/render`）已删除——它在真实服务端恒 404，且全仓库无调用方；「新版参数」那套效果由 skill 本地实现。

渲染规则（服务端判定，技能不再复述成计数逻辑）：

- 单行最多 **10 字**（`HARD_MAX_LINE_CHARS`），超出按 10 字一档自动换行；每档计 1 次
- 单次最多 **400 字**（`HARD_MAX_CHARS`）
- 缺字不静默：PNG 响应头 `X-UGI-Missing`，JSON 里 `missing`
- 免费卡强制水印（`w=0` 也关不掉），开通商用档默认关（服务端判定）
- **缺字智能替补（v2.8）**：`/ugi` 支持 `sim` 参数（默认开，发 `sim=1`），主字体缺字时按相似度从近邻字库借字；响应头 `X-UGI-Sim` 与字段 `sim_used`/`substituted` 表示是否替补。配置 `api.ugi_sim=false` 可关闭（发 `sim=0`）；替补权限随字体白名单 Key 校验。
- **额度预估**：`GET /api/quota/calc?t=`（skill 里 `ugi_api.quota_calc()`）先算本次扣次与扣后余额，不实际扣额度。

## 字库资源

- **字库池只使用云端字库**：云端 `/api/listfonts` 只返回字体名（响应里的键名只是字段名，**不是文件格式**），界面只显示字体名本体，不显示目录、也不拼后缀；不再扫描本地磁盘目录。**mtag 与系统只认文件名**（basename 去扩展名）。
- **默认字体口径**：默认调用 `zw.*` 开头的 UGI 云字库（如 `zw.CLAY3_002F`），与之匹配的字库池、示例和默认工作字体全部优先；非 `zw.*` 云字体（如 `hb2050_*` / `alpht` / `hc2029_*`）只在字体名旁作小字说明，或用户明确指定字体时调用，不作为默认推荐。
- **白名单**：`assets/whitelist_usr.json`。**初始化 / 出厂状态恢复的是 API 按次全字库白名单**（`assets/whitelist/whitelist_api.json`，约 4700 套），不是 20 套的 UX 体验卡；一旦有 Key，启动时从服务端拉取并覆盖，因此白名单跟着 Key 走。
- **字库池数量**：按「白名单 ∩ 云端清单」算，无 Key 时也不会退回 20 套。云端 `/api/listfonts` 只回 26 套（UX 免费卡匿名额度）时，字库池按授权白名单展示（约 4700 套），出图时服务端再按 Key 校验套餐范围。
- **mtag 标签清单**：`assets/zw35mtag5k.zip`（JSON 压缩包，约 4700 条记录），供智能 tag 选字与定档；兼容历史 `.dat` / `.pkl` / `.json`。
- **白名单 = mtag 授权 ∩ 云端清单**：只展示「授权里有、云端清单也确实存在」的字体，纯云端渲染。

## 出图规则

- **矩阵渲染**：只出「当前文本行」× 字体策略给出的字体序列，每个字体各 1 张，不做行内混搭；字体数不设硬上限，手动加入的必出。
- **默认出组（推荐）**：出厂默认 `work_fonts` 为 **5 款 zw.* 字体**，`tag_top_n=5`；一次生成回传 **5 组** text-mask 供挑。可按需改成 **3–5 组**（少选几款），风格按骨架差异拉开；同骨架换粗细不算差异。
- **单张间隔**：相邻两张固定等待 `font_interval`（默认 0.1s）。
- **统一自动裁边**：按 alpha 求墨迹边界裁到最紧，再新建画布四周精确补 `mask_margin`（默认 3px，0–16 可调）。
- **「一」不变形**：只按 alpha 求边界、不缩放笔画。
- **光学校正**：按该字体的「国」字字面率放大到统一视觉大小（≤1.20 倍，只放大不缩小）。
- **字距**：`char_gap` 默认 0，在本机按字数均分字格插入透明列，不增加请求；汉字与英文标点混用有切分误差，建议保持 0。

### 计次口径（已移到服务端）

旧版的 `assets/zwcnt.pkl`（六档矩阵 + 已用次数 + 30 天倒计时 + 本地 110% 硬上限）**整块删除**。现在：

- 扣减顺序 免费卡次数 → 包月次数 → 按次 API 次数，全部由服务端在渲染成功时落库；
- 月上限按北京时间每月 1 日重置；包月档另有日上限，按次模式不设日上限；字体数目档位与价格以 `http://z-w.vip` 为准；
- **本地不做拦截**：能不能出图看服务端返回的 403 / 429，本地预判只会和真实额度打架（刚续费、刚换 Key、多端并发时尤甚）；
- 界面上的「剩余时间 / 可用次数」来自 `/api/quota` 实时快照，30 秒缓存。

## 字体基准 assets/zwfnt26xsp.json

每个字体**首次参与出图**时，先渲一个「国」字（缺字自动换「园」「圆」「口」「回」），量出并落盘：`probe` / `probe_ok`、`face`（字面率）、`side{l,t,r,b}`、`optical`（目标字面率 0.90，上限 1.20）、`bytes`/`mtime`（换版自动重测）。

```bash
python scripts/render_cli.py --font-spec --json      # 列出已缓存基准
python scripts/render_cli.py --font-spec             # 人类可读（最多 40 行）
```

> 纯云端字库，本机没有字体文件可扫，**没有 `--rebuild` 这个参数**：基准在各字体首次出图时自动生成并落盘。要强制重测某字体，删掉 `assets/zwfnt26xsp.json` 里对应条目（或整份文件），下次出图会自动重建。

## 界面

顶部三页：**工作台** / **参数** / **API 说明**。
API 设置已合并进「参数」页，放在该页最下面；「测试云接口」右侧是「初始化」按钮（恢复出厂模式）。「debug 模式」勾选后，出图日志会输出**实际调用的 API 命令（含完整 Key，便于复制复现）**，失败时再附服务端**原始 err 响应**。「API 说明」是独立的文档页，用表格列出当前可用接口，并提供「集成测试」按钮（入口探活 → 白名单 → 额度 → 渲染 1 字）；集成测试同样输出完整 debug（每步的实际请求命令 + 原始响应），渲染那步与真实出图同走 `/api/ugi`。

| 区域 | 内容 |
| --- | --- |
| 上左 · 字库池 | 白名单字体（按家族分组，只显示字体名）、搜索（字体名优先，名称不命中的关键词再走 tag 矢量搜索）、全选 / 清空、**按 tag 勾选**、**加入 →** |
| 上右 · 当前选择字体 | 标题显示「已选择 N 字体」；移除、清空；手动加入的置顶保底 |
| 中左 · 文本池 | 多行文本、当前文本行、生成 / 中断 / 结束 |
| 中右 · 智能 tag | 当前 tag（**仅空格分隔**，多 tag 为 OR）、tag 快捷标签、预设（名称含 `·` 的拆成独立 chip，点哪片按哪片搜）、底部嵌「字体策略」 |
| 下 · 进度与结果 | 进度条、结果缩略图（棋盘格底）、日志 |

顶部三个 pill 的口径：**可用字体总数 = 白名单 ∩ 字库池**（授权里有、池子里也确实找得到的才算）；**剩余时间**：免费卡从领卡日起算 30 天，包月档按开通到期日，长期档显示「长期」；**可用次数**来自服务端 `/api/quota`。logo 右侧固定显示 `ugi-font`；价格与套餐不在 skill 展示，以 `http://z-w.vip` 为准。

**参数** → 字号 / 留边 / 字距 / 输出格式 / 光学校正 / 输出目录。字色底色已固定为白字透明底，不再提供配置项。

**API 设置** → **base url**（站点根，可编辑下拉：可直接输入，也能从 `http://z-w.vip` / 两个内网穿透镜像里选；打开页面并发探测 `<base>/api/health`，自动选中可用且最快的一个）、**ugi api url**（由 base url 自动推导为 `<base-url>/api/ugi`，可手改）、超时、**授权 Key**（同样可编辑下拉：手打新 Key 或从历史里选回；旁边「清除」会清空 Key、重置白名单并重新领取一张 UGI 免费卡）；收费与开通统一在 `http://z-w.vip`，界面不再显示价格。、**ugi 演示站**（同样是可编辑下拉 + 自动探测，默认 `http://z-w.vip`）、测试云接口。服务端启动时也会做一次入口自愈：当前 base 不通就自动切到可用的那个并写盘（`adopt_base` 会同时重算 `ugi_endpoint=…/api/ugi`、`ugi_listfonts=…/api/listfonts`、`api_url_new=…/newid`）。云端字库清单不再提供「启动时自动下载」开关：本地没有白名单、Key 变了、或换 Key 后与本地不一致时，自动重下并重建目录；其余情况走缓存。

**超级后台**（隐藏页）：地址栏加 `#admin`，或连点左上角 logo 5 次进入。两个 Tab：「新人套装」可领取免费测试账号 / 密码 / Key，并一键写入当前身份（同步刷新白名单与字库池），也可复制整套信息；「隐含 API」只在超级后台出现，普通页面不发任何请求，提供 `<base>/newid`、`<base>/apilist`、`<base>/whitekey` 三个接口的定义与「测试」按钮。同页还展示 `assets/ugi-logo-512.jpg`、`assets/zw35mtag5k.zip`、`assets/whitelist_usr.json` 的资源状态与白名单 / 云端清单统计。

字库池按**字体家族**分组，同族多字重折叠成一组，分家时忽略文件名里的数字（`zw.ACIDBRANCH1/2/7/9` → `zw.ACIDBRANCH`）。

**字库池搜索**（两段式）：先按字体名 / 文件名 / 家族名做关键词匹配；没有名称命中的关键词，再交给 `/api/font-search` 做 tag 语义匹配（矢量搜索）。搜索框不拆英文点（字体名自带点，如 `zw.CLAY3_002F`）。

**tag 快捷标签**常驻在「智能 tag」面板里（原在字库池搜索栏下方）：点一下即填入「当前 tag」并执行「按 tag 勾选」。当前 tag **只用空格分隔**；点号 / 顿号 / 逗号等不再是分隔符。预设名称里的 `·` 会在展示时拆成独立 chip，点击填入的是单个 tag（不含分隔符）。

**按 tag 勾选**（原「按 tag 同步」）：按当前 tag 做矢量搜索，**命中字体单独成一屏并全部勾选**（不再混在 4700 个字体里看不出反应）；点「清除 tag 筛选」回到完整字库池，勾选保留。再点「加入 →」才写进「当前选择字体」。

## 参数要点

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `font_size` | 160 | 字号 `s` |
| `mask_margin` | 3 | 裁边后四周留白 |
| `mask_bits` | 1 | 1 = 1bit png；32 = RGBA |
| `char_gap` | 0 | 字距（本机后处理） |
| `font_interval` | 0.1 | 单张间隔（秒） |
| `output_dir` | `d:\ugi-out` | 输出目录 |
| `filename` | `{index:03d}_{font}_{text}_{split}` | 平铺，不建子目录 |

## 字体策略

由 `scripts/render_engine.py::matrix_font_plan()` 在本次生成时决定，切换立即生效。

| 模式 | 行为 |
| --- | --- |
| 智能tag（默认） | jieba 分词 + 关键词提取 → 与 tag-pools 匹配 → 按相关度排列当前选择字体 |
| 随机 | 打乱当前选择字体顺序 |
| 指定 | 顺序不变，每个字体各 1 张 |

三种策略都出「当前选择字体」全集（界面所见即出图所用），区别只在顺序与自动重算时机；手动加入的字体在任何策略下都必出。

tag-pools 来自 `assets/zw35mtag*.zip`：约 4700 个字体、7 个维度、15040 个中英标签，含 86 组场景同义桥接（如「霓虹 → 发光边缘 / 未来感 / 科技感」）。字体 id 做 exact / stem / series 三级映射。

## 智能 tag

纯本地 NLP：`jieba.cut(HMM=False)` 分词 → `jieba.analyse` 提关键词 → 与词级打分合并排序；未装 jieba 时降级为内置零依赖分词器，**缺库也绝不让渲染失败**。

光标切行、编辑本行时自动重新识别（280ms 防抖，正在手改 tag 框时不抢输入）。6 个预设：赛博霓虹 / 国风水墨 / 可爱圆体 / 故障电竞 / 极简品牌 / 金属综艺。

tag 串统一**仅空格分隔**（点号 / 顿号 / 逗号等不再当分隔符）。关键词匹配与搜索恒为 **OR 模式**：任一 tag（含场景别名 / 子串）命中即入选，命中越多相关度越高、排序越前；不再有「指定 tag」栏，也不再做 AND 强制并入。

## 命令行

```bash
python scripts/render_cli.py --list-fonts
python scripts/render_cli.py --text "会挣钱的智能体" --json
python scripts/render_cli.py --text "富贵吉祥" --split-mode char --margin 3
python scripts/render_cli.py --font-spec --json
python scripts/check_env.py --selftest --json
python scripts/usage.py --status        # 当前服务端额度
python scripts/usage.py --detect        # 当前档位识别
```

## 本机 API

服务默认 `http://127.0.0.1:8766`，仅监听回环。完整路由以 `doc/api_reference.md` 为准，按用途归类：

| 类 | 接口 |
|---|---|
| 状态 / 配置 | `GET /api/health`、`GET\|POST /api/config`、`GET /api/check`、`GET /api/selftest`、`GET /api/state`、`POST /api/reset` |
| 字库 / 字体 | `GET /api/catalog-status`、`GET\|POST /api/catalog`、`GET /api/fonts`、`POST /api/work-fonts`、`POST /api/font-search`、`GET /api/font-spec`、`POST /api/font-spec` |
| tag / 文本 | `GET /api/tag-pools`、`GET /api/tag-presets`、`GET /api/tags`、`POST /api/tag-match`、`GET\|POST /api/segment`、`GET\|POST /api/smart-tag`、`GET /api/hot-lines` |
| 渲染 / 控制 | `POST /api/probe`、`POST /api/render`、`POST /api/pause`、`POST /api/stop`、`GET /api/preview` |
| 身份 / Key | `GET /api/identity`、`GET /api/identity/apply-key`、`GET /api/identity/clear-key`、`GET /api/identity/new-user`、`GET\|POST /api/identity/sync`、`GET /api/identity/apilist` |
| 额度 | `GET /api/usage`、`POST /api/usage/reset`、`POST /api/usage/sync` |
| 入口 / API 清单 | `GET /api/bases`、`GET /api/standards`、`GET /api/apis`、`GET /api/docs`、`GET /api/open-folder`、`GET /api/license` |
| 后台 / 隐含命令 | `GET /api/admin/hidden`、`POST /api/admin/hidden-api`、`GET /api/admin/api-check`、`POST /api/admin/api-check/verify`、`POST /api/admin/api-check/verify-one`、`GET /@command:newid\|apilist\|whitekey`、`GET /api/command`、`GET /api/command/proxy` |
| 恢复出厂 | `POST /api/factory-reset` |

`GET /api/usage` 返回的是与旧版兼容的键名（`used` / `cap` / `remaining` / `days_left` / `level` …），数值来自服务端 `/api/quota`，界面无需改动。

**全量清单（80 项）**：`doc/api_reference.md` 末尾的「全量 API / 命令 / 参数清单」按四组列全——云端 API 11、本机 API 53、Skill 命令 6、配置参数 10；后台「API 说明 → API Check」页签展示的就是这份清单，可逐条真实「验证」。本机路由与 CLI 参数由 `api_registry.py` 用 AST 从源码实时抓取，不会与代码漂移。查某个接口的参数，优先看这张表。

**换 Key / 初始化后的额度归零**：`identity.apply_key()` 与 `factory_reset.reset()` 都会作废额度快照（`usage.invalidate_cache()`）；前端「生成新人 id」和「初始化」成功后立即重拉 `/api/usage`，顶栏的剩余时间 / 可用次数会回到**新账号**的初始值，不再停留在旧账号数字。配额仍以服务端 `/api/quota` 为准。

## 文件结构

```
ugi-font/
  SKILL.md / README.md / LICENSE.txt / config.json
  assets/    whitelist_usr.json（跟随 Key 的白名单）· whitelist_usr.bundled.json（随包原件）
             zw35mtag5k.zip（标签清单）· zwfnt26xsp.json（国字基准）
             hot_lines.json · stopwords.txt · 证书 · logo
  scripts/   ugi_api（服务端客户端）· identity（身份 + 白名单）· usage（服务端额度外壳）
             ugi_core · font_spec · tag_pools · smart_tag · quick_cut · catalog
             font_selector · truetype_api · render_engine · server · render_cli · check_env
             paid_entry（平台调用入口，服务端计费）
  ui/        index.html · app.js · style.css · logo.jpg
  doc/       README · user-guide · cli-cheatsheet · api_reference · copyright
  templates/ config.example.json
```

## 常见问题

- **启动后提示「身份未就绪」**：三个入口都不通，或 `/newid` 被限流（每 IP 每小时 6 套）。检查网络后重启，或手动在「API 设置」填一个已有 Key。
- **白名单没更新**：`api.ugi_key` 与 `identity.key` 不一致时以 `api.ugi_key` 为准；改完点一次「同步身份 / 白名单」。
- **403 字体不在套餐范围**：该字体不在当前 Key 的白名单里；换字体，或到 `http://z-w.vip` 按字体数目开通对应档位。
- **429 今日调用已达上限**：免费卡每天 10 次，等北京时间 0 点重置，或到 `http://z-w.vip` 注册领卡 / 开通包月。
- **输出图看着全白**：白字蒙版在白底查看器里不可见，贴到深色底看。
- **某个字体出不了图**：多为字体文件损坏或缺中文字形，启动前会预检并写日志。

## 版权与授权

UGI 系列由 z-w.vip 提供官方 API 与授权服务，字形著作权归《中华大字库》权利人所有；未经权利人许可的第三方渠道不构成合法授权。官方站 `http://z-w.vip`。**所有 UGI skill 均免费**；注册送 UGI 免费卡，商用按字体数目 / 包月在网站开通，鉴权、计费与结算全部由服务端完成，skill 内不含支付链路。免费卡仅限个人学习评估、不可商用；开通后按授权范围用于自身作品，禁止转售、分发、嵌入、训练与再授权，其他用途需另行取得授权。
