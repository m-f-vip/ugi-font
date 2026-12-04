# 本机 API 参考

服务地址 `http://127.0.0.1:8766`，仅监听回环地址。所有接口返回 JSON（图片接口返回二进制），字段 `ok` 表示成败。

## GET

| 接口 | 说明 |
| --- | --- |
| `/api/health` | 版本、Pillow 状态、Python 版本、授权信息、**自动识别出的产品档位 `product`** |
| `/api/config` | 完整配置 + 目录状态 + 授权 + 字库状态 + tag-pools + 字体基准统计 |
| `/api/catalog-status` | 字库准备进度；`ready` 为 true 即就绪 |
| `/api/catalog?refresh=1` | 触发字库刷新（后台线程），返回当前目录快照 |
| `/api/fonts` | 纯云端字体清单（无本地通道参数）；`?tags=1` 附带字库池的 tag 集合与 tag 池 |
| `/api/admin/hidden` | 超级后台快照：资源文件状态、隐含 API 定义、当前身份、白名单 / 云端清单统计 |
| `/api/tag-pools` | tag-pools 统计与维度 |
| `/api/tags?q=&limit=` | tag 联想 |
| `/api/tag-presets` | 6 个智能tag 预设（`name` / `text` / `hint`） |
| `/api/hot-lines` | 内置语句池 |
| `/api/segment?text=` | 分词结果 |
| `/api/smart-tag?text=&topk=&follow=` | 智能 tag 提取 |
| `/api/font-spec?paths=` | 字体基准（只读已缓存；传 `paths` 补测这几个）。云端无本机字体文件，无全量重建，基准首次出图自动建 |
| `/api/license` | 授权信息 |
| `/api/state` | 任务状态、进度、日志、结果、错误、被剔除字体 |
| `/api/check` | 环境检查 |
| `/api/preview?file=<绝对路径>` | 输出目录内的 PNG；越界返回 **403** |
| `/api/docs?name=` | 文档 Markdown |
| `/api/open-folder` | 在资源管理器打开**输出目录**（忽略路径参数） |
| `/api/identity` | 当前身份（去密码）+ 白名单状态 + Key 尾号 |
| `/api/identity/apply-key?key=` | 用给定 Key 重新拉白名单并重建字库池（后台线程） |
| `/api/identity/clear-key` | 清空 Key、重置白名单并重新领一套免费身份 |
| `/api/identity/new-user` | 领一套新人套装 → 设为当前 Key → 重下白名单 → 重建字库池 |
| `/api/identity/sync?new=1` | 重新同步白名单；`new=1` 重新领一套（主用法是 POST） |
| `/api/identity/apilist` | 服务端 API 清单 |
| `/api/usage` | 服务端额度快照（兼容旧键名 `used/cap/remaining/days_left/level…`）；可带 `cycle=` |
| `/api/bases?timeout=` | 并发探测全部候选入口，返回可用优先 + 延迟 + 建议 |
| `/api/standards?timeout=` | 并发探测演示站候选 |
| `/api/apis` | 当前入口 + API 清单与参数（`ugi_api.apilist`） |
| `/api/selftest` | 集成测试：入口探活 → 白名单 → 额度 → 渲染 1 字（渲染那步扣 1 次） |
| `/api/admin/api-check` | 后台 API Check 全量清单（云端 API + 本机 API + CLI 命令 + 配置参数） |

## 隐含命令 / 命令代理（GET）

| 接口 | 说明 |
| --- | --- |
| `/@command:newid` | 隐含命令：新建新人 id 套装（等价 `/api/command/newid`） |
| `/@command:apilist` | 隐含命令：当前 API 清单与参数（等价 `/api/command/apilist`） |
| `/@command:whitekey?k=<key>` | 隐含命令：按 Key 返回白名单（等价 `/api/command/whitekey`） |
| `/api/command` | 三个隐含命令的名字与 `<base-url>@command:xxx` 拼法 |
| `/api/command/proxy?url=<base-url>@command:xxx` | 把拼好的命令地址原样转发给云端；云端不支持返回 **502** |

## POST

| 接口 | 请求体 | 说明 |
| --- | --- | --- |
| `/api/config` | `{config: {...}}` | 深合并后写盘，返回回读结果 + 目录状态；换 Key 触发后台重同步 |
| `/api/catalog` | `{cloud: bool}` | 强制刷新字库 |
| `/api/work-fonts` | `{tags, top_n}` | 按 tag（空格分隔，OR 模式）匹配当前选择字体 |
| `/api/font-search` | `{words, limit, tag_only}` | 字库池搜索：先按字体名，名称不命中的词再走 tag 矢量搜索；`tag_only=true` 全部按 tag（「按 tag 勾选」用） |
| `/api/tag-match` | `{tags, top_n}` | tag 匹配详情（含扩展词与排序结果） |
| `/api/segment` | `{text}` | 分词（长文本走 body） |
| `/api/smart-tag` | `{text, topk, follow, tokens}` | 智能 tag 提取 |
| `/api/font-spec` | `{paths: [...], font_index}` | 补测这些字体的基准，返回 `created` 与 `rows` |
| `/api/probe` | `{text, font, size, key, timeout, endpoint}` | 测试云接口，返回 base64 预览，不写文件 |
| `/api/render` | `{text, options, render_matrix}` | 启动渲染任务；上一个是 running（未点结束）返回 409，已在收尾则接管 |
| `/api/pause` | `{paused: bool}` | 中断 / 继续（任务正在结束中返回 409） |
| `/api/stop` | — | 结束当前任务，立即返回 `{stopping, usage}` |
| `/api/reset` | — | 清空任务状态（**不动次数与时间**） |
| `/api/usage/reset` | `{tag?, hard?}` | 兼容占位：`usage.reset()` 回 `ok=false, reason=server_managed`；额度由服务端管理（界面不设按钮） |
| `/api/usage/sync` | `{cycle / cycle_end / cycle_id / CycleEndTime?, force?}` | 透传服务端周期标识，本地不落计数 |
| `/api/identity/sync` | `{new: bool}` | 重新同步 / 重领套装（文档主用法） |
| `/api/factory-reset` | `{confirm: true, keep_work?}` | 恢复出厂：清身份/Key/白名单/工作区，先备份到 `factory_backup/` |
| `/api/admin/hidden-api` | `{name, base?, key?, apply?, remark?}` | 测试隐含 API：`newid`/`apilist`/`whitekey`；`apply=true` 写入当前身份并刷新白名单 |
| `/api/admin/api-check/verify` | — | 逐条生成完整命令并真实执行（有副作用 / 耗时项跳过） |
| `/api/admin/api-check/verify-one` | `{group, name}` | 单行「验证」：真实执行这一条（含副作用项） |

### 隐含命令（`<base-url>@command:xxx`）

三个命令只在**超级后台**（地址后加 `#admin`）的「隐含 api」页签出现，工作台与
API 说明里没有入口。命令名统一挂在基址后面：`<base-url>@command:newid`。

| 命令 | 请求 | 返回字段 |
| --- | --- | --- |
| `@command:newid` | `GET /@command:newid` | `username` / `password` / `key` / `level` / `source`（`cloud` 或 `local`），另附 `id` / `uid` / `product` / `key_mask` |
| `@command:apilist` | `GET /@command:apilist` | `apis[]`（每条含 `name` / `path` / `method` / `params[]` / `desc`）、`count` / `local_count` / `cloud_count` / `verified` |
| `@command:whitekey` | `GET /@command:whitekey?k=<key>` | `key_mask` / `level` / `product` / `count` / `mtag_list[]` / `source` |

- 云端优先：先请求 `<base>/@command:xxx`，云端没实现就退到它的原生路由
  （`/newid`、`/apilist`、`/whitekey`），仍不行才本地兜底
  （`newid` 本地生成新人身份，`whitekey` 按分档清单 `assets/whitelist/whitelist_{档}.json` 取）。
- **Key 不回显**：返回里只给打码后的 `key_mask`（前 6 位 + 省略号 + 后 4 位）。
- `GET /api/command/proxy?url=<base-url>@command:xxx` 只转发云端的命令形式，
  云端不支持就返回 **502** 与云端原始报错，不静默降级。

### 产品档位怎么自动确定（`product`）

`GET /api/health` 与 `paid_entry.py` 都会回传 `product`：`sku / display_name / position / library / price / unit_price / monthly_cap / font_count / source / tag_file`。

各 SKU 的 mtag 清单为 `assets/zw35mtag*.zip`（本档 `zw35mtag5k.zip`），启动时自动搜索并按档次匹配；定档按清单里的字体记录数就近落档：

档位、额度与价格由服务端按 Key 判定，本 skill 不展示价格与套餐，统一以 http://z-w.vip 为准（注册送 UGI 免费卡）；`product` 只作归因标识，不代表已开通商用授权。

`source` 记录这次是怎么认出来的（`usage.detect_product()`）：`identity`（身份 `level` 命中档次，最优先）/ `whitelist`（白名单字体数就近落档，正常路径）/ `config`（清单读不到，回落 `product_tag`）/ `none`。`--detect` 与 `--scan` 指定路径时固定为 `path`。

`tag_file` 可以直接写**目录**（如 `../ugi-sum/ugi-font500`），会自动按档次取目录里的 `zw35mtag*.zip`；历史 `zwfnt26mtag*.dat/.pkl/.json` 仍可识别。`tag_file` 也可直接指向某个 `.zip`。

命令行自检：

```bash
python scripts/usage.py --detect                              # 按 config.json 当前 tag_file
python scripts/usage.py --detect ../ugi-sum/ugi-font500    # 指定档次
python scripts/usage.py --scan   ../ugi-sum                # 六档一次列全
```

`GET /api/usage` 的 `tier` 里同时给出 `position`（定位）与 `unit_price`（每款单价），界面顶栏的 `title` 提示就是这组字段拼的。

### 额度与扣次：全部由服务端负责（v2）

`assets/zwcnt.pkl` 六档本地计数**已整块删除**。`scripts/usage.py` 只是服务端
`/api/quota` 的只读外壳：免费次数 → 订阅次数 → API 次数的扣减、月度与日上限、
是否封禁，全部在服务端渲染成功时落库。关键取舍是**本地不做拦截**：
`can_render()` 恒返回 `allowed=True`，能不能出图看服务端返回的 403 / 429，
本地预判只会和真实额度打架（刚续费、刚换 Key、多端并发时尤其明显）。

界面上的「剩余时间 / 可用次数」来自 `GET /api/usage`（服务端 `/api/quota` 快照，
30 秒缓存），不是本地文件。

| 兼容入口 | 现状 |
| --- | --- |
| `GET /api/usage?cycle=…`、`POST /api/usage/sync` | 只解析并透传周期标识，本地不落计数；`sync_cycle()` 回 `changed=false, reason=server_managed` |
| `POST /api/usage/reset` | 兼容占位：`usage.reset()` 回 `ok=false, reason=server_managed`，本地无计数可清（**界面不设按钮**） |
| `POST /api/render` 的 `cycle` | 由服务端判定周期；本地只取一份快照给界面 |

**入口版本**：全部只走新版 `<base>/api/*`。旧版 `ugiapi.z-w.vip` / `ugiapi2.z-w.vip` 与 `/v1/*` 已从候选、探活和路径归一中删除。字体清单先取探活选中的新版入口；若返回数明显低于当前授权白名单（低于 80%，如只回 1700 套），自动切到 `base_urls` 里的下一个新版备用入口，渲染同步跟随该入口。

服务端返回 `403`（字体不在套餐范围 / 被封禁）或 `429`（今日调用达上限）时，
文案原样透给用户；等北京时间 0 点或换付费 Key 后自然恢复。

### 剩余时间怎么算（`days_left / period_days`）

`usage.status()` 给出四种来源，都只影响显示，**到期停服仍由平台负责**：

| `days_left_source` | 场景 | 计算 |
| --- | --- | --- |
| `api` | 按次计费账号 | 无订阅到期、无 30 天免费期，`days_left=0` |
| `cycle` | 服务端下发了订阅到期 `sub_expire` | 按到期日倒计时，分母固定 30 天 |
| `register` | 免费版，从领取套装那天（`identity.fetched_at`）起算 | 30 天递减，取不到注册日时退到白名单同步日 |
| `server` | 上面都没有 | 退回「本月剩余自然天数」，分母同值 |

`cycle_end` 已过而服务端未下发新周期时 `cycle_expired=true`：次数保留、天数仍按上述口径
展示，不停服、不拦出图。

### 结束 / 中断的时序

| 步骤 | 服务端 | 界面 |
| --- | --- | --- |
| 点「结束」 | `CANCEL` 置位、`PAUSE` 清位、`stopping=true`，**立刻**回 `{ok, stopping, usage}` | 中断按钮立即回到「中断」并禁用、结束按钮禁用、状态标签变「正在结束」，不等最后一张图 |
| 收尾 | 正在渲染的那 1 张跑完即停（间隔改成 30ms 切片睡眠，最多等 30ms）；结果落 `STATE`，随后 `stopping=false` | 轮询到 `status != running` 后：生成按钮恢复、状态标签回「空闲」、toast 显示「已结束 · 已出 N 张 · 本月已用 X/Y 张」 |
| 超时兜底 | — | 15s 仍未确认（卡在一次云端请求里）则前端强制复位，允许重新生成 |

次数由服务端按成功出图张数扣减；中途结束**不回退**：出了几张服务端就记几张，剩余次数同步减少。

### POST /api/render

```json
{
  "text": "富贵吉祥\n一",
  "render_matrix": true,
  "options": {
    "font_size": 160, "mask_margin": 3, "optical_fit": true,
    "font_mode": "smart_tag", "smart_tag": "国风 书法",
    "output_modes": ["single"],
    "work_fonts": ["CLAY3_黏土体系列/zw.CLAY3_001F"],
    "manual_fonts": [], "output_dir": "d:\\ugi-out"
  }
}
```

返回（已带用量快照）：

```json
{ "ok": true, "status": "running", "total": 14, "groups": 2,
  "font_mode": "smart_tag", "work_fonts": 1, "render_matrix": true,
  "mask_margin": 3, "output_modes": ["single"], "output_dir": "d:\\ugi-out",
  "usage": { "tag": "ugi-font5k", "used": 3, "cap": 8000, "remaining": 7997,
             "days_left": 30, "period_days": 30, "days_left_source": "register",
             "level": "ok", "message": "",
             "tier": {"display_name": "UGI 字库 5000"} } }
```

`GET /api/state` 同样带 `usage` 与 `stopping`：一个轮询就能同时刷新进度、按钮与次数。

`total` = 输出单元数 × 可用字体数（`render_matrix` 为 true 时）。张数的唯一事实源是 `ugi_core.build_render_jobs()`，服务端、命令行与渲染主循环共用。

界面固定传 `output_modes: ["single"]`（整行一张）；`skipped` 是本次任务里预检不通过、被剔除的字体名。

tag 串统一**仅空格分隔**（`tag_pools.input_tags()` / `split_tags()` 只按空白拆分，点号 / 顿号 / 逗号等不再是分隔符）。`/api/work-fonts` 与 `font_selector.plan()` 都只用「当前 tag」；多 tag 恒为 **OR**：任一 tag（含场景别名 / 子串）命中即入选，命中越多排序越前。原「指定 tag」栏与 `specified_tag` 参数已移除。

### 参数 ↔ UGI-API 字段

`options` 里的渲染参数与 UGI-API 的 GET 参数一一对应：

| 界面字段 | options 键 | 说明 |
| --- | --- | --- |
| 字号 `s` | `font_size` | 基准字号，所有字体都用它 |
| 输出格式 `o` | `api.ugi_output_format` | `png` / `b64`（界面显示 png，传给接口仍是 `o=file`，接口只认 `file` / `b64`） |

> 字色 / 底色不再提供配置：产物固定为白字透明底 1bit mask（由服务端按 `FFFFFF` / `000000` 出图后本地转 1bit）。
| 文本 `t` | `text` 与 `current_text` | 文本池每行一组；「当前文本行」可直接编辑，光标切行时智能 tag 同步 |
| 排版方向 `d` | — | 隐含固定 `ltr`，不可配置 |
| mask 留边 | `mask_margin` | 本机裁边补边像素，默认 3 |
| 字距 | `char_gap` | 本机切列插入像素，默认 **0**；汉字和英文、标点混用会有切分 bug，建议 0 px |


### GET /api/state 的结果项

```json
{ "file": "d:\\ugi-out\\001_zw.DESIGNER7_002F.ttf_富贵吉祥_single.png",
  "width": 605, "height": 151, "bytes": 4512,
  "mode": "RGBA", "bits_per_pixel": 32, "format": "PNG", "frames": 1,
  "font": "zw.DESIGNER7_002F.ttf", "font_used": "d:\\ugi-fonts\\zw.DESIGNER7_002F.ttf",
  "source": "local", "text": "富贵吉祥", "index": 1, "group": 1,
  "mode": "single", "unit": 1, "font_mode": "specified", "tags": "",
  "mask_margin": 3, "font_size": 190, "optical": 1.188 }
```

> `mode` 在图像属性里表示 `RGBA`；任务对象里的 `mode` 表示输出方式（`single` / `char` / `multi`），两者同名不同层。

`pad` 不在结果里、由像素决定：用 `GET /api/preview` 取图后按 alpha 边界测量，或用 `render_cli.py --inspect` 校验，正常等于 `[mask_margin] × 4`。

## 平台调用（无界面入口 `scripts/paid_entry.py`）

平台侧其他 skill 调 UGI 时走这个入口：一次调用同时拿回 **mask + 次数 + 时间**，
不用再查一次额度。

```bash
python scripts/paid_entry.py --text "富贵吉祥" --fonts "组名/zw.CLAY3_001J" --json
echo '{"text":"富贵吉祥","fonts":["组名/zw.CLAY3_001J"]}' | python scripts/paid_entry.py --stdin --json
```

返回（`--json` 时图片在 `images[].png_base64`；不带 `--json` 时落盘到 `out_dir` / `files`）：

```json
{
  "ok": true, "channel": "cloud", "bits_per_pixel": 1,
  "edition": "ugi-font5k", "edition_name": "UGI 字库 5000+",
  "product": {"sku": "ugi-font5k", "source": "whitelist", "font_count": 4714,
              "display_name": "UGI 字库 5000", "position": "至尊版",
              "library": 5000, "price": 299, "unit_price": 0.0598, "monthly_cap": 8000},
  "text": "富贵吉祥", "count": 2, "skipped": [],
  "elapsed": 1.55,
  "usage": {
    "tag": "ugi-font5k", "month": "2026-11",
    "used": 55, "cap": 8000, "remaining": 7945, "hard_cap": 8000, "buffer_left": 7945,
    "days_left": 30, "period_days": 30, "days_left_source": "register",
    "first_ts": null, "last_active": null, "rolled": "",
    "cycle_id": "", "cycle_end": null, "cycle_seq": 0, "cycle_source": "server",
    "level": "ok", "message": "",
    "free_quota": 10, "count_quota": 0, "daily_limit": 0, "daily_used": 0,
    "sub_active": false, "api_mode": false, "username": "", "white_list_count": 4714,
    "server_status": "active", "offline": false,
    "tier": {"name": "ugi-font5k", "display_name": "UGI 字库 5000",
             "library": 5000, "price": 299, "unit_price": 0.0598,
             "monthly_cap": 8000, "position": "至尊版"}
  },
  "images": [{"font": "组名/zw.CLAY3_001J", "width": 444, "height": 118,
              "bits": 1, "png_base64": "..."}]
}
```

要点：

- **产品身份**：`edition` / `edition_name` / `product` 由 mtag 清单的记录数自动定档（见上一节），
  `paid_entry.py` 里只需把 `EDITION_MTAG` 指到本档清单，不用逐档改代码。
- **计次**：服务端按成功出图张数扣减；非白名单字体计入 `skipped` 且不出图。本地 `can_render()`
  恒放行，额度不足由服务端返回 403 / 429 —— 此时返回 `ok:false` 并附 `usage`（退出码 2），不会出图。
- **时间**：`days_left` + `period_days`、`days_left_source`（`api`/`cycle`/`register`/`server`）
  全部来自服务端 `/api/quota` 快照；v2 本地不再持有 zwcnt.pkl，`first_ts`/`last_active` 恒为 `null`。
- **到期**：`cycle_end` 已过而服务端未发新标识 → `cycle_expired=true`，次数保留、天数仍按上述口径，
  不停服也不钉死 0 天；到期收回权限由平台负责。
- **间隔**：每张之间固定 `font_interval`（默认 0.1s），与工作台一致。
- 命令行渲染器 `render_cli.py` 同样打印服务端额度 `usage`；本机预览 / 自检加 `--no-count`
  走只读快照、不触发额外扣次动作。

## 全量 API / 命令 / 参数清单（80 项）

后台「API 说明」页的 **API Check** 页签展示的就是这份清单，可逐条「验证」。本机路由与 CLI 参数由 `api_registry.py` 用 AST 从源码实时抓取，避免文档与代码漂移。云端渲染接口只有 `/ugi`（等价 `/truetype`）；`newid`/`apilist`/`whitekey` 挂在**域名根**，不在 `/api` 下。

### 云端 API（11 项）

| 名称 | 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- | --- |
| api-ugi | GET | `/ugi` | f*、t*、o、g、w、sim、k | 渲染 1bit PNG 文字蒙版（服务端渲染，本 skill 默认通道；等价路径 /truetype；字号服务端固定 256，留边/光学校正/字距都在 skill 本地处理） |
| api-listfonts | GET | `/listfonts` | key、tags | 云端字体清单（按 Key 限定套餐白名单，返回 ttf 名单 + ttf_groups） |
| api-quota | GET | `/quota` | X-API-Key | 额度、套餐与扣减规则（免费次数 / 订阅次数 / API 次数 / 日上限） |
| api-quota-calc | GET | `/quota/calc` | t*、X-API-Key | 预计本次扣减次数与扣后余额，不实际扣额度（v2.8） |
| api-health | GET | `/health` | 无 | 健康检查（返回 font_assets / traditional_fonts / zip_fonts 计数） |
| api-url-new | GET/POST | `/newid` | remark、inv | 领一套新人 id 套装（服务端挂在**域名根** /newid，非 /api/newid）；每 IP 每小时 6 套，密码只在领取时返回一次 |
| api-list | GET | `/apilist` | 无 | 当前入口清单、API 清单与参数（服务端挂在**域名根** /apilist） |
| api-whitekey | GET | `/whitekey` | key | 按 Key 返回该账号可用的 mtag 白名单与套餐档位（服务端挂在**域名根** /whitekey，payload 内即 mtag 列表，无独立 /mtags 路由） |
| command-newid | GET/POST | `/@command:newid` | remark、inv | 隐含命令：新建一套新人 id 套装并返回该用户（云端优先，本地兜底） |
| command-apilist | GET | `/@command:apilist` | 无 | 隐含命令：返回当前 API 清单与参数（云端优先，代码登记表兜底） |
| command-whitekey | GET | `/@command:whitekey` | k | 隐含命令：根据 Key 返回该 Key 的白名单（云端优先，本地分档兜底） |

### 本机 API（53 项）

| 名称 | 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- | --- |
| hot-lines | GET | `/api/hot-lines` | 无参数 | tag / 文本 |
| segment | GET | `/api/segment` | text | tag / 文本 |
| segment | POST | `/api/segment` | text | tag / 文本 |
| smart-tag | GET | `/api/smart-tag` | text、topk、follow、tokens | tag / 文本 |
| smart-tag | POST | `/api/smart-tag` | text、topk、follow、tokens | tag / 文本 |
| tag-match | POST | `/api/tag-match` | top_n、tags | tag / 文本 |
| tag-pools | GET | `/api/tag-pools` | 无参数 | tag / 文本 |
| tag-presets | GET | `/api/tag-presets` | 无参数 | tag / 文本 |
| tags | GET | `/api/tags` | q、limit | tag / 文本 |
| api-check | GET | `/api/admin/api-check` | 无参数 | 后台 / 隐含 |
| verify | POST | `/api/admin/api-check/verify` | 无参数 | 后台 / 隐含 |
| verify-one | POST | `/api/admin/api-check/verify-one` | group、name | 后台 / 隐含 |
| hidden | GET | `/api/admin/hidden` | 无参数 | 后台 / 隐含 |
| hidden-api | POST | `/api/admin/hidden-api` | name、base、key、remark、invite、apply | 后台 / 隐含 |
| catalog | GET | `/api/catalog` | refresh、cloud | 字库 / 字体 |
| catalog | POST | `/api/catalog` | cloud | 字库 / 字体 |
| catalog-status | GET | `/api/catalog-status` | 无参数 | 字库 / 字体 |
| font-search | POST | `/api/font-search` | words、q、tag_only、limit | 字库 / 字体 |
| font-spec | GET | `/api/font-spec` | paths | 字库 / 字体 |
| font-spec | POST | `/api/font-spec` | font_index、paths | 字库 / 字体 |
| fonts | GET | `/api/fonts` | 无参数 | 字库 / 字体 |
| pause | POST | `/api/pause` | paused | 渲染 / 控制 |
| preview | GET | `/api/preview` | file | 渲染 / 控制 |
| render | POST | `/api/render` | options、text、render_matrix | 渲染 / 控制 |
| reset | POST | `/api/reset` | 无参数 | 渲染 / 控制 |
| stop | POST | `/api/stop` | 无参数 | 渲染 / 控制 |
| apis | GET | `/api/apis` | 无参数 | 状态 / 配置 |
| bases | GET | `/api/bases` | timeout | 状态 / 配置 |
| check | GET | `/api/check` | 无参数 | 状态 / 配置 |
| config | GET | `/api/config` | 无参数 | 状态 / 配置 |
| config | POST | `/api/config` | config | 状态 / 配置 |
| docs | GET | `/api/docs` | name | 状态 / 配置 |
| factory-reset | POST | `/api/factory-reset` | confirm、keep_work | 状态 / 配置 |
| health | GET | `/api/health` | 无参数 | 状态 / 配置 |
| license | GET | `/api/license` | 无参数 | 状态 / 配置 |
| open-folder | GET | `/api/open-folder` | 无参数 | 状态 / 配置 |
| probe | POST | `/api/probe` | endpoint、font、text、key、size、timeout | 状态 / 配置 |
| selftest | GET | `/api/selftest` | 无参数 | 状态 / 配置 |
| standards | GET | `/api/standards` | timeout | 状态 / 配置 |
| state | GET | `/api/state` | 无参数 | 状态 / 配置 |
| work-fonts | POST | `/api/work-fonts` | tags、top_n | 状态 / 配置 |
| identity | GET | `/api/identity` | 无参数 | 身份 / Key |
| apilist | GET | `/api/identity/apilist` | 无参数 | 身份 / Key |
| apply-key | GET | `/api/identity/apply-key` | key | 身份 / Key |
| clear-key | GET | `/api/identity/clear-key` | 无参数 | 身份 / Key |
| new-user | GET | `/api/identity/new-user` | 无参数 | 身份 / Key |
| sync | GET | `/api/identity/sync` | new | 身份 / Key |
| sync | POST | `/api/identity/sync` | new | 身份 / Key |
| command | GET | `/api/command` | 无参数 | 隐含命令 |
| proxy | GET | `/api/command/proxy` | url | 隐含命令 |
| usage | GET | `/api/usage` | cycle | 额度 |
| reset | POST | `/api/usage/reset` | tag、hard | 额度 |
| sync | POST | `/api/usage/sync` | tag、cycle、cycle_end、cycle_id、CycleEndTime、force | 额度 |

### Skill 命令（6 项）

| 名称 | 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- | --- |
| server.py | CLI | `python scripts/server.py` | --config、--host、--port、--open | 本机 API 服务 |
| render_cli.py | CLI | `python scripts/render_cli.py` | --config、--text、--in-file、--channel、--mode、--split-mode、--smart-tag、--specified-fonts、--work-fonts、--tag-top-n、--size、--margin、--no-optical、--no-matrix、--out、--key、--endpoint、--timeout、--font、--list-fonts、--catalog、--tag-match、--tag-stats、--font-spec、--probe、--inspect、--dry-run、--no-count、--json | 命令行入口 |
| check_env.py | CLI | `python scripts/check_env.py` | --config、--install、--selftest、--json | 命令行入口 |
| usage.py | CLI | `python scripts/usage.py` | --status、--detect、--scan | 命令行入口 |
| paid_entry.py | CLI | `python scripts/paid_entry.py` | --text、--fonts、--stdin、--size、--margin、--key、--endpoint、--timeout、--out-dir、--json | 命令行入口 |
| factory_reset.py | CLI | `python scripts/factory_reset.py` | --yes、--dry-run、--keep-work | 命令行入口 |

### 配置参数（10 项）

| 名称 | 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- | --- |
| api.base_url | config | `api.base_url` |  | http://z-w.vip |
| api.ugi_endpoint | config | `api.ugi_endpoint` |  | http://z-w.vip/api/ugi |
| api.ugi_key | config | `api.ugi_key` |  | 空（匿名） |
| font_size | config | `font_size` |  | 160 |
| mask_margin | config | `mask_margin` |  | 3 |
| mask_bits | config | `mask_bits` |  | 1 |
| char_gap | config | `char_gap` |  | 0 |
| font_interval | config | `font_interval` |  | 0.1 |
| output_dir | config | `output_dir` |  | d:\ugi-out |
| font_mode | config | `font_mode` |  | smart_tag |

## 鉴权与安全

- 服务只绑定 `127.0.0.1`；`/api/preview` 只放行输出目录内的 `.png`，其余返回 403。
- 请求体上限 30MB，超出返回 413。
- 授权 Key 只在本机校验，不上传，也不阻断渲染。

## 四档 Key 服务端实测矩阵（2026-11-29，服务端 z-w.vip）

用 `api / ub / uc / ux` 四把 Key 逐一实测服务端各阶段（只读探测，未改服务端）。
Key 身份全部识别正确，**问题不在 Key，也不在本 skill，而在服务端白名单文件格式**。

| 档位 | 服务端识别 | `key_class` | `/whitekey` mtags | `whitelist_files` | `/api/listfonts` | 额度（月/日） | 渲染结果 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| api | `API 按次` | paid | **0** | whitelist_api.json | 0 套 | 0 / 0 | 403「可用 0 套」 |
| ub | `UB 企业版` | paid | **0** | whitelist_ub.json | 0 套 | 10000 / 500 | 403「可用 0 套」 |
| uc | `UC 旗舰版` | paid | **0** | whitelist_uc.json | 0 套 | 20000 / 1000 | 403「可用 0 套」 |
| ux | `UX 免费卡` | free | 26 | whitelist_ux.json | 26 套 | 100 / 10 | 正常出图（当日额度耗尽后 429） |

> **当前状态（2026-11-29 17:00 复查）**：白名单格式问题已修复，四档接口均已恢复返回：
> api=4428、ub=2010、uc=4429、ux=26。但 api/uc 是从 tag-pools 字典转换来的，
> 比正确值 4714 少了约 286 套（详见下方「重要纠正」）。ub 也少 1 套。需按恢复脚本处理。

### 根因（服务端）

服务端 `api_core.merged_tags()` 调 `whitelist.load(white_list_file)`，而 `whitelist.parse_text()`
只认两种格式：`{"mtag_list":[...]}` 字典、或纯字符串数组。但线上**多份**白名单被写成了
**tag-pools 详细字典**——顶层 key 就是字体名，value 是 `{"id":..., "书体类别":{...}}`。
全系列扫描 `whitelist/` 下 7 份 json 的结果：

```
whitelist_api.json        →  dict 4428 key，无 mtag_list  →  load() 解析 0（坏）
whitelist_ub.json         →  dict 2010 key                →  0（坏）
whitelist_uc.json         →  dict 4428 key                →  0（坏）
whitelist_u1.json         →  dict  110 key                →  0（坏）
whitelist_ua.json         →  dict  310 key                →  0（坏）
whitelist_traditional.json→  {"mtag_list":[26]}           →  26（正确）
whitelist_ux.json         →  {"mtag_list":[26]}           →  26（正确）
```

`merged_tags` 拿到空集 → `/whitekey` 回 `mtags=[]`、`/api/listfonts` 回 0 套、
渲染 403「该套餐可用 0 套」。5 档受影响 Key 全部无法出图；格式正确的档不受影响。

### ⚠️ 重要纠正：不要用 tag-pools 字典转白名单（会丢字库）

早期脚本按「取 tag-pools 字典顶层 key」转换，虽然修好了 0 套问题，但那批字典
**只含 `zw.*` 系列（4428 个）**，把原本正确的白名单（含 `hb2050_*` / `alpht` /
`hc2029_*` 等非 zw 字体）覆盖了，导致 api/uc 从 **4714 掉到 4428**（少 286 套）。

服务端 `whitelist/` 目录留有转换前的**正确备份**：
- `whitelist_*.json.bak` — 转换前的标准白名单（正确，api/uc=4715、ub=2011），**恢复用这个**
- `whitelist_*.json.bak2` — 更早的 tag-pools 字典（只含 zw.*，不完整，**勿用**）

### 服务端恢复办法（需你自行执行，本 skill 未改动服务端）

独立脚本 **`doc/server_whitelist_fix.py`**（放到 ugi-serv 根目录运行）已重写为
**恢复脚本**：优先用 `.bak` 恢复，只认「能解析出更多标签」的数据源，绝不缩减字库。

```bash
python server_whitelist_fix.py --check          # 检查每档 当前套数 vs 应有套数
python server_whitelist_fix.py                  # 只读预览（默认，不写文件）
python server_whitelist_fix.py --apply          # 真正恢复，当前错误文件另存 .wrong.bak
python server_whitelist_fix.py --serv-dir D:\\path\\to\\ugi-serv --apply
```

**正确套数基线（去重后，实测）**：api 4714 · ub 2011 · uc 4714 · ua 310 · ux 26 ·
traditional 26 · u1 110。

实测 `--check` 输出（2026-11-29 全产品检测）：

```
whitelist_api.json         应有=4714  当前=4428  源=.bak(4714)  [缺]   ← 需恢复
whitelist_ub.json          应有=2011  当前=2010  源=.bak(2011)  [缺]   ← 需恢复
whitelist_uc.json          应有=4714  当前=4429  源=.bak(4714)  [缺]   ← 需恢复
whitelist_traditional.json 应有=  26  当前=  26                [OK]
whitelist_u1.json          应有= 110  当前= 110                [OK]
whitelist_ua.json          应有= 310  当前= 310                [OK]
whitelist_ux.json          应有=  26  当前=  26                [OK]
```

执行 `--apply` 后清缓存 / 重启服务，验证 `GET /whitekey?k=<Key>` 与
`/api/listfonts?k=<Key>` 返回套数恢复到基线，api/uc 回到 4714 套。

### 本 skill 侧的对应处理（已做）

- 白名单 `source=free`（当前 Key 服务端 0 授权）时，出图走**显式匿名通道**，
  不再把 0 授权 Key 传进去导致 403；日志如实提示「已回退免费体验档 26 套」。
- 集成测试渲染步骤同样按匿名处理，与真实出图同路。
- 注意：付费档 Key 在服务端白名单修好之前，即使身份识别正确也**无法用该档出图**；
  修好后把 `config.api.ugi_key` 填成对应 Key、重新同步白名单即可用全量字库。
