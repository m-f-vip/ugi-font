# ugi font（v3.0.0）

把中文文本批量渲染成 **1bit 透明底 text-mask** 的技能。**只走云端字库**（UGI-API 清单只返回字体名，格式由服务端内部处理），产物统一为 1bit png。**只做一件事：出 mask。**

> **产物是 mask，不是成品图**：纯白文字 + 透明背景的字形蒙版（中间素材），需要在 PS / AE / 剪映 / 前端管线里叠加材质、光影、渐变、描边、动效，才能得到最终画面。

## v3 相对 v2 的改动

| 项 | v2 | v3（本版） |
| --- | --- | --- |
| 标准名称 | UGI-Font | **ugi font**（小写英文 + 空格），作者统一 `z-w.vip` |
| 默认出组 | 当前选择字体全集（可达 12 张） | **默认 5 组**，可指定 **3–5 组**，骨架差异拉开 |
| 默认字体 | 混合 | 默认 `zw.*` UGI 云字库；非 `zw.*` 仅小字说明或指定调用 |
| 入口 | 三个 base url 探活 | 旧版 `ugiapi.z-w.vip` / `/v1` 全删；清单缩水自动切新版备用入口，渲染跟随 |
| 搜索 | ugifont / UGI字体 | 统一 **`ugi font`**（带空格）才能集中搜到全系列 |
| 合规 | 绝对化版权表述 | 改为官方 API / 授权范围表述，免费版明确「仅限个人学习评估、不可商用」 |
| 平台 | WorkBuddy | 兼容 WorkBuddy / SkillHub 及支持 SKILL.md 的 Agent 平台（SkillHub 本期暂不上架） |

## 初始化（恢复免费版出厂状态）

双击 `初始化UGI-Font.bat`（或 `python scripts/factory_reset.py --yes`）：关闭服务 → 清除测试账号 / Key / 白名单 / 工作区 → 删除临时文件与废弃参数 → 自动备份到 `factory_backup/<时间戳>/`。下次启动自动领一张 UGI 免费卡。`--dry-run` 只看清单不改文件，`--keep-work` 保留文本与字体选择。

## 三步上手

1. `python scripts/server.py --port 8766 --open`——启动时自动：领身份 → 同步白名单 → 拉云端字体清单 → 建目录。界面 `http://127.0.0.1:8766/`。
2. 「工作台」勾字体 →「加入 →」；下方写文本、确认智能 tag；点「生成 text-mask」。
3. 到 `d:\ugi-out` 取图（平铺，不建子目录）。

## 身份与白名单

- 启动顺序：本地白名单先建目录（界面秒开）→ 后台线程领身份 / 同步白名单 → 重建目录。任一环节失败只记日志，不阻断启动。
- 优先级：`UGI_FONT_KEY` 环境变量 → `api.ugi_key` → `identity.key` → 空。空 Key 按匿名免费卡体验（每日 10 次、强制水印）；注册 `http://z-w.vip` 送免费卡，商用按字体数目 / 包月在网站开通。
- 换 Key：界面「API 设置 → 授权 Key」改完点「同步身份 / 白名单」，或 `POST /api/identity/sync`。
- 文件：`assets/whitelist_usr.json`（跟随 Key）；随包原件备份 `assets/whitelist_usr.bundled.json`。

## 服务端接口

`base url` 是**站点根**，默认 `http://z-w.vip`，界面可编辑下拉并在启动时并发探活；候选：

```
http://z-w.vip
http://133023ip678th.vicp.fun/
http://8iblxx.cyj.8okm.com:30202
```

旧版 `ugiapi.z-w.vip` / `/v1` 已全部下线。字体清单若只回缩水数量，自动切新版备用入口；渲染同步跟随。

统一返回 `{"code":0,"msg":"ok","data":...}`。新版路径分两层：渲染 / 清单 / 额度 / 健康在 `<base>/api/...`；隐含 API 挂在**域名根** `<base>/...`（只在超管后台出现）：

| 名称 | 路径 | 说明 |
| --- | --- | --- |
| api-url-new | `<base>/newid` | 领新人套装：账号 + 密码 + Key |
| api-list | `<base>/apilist` | API 清单（兼容 `<base>/newid?list=1`） |
| api-info | `<base>/newid/info` | 轻量探测 |
| api-whitekey | `<base>/whitekey?key=` | 按 Key 取 mtag 白名单 |

> 白名单走 `/whitekey`，返回体 payload 内即 mtag 列表；服务端**没有独立的 `/mtags`** 公开路由，也不再降级。

```bash
curl "http://z-w.vip/newid" | python -m json.tool
curl "http://z-w.vip/apilist"
curl "http://z-w.vip/whitekey?key=ufree-xxx"
curl "http://z-w.vip/api/ugi?f=zw.CLAY3_002F&t=%E4%B8%89%E7%BE%8A%E5%BC%80%E6%B3%B0&o=file&key=ufree-xxx"
```

## 出图规则

- **矩阵渲染**：只出「当前文本行」× 字体策略给出的字体序列，每个字体各 1 张，不做行内混搭；**默认出 5 组**，可指定 3–5 组，手动加入的字体必出。
- **默认字体**：优先 `zw.*` UGI 云字库；非 `zw.*` 字体仅作小字说明或显式指定时调用。
- **统一自动裁边**：按 alpha 求墨迹边界裁到最紧，再新建画布四周精确补 `mask_margin`（默认 3px，0–16）。补边是外扩而非内缩，四边永远相等。
- **「一」不变形**：只求边界、不缩放笔画。
- **光学校正**：按该字体「国」字字面率放大到统一视觉大小（≤1.20 倍，只放大不缩小）。
- **字距**：`char_gap` 默认 0，本机切列插入，不增加请求；汉字与英文标点混用有切分误差，建议保持 0。
- **单张间隔**：相邻两张固定 0.1s。

额度口径（服务端）：扣减顺序 免费卡次数 → 包月次数 → 按次 API 次数，按行计 1 次；月上限按北京时间每月 1 日重置，包月档另有日上限。字体数目档位与价格以 `http://z-w.vip` 为准，skill 不展示价格。

## 字体基准

`assets/zwfnt26xsp.json` 记录每个字体渲「国」字量出的 `face` / `side{l,t,r,b}` / `optical` / `bytes+mtime`。键为字体 id 小写，换版自动重测。

## 字体策略

| 模式 | 行为 |
| --- | --- |
| 智能tag（默认） | jieba 分词 + 关键词提取 → tag-pools 匹配 → 按相关度排列 |
| 随机 | 打乱顺序 |
| 指定 | 顺序不变，每字各 1 张 |

tag-pools 来自 `assets/zw35mtag*.zip`：约 4700 个字体、7 个维度、15040 个中英标签、86 组场景同义桥接。

## 命令行

```bash
python scripts/render_cli.py --list-fonts
python scripts/render_cli.py --text "会挣钱的智能体" --json
python scripts/check_env.py --selftest --json
python scripts/usage.py --status
```

## 目录

```
ugi-font/
  SKILL.md / README.md / LICENSE.txt / config.json
  assets/    whitelist_usr.json · whitelist_usr.bundled.json · zw35mtag5k.zip
             scfg.json · zwfnt26xsp.json · hot_lines.json · stopwords.txt · 证书 · logo
  scripts/   ugi_api · identity · usage · ugi_core · catalog · font_spec · tag_pools
             smart_tag · quick_cut · font_selector · truetype_api · render_engine
             server · render_cli · check_env · paid_entry
  ui/ · doc/ · templates/
```

## 版权

UGI 系列由 z-w.vip 提供官方 API 与授权服务，字形著作权归《中华大字库》权利人所有；未经权利人许可的第三方渠道不构成合法授权。官方站 `http://z-w.vip`。所有 skill 免费；注册送 UGI 免费卡，商用按字体数目 / 包月在网站开通，鉴权、计费与结算均由服务端完成。免费卡仅限个人学习评估、不可商用；开通后按授权范围用于自身作品，禁止转售、分发、嵌入、训练与再授权。
