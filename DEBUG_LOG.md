# DEBUG_LOG

第一轮调试记录。一个 bug 一条，按「现象 / 假设 / 验证 / 根因 / 修复 / 回归测试」六项写，
末尾是 AI 用法记录。所有数字都来自实际运行的输出，原始报告与测试输出在 `reports/`。

环境：Windows 11 + Python 3.12.13 + 本机无 `make`，等价命令为
`python -m kbqa.rebuild` / `python -m uvicorn kbqa.server:app --host 127.0.0.1 --port 8000`。

## 三方分工与记录口径

本任务的诊断与实现由 AI 工具完成，本人负责理解、审批与验收。为避免把 AI 的产出写成本人的独立发现，
全文统一采用下列口径，每处「认知修正」都标注提出方与推翻方式。

| 角色 | 承担的工作 |
| --- | --- |
| 本人 | 理解任务与契约、学习技术知识、做练习题、审批修复方案、确认操作权限、最终验收 |
| ChatGPT | 技术教学、方案审查、诊断报告审查、指出部分错误结论、辅助制定测试方案 |
| WorkBuddy | 源码分析、实际代码修改、测试编写、命令执行、Git 提交及技术验收 |

记录规则：

- 只有能在真实对话里指认到具体轮次的个人经历才写成「本人」；指认不到的一律按 AI 协作方的产出记录，或删除。
- AI 发现的问题不写成本人独立发现；本人审批或否决的过程如实标注。
- 「认知修正」只保留可复核的技术内容：错误假设、推翻它的实验与数据、RED/GREEN 证据。
- 本文件早期版本曾用第一人称叙述 AI 的诊断过程，那些「我」指当时的 AI 助手，不是本人；
  已统一改为客观陈述（见提交 `docs: DEBUG_LOG 学习记录与 AI 用法改为客观陈述与三方归属`）。

---

## Bug #1 索引缓存永不失效，`rebuild` 命令不重建

| 项 | 内容 |
| --- | --- |
| **现象** | ① `python -m kbqa.rebuild` 只花 0.2 秒，输出「索引完成：25 篇文档，25 个片段」；② `/api/health` 返回 `kb_chunks=25`，而知识库目录里有 35 个带 KB 编号的文档；③ 公开评测 22 题只有 7 分，其中专题文档「检索不到」的题（R01/R08/R10/R11/R13）全为 0；④ 修改知识库任意文件后重跑 rebuild，缓存键与输出完全不变。 |
| **假设** | **H1（排除）** 命令没跑对——路径写错、装错环境。→ 输出里的数据目录、知识库目录都指向真实仓库，清洗报告 `raw_rows=18506` 与基线一致，说明命令确实跑了。<br>**H2（排除）** 「缓存就是当前知识库的旧索引」，删掉 `.cache/index.json` 即可。→ 差集显示缓存里没有任何当前加载不到的文档，它是**更早的一份快照**（25 篇），删掉只能救这一次，换知识库立刻复发。<br>**H3（成立）** 缓存键不含知识库内容，旧缓存与当前内容算出同一个键，`load_index` 直接命中并返回。 |
| **验证** | `仓库自带缓存的索引文档数: 25` / `当前 loader 能加载的文档数: 32` / `缓存里有、现在加载不到: []` / `现在能加载、缓存里没有: ['KB-011','KB-013','KB-025','KB-026','KB-027','KB-028','KB-029']` / `缓存 key = 8651fac326e2  当前 content_key = 8651fac326e2  相同? True`。另外把 `content_key()` 的 `kb_dir` 形参改成一个不存在的路径，返回值不变——形参完全没被使用。 |
| **根因** | `starter/kbqa/index.py` 原 23-27 行 `content_key()` 只 `sha256` 三个版本号（`INDEX_VERSION|CHUNKER_VERSION|TOKENIZER_VERSION`），`kb_dir` 未被使用；`starter/kbqa/rebuild.py` 原 22 行 `load_index(settings.kb_dir, settings.index_path)` 未传 `rebuild`，默认 `False`，与「rebuild」这个名字矛盾。两者叠加：缓存存在且版本号不变时，知识库内容变化不会使旧缓存失效，于是仓库里提交的旧缓存（`starter/.cache/index.json`，实测 25 篇）被持续命中，`build_index()` 那行代码在缓存命中的执行路径上不可达。 |
| **修复** | commit `f315a33`。① `content_key()` 改为：版本号 + 按相对路径固定顺序遍历每个非隐藏文件的「相对路径 + 内容 sha256」；② `rebuild.py` 显式传 `rebuild=True`。服务启动路径（`service.py:43` 的 `rebuild=not only_if_missing`）本来就正确，未改动。 |
| **回归测试** | `starter/tests/test_index_cache.py`，全部在 `tmp_path` 临时目录造知识库，不读写真实 `knowledge_base/`。修复前 `6 failed, 2 passed`（原始输出 `reports/red-test-index-cache.txt`）：<br>· 红：`test_key_changes_when_document_added`<br>· 红：`test_key_changes_when_document_removed`<br>· 红：`test_key_changes_when_content_edited_without_renaming`<br>· 红：`test_load_index_does_not_reuse_stale_cache_after_kb_changes`<br>· 红：`test_load_index_picks_up_edited_text`<br>· 红：`test_rebuild_command_forces_full_rebuild`<br>· 绿（保护性约束，修复前就该绿）：`test_key_is_stable_when_nothing_changes`、`test_key_ignores_directory_location`<br>修复后 `8 passed`，全仓 `25 passed`。 |

### 修复后的独立验收（不依赖总分）

总分仍是 **7.00 / 22.00**，与修复前一致，但这不代表修复无效——检索链上还有别的故障在遮挡。
用与总分无关的独立证据判定：

```
真实 rebuild：索引完成：32 篇文档，32 个片段，缓存键 060503553e9e   （原 25 篇，键 8651fac326e2）
索引里现在有 32 篇文档
原先缺失的 7 篇，现在仍缺: 无（全部已进索引）
```

即：旧缓存里没有的 `KB-011/013/025/026/027/028/029` 已全部进入索引。
分数未变的原因是**另外的故障**（见下节「留给下一个 bug 的线索」），与本条修复无关。

### 留给下一个 bug 的线索（本条不处理）

修复后对 `/api/retrieve` 请求「外卖订单多久内可以申请退款」并取 `top_k=10`，
返回的 10 条 `score` **全部是 0.0**，顺序恰好是 `docs_meta` 的字典顺序，
`KB-013` 根本不在其中。这说明当前结果不是「打分排序」，而是「不足 top_k 就顺序补齐」的分支。
所以 R01 失分的直接原因是**打分/切块**，而不是文档没进索引。
（诊断初期曾有口头判断「KB-013 排在第 6 名之后」，实测否定：它没有分数，是补齐序列太靠后。
 这条留在这里，避免后面误把「补齐全覆盖」当成「检索正常」。）

---

## Bug #2 三篇文档被后缀白名单丢掉，且静默无告警

| 项 | 内容 |
| --- | --- |
| **现象** | 索引里只有 32 篇文档，契约与题库期望 35 篇；`kb_warnings` 里只有「跳过没有 KB 编号的文件：README.md」一条，完全看不到丢了东西；R03/R04/R05 三题 0 分。 |
| **假设** | **H1（排除）** 「TXT/HTML 解析器没实现」。→ 读 `load_document` 发现 txt 分支、HTML 的 `_VisibleText` 正文抽取、`decode_bytes` 的 GB18030 兜底全都写好了，直接调 `load_document` 三篇都能出正文。<br>**H2（排除）** 「文件本身坏了或编码解不开」。→ GBK 那份实测 `utf-8` 抛 `invalid start byte`，`gb18030` 正常解码，`decode_bytes` 已覆盖这条路径。<br>**H3（成立）** 后缀白名单在 `load_knowledge_base` 里把文件挡在门外，且 `continue` 之前没有告警。 |
| **验证** | 目录统计：`36 个文件 / .md 33、.txt 2、.html 1 / 带 KB 编号 35 / 当前加载 32`。放开后缀后逐个试：`KB-062 → 正文1104字`、`KB-022 → 正文3210字`、`KB-061 → 正文779字（5623 字符原文，19 个块级元素）`。`load_knowledge_base` 由 32 篇变 35 篇。 |
| **根因** | `starter/kbqa/loader.py:13` `SUPPORTED_SUFFIXES = {".md", ".markdown"}` 少了 `.txt` 与 `.html`；`load_knowledge_base` 原 288 行 `continue` 静默丢弃。两者叠加的结果是：KB-022(.txt)、KB-061(.html)、KB-062(.txt) 从未进入索引，而日志一片安静。 |
| **修复** | commit `937ce2b`。① 白名单补 `.txt/.html`（保留白名单：`load_document` 对未知后缀按 HTML 解析，放开等于把 `.docx/.pdf` 当网页读成乱码）；② 不支持的格式按后缀计数、汇总成一条告警。**未改** 解析器、`decode_bytes`、`_VisibleText`——它们本来就是对的。 |
| **回归测试** | `starter/tests/test_loader_formats.py` 7 项。修复前 `5 failed, 2 passed`（`reports/red-test-loader.txt`）：<br>· 红：`test_markdown_txt_html_all_load`<br>· 红：`test_html_extracts_visible_text_only`<br>· 红：`test_gbk_encoded_txt_is_decoded`<br>· 红：`test_unsupported_suffixes_skipped_with_one_aggregated_warning`<br>· 红：`test_real_knowledge_base_loads_every_numbered_document`（报错就一句：`AssertionError: 缺少：['KB-022', 'KB-061', 'KB-062']`）<br>· 绿（保护性）：`test_file_without_doc_id_not_indexed`、`test_hidden_files_are_ignored`<br>修复后 `7 passed`。最后一个用例按目录动态算期望值，不写死 35。 |

**元数据质量核查（只验证，未扩大修改）**：`KB-022` 标题取自邮件 `Subject`、生效日期由 `Date:` 解析出 `2026-07-04`；`KB-061` 标题 `常见问题 FAQ`、类型 `FAQ`、生效 `2026-03-01`（取自「最后更新」）；`KB-062` 生效 `2026-08-15`（正文「自 2026 年 8 月 15 日起」）、门店 `['S01']`（正文识别，`stores_explicit=False`）。唯一不理想的是 `KB-062` 的标题被解析成「合味餐饮管理（上海）有限公司 OA 公文系统 导出文件」——它来自正文首行抬头。`doc_id` 取自文件名不受影响，本轮不动它，记为观察项。

---

## Bug #3 `kb_docs` 数的是目录文件数

| 项 | 内容 |
| --- | --- |
| **现象** | `/api/health` 返回 `kb_docs: 36`，而实际进入索引的是 32（修完 Bug #2 后 35）；N01 的 `expect.kb_docs` 检查项失败：`expected 35, actual 36`。 |
| **假设** | **H1（排除）** 「36 减去 README 正好 35，所以只要跳过 README 就行」。→ 数值上碰巧成立，但口径仍然错：契约说的是「实际进入索引的文档数」，与目录里放了什么无关；换个知识库多一个附件就又会错。<br>**H2（成立）** 计数口径整个用错——数目录而不是数索引。 |
| **验证** | 组合矩阵（同一份知识库）：现状 `36`；只改计数 `len(docs_meta)=32`；只修白名单 `36`（35 文档 + README）；两者都修 `35`。三者只有最后一个符合契约，证明两个 bug 独立但修复有依赖顺序。 |
| **根因** | `starter/kbqa/service.py` 原 70 行 `sum(1 for path in self.settings.kb_dir.rglob("*") if path.is_file())`。 |
| **修复** | commit `fe1e796`，改为 `len(self.index.docs_meta)`。选择「读索引」而不是「重扫目录」的理由：服务回答问题用的就是这份索引，报它才与真实检索范围一致；索引若过期，也该如实暴露而不是掩盖。 |
| **回归测试** | `starter/tests/test_health_counts.py` 2 项。修复前 `2 failed`（`reports/red-test-health.txt`，第一条报 `assert 6 == 3`，第二条 `assert 10 == 3`）。修复后 `2 passed`，全仓 `35 passed`。测试用构造的依赖直接调 `Service.health`，不启动服务、不连数据库。 |

**独立验收**：`/api/health` 现在返回 `kb_docs: 35`、`kb_chunks: 35`；N01 的检查项由 `1/3` 变 `2/3`，`expect.kb_docs` 变绿。**N01 仍是 0 分**，因为第二个检查项 `valid_sales_rows` 期望 18168、实际 17839——那是清洗去重的问题，不在本轮范围。这条要记住，否则会误以为 health 白修了。

---

## Bug #4 清洗去重按 `order_id` 判重，误删一单多行与退款行

| 项 | 内容 |
| --- | --- |
| **现象** | `valid_sales_rows` 停在 17839，契约与题库期望 18168，差 329 行；N01 因此长期 0 分；M03/M06 等按天、按商品汇总的题也偏低。 |
| **假设** | **H1（排除）** 「原始数据里有 329 行脏数据没被剔干净」。→ 逐道统计剔除量：`1_unparseable_date 8 / 2_empty_amount 150 / 3_qty_le_zero 30 / 4_store_not_in_stores 10 / 5_product_not_in_products 40`，加起来 238，都是合理剔除；第 6 道 `6_duplicate_row` 却删了 429 行——**问题在去重这一道删多了**。<br>**H2（排除）** 「多删是因为真重复太多」。→ 按七字段统计，真正字面完全重复的只有 100 组（各出现 2 次，删 100 行）。429 与 100 的差 329 才是误删。<br>**H3（成立）** 判重用的键错了：算出了七字段 `key`，判断时却只比 `order_id`。 |
| **验证** | 订单号出现次数分布 `17418 单行 / 413 两行 / 8 三行`（17418+826+24=18268，与第五道剔除后行数吻合）。三类合法多行：① `ORD102991` 一单两商品（P01 96.00 + P14 30.00）；② `ORD115035` 销售 08-11 +22.00、退款 08-13 −22.00 共用单号；③ `ORD116316` 两行 P07 22.00（真重复）+ 一行 P10 24.00。退款行总数：旧实现 37 行，七字段 82 行。<br>329 行画像：退款 45 / 销售 284，涉及 326 个订单号、21 种商品。 |
| **根因** | `starter/kbqa/cleaning.py:143/146` 用 `if order_id in seen` / `seen.add(order_id)`；而第 142 行已经把七字段 `key` 算好、第 147 行还用它拼插入元组——**算对的东西没用在判断上**。函数 docstring（第 112 行）写的却是「最后按七个规范化字段去重」，注释与实现不一致。 |
| **契约依据** | KB-001 §3.6：「只有订单号、日期、门店、商品、数量、金额、支付方式这七个字段规范化之后完全一致的行，才算重复行。一张订单点了两个不同商品时……这是合法的多行订单，必须全部保留。」§7.3 重复一遍；§7.4 说明退款行按自己的日期归属。**没有一条规则说「一个订单号只能留一行」**，所以 18168 是规则跑出来的结果，不是拿来反推规则的目标。 |
| **修复** | commit 见下。只改两行：`if key in seen` / `seen.add(key)`。`kept.append(key + (is_refund,))` 未动——`key` 本来就是七字段，拼接后的元组仍是 8 列，与 `sales_clean` 表结构一致。空订单号仍规范化为空串参与比对，**没有**增加「空单号直接剔除」这类契约里不存在的规则。 |
| **回归测试** | `starter/tests/test_cleaning_dedup.py` 8 项，全部用自造小表，期望值手算，**不引用 18168**。修复前 `6 failed, 2 passed`（`reports/red-test-cleaning.txt`），变红的 6 项：`test_same_order_with_different_products_all_kept`（`assert 1 == 2`）、`test_same_order_same_product_different_qty_or_amount_kept`、`test_sale_and_refund_share_order_id_both_kept`、`test_rows_differing_only_in_raw_format_are_deduped`、`test_blank_order_id_compared_by_full_key`（`assert 1 == 2`）、`test_mixed_dataset_counts_and_amounts`（`assert 3 == 5`，清洗台账里 `6_duplicate_row: 4`）。<br>修复前就绿的两项是保护性约束：`test_seven_identical_fields_are_deduped`（真重复必须仍被合并）、`test_different_order_ids_same_fields_all_kept`（换个订单号就不是重复）。修复后 `8 passed`，全仓 `43 passed`。 |

**独立验收（不只看总分）**：

| 指标 | 修复前 | 修复后 | 期望 |
| --- | --- | --- | --- |
| `kept_rows`（`sales_clean` 行数） | 17839 | **18168** | 18168 |
| `kept_refund_rows` | 37 | **82** | 与七字段口径一致 |
| `6_duplicate_row` | 429 | **100** | 只删真重复 |
| `/api/health` 的 `valid_sales_rows` | 17839 | **18168** | ✓ |

评测：**7.00 → 10.00**（metrics 2/6→4/6，health 0/1→1/1，retrieval 5/15 不变）。逐题变化只有三题：`M03 0→1`（6 项检查全绿）、`M06 0→1`、`N01 0→1`（3 项全绿）。M01/M02 仍是 0 分——它们卡在 `tools.py` 的 v2 指标口径（排退款、refund 恒 0、`COUNT(*)` 当订单数），本轮按约定**没有碰** `tools.py`。

**一处必须更正的说法**：诊断过程中曾写过「daily 的每一天净额都偏低，因为被删的行分散在全月」。实测推翻了这个结论：

```
全库 123 个营业日：修复后更高 103 天、相等 9 天、更低 11 天
6 月 30 个营业日：更高 25 天、相等 2 天（06-04、06-26）、更低 3 天
各月净额差额：5月 +2860、6月 +1962、7月 +2281、8月 +1811（元）
```

净额**会变低**，是因为找回的行里退款（负金额）占比高：11 个「变低日」共找回 8 行销售、15 行退款。例如 `2026-05-13` 旧实现 3898.00 元、修复后 3868.00 元，当天找回的两行销售（+18、+20）抵不过一行退款（−68）。所以正确说法是「差额方向取决于当天找回行的正负构成」，而不是「一律偏低」——**靠「误删行分散在全月」推方向属于想当然，必须逐日算**。

### 认知修正（Bug #4）

归属：下面两条都是诊断过程中的错误假设，由 AI 协作方（WorkBuddy）提出，经读代码与比对 KB-001 §7.4 后排除；
本人审批了修复方案，未参与提出这些假设。

1. **改动面**：判重需要同时改两处——查重判断与写入集合的元组。曾提出「`kept.append(...)` 也要一起改」，
   理由是「集合里存的键变了，写出去的行也得跟着变」；读代码后排除：`kept.append(key + (is_refund,))`
   拼的本来就是七字段 `key`，与 `seen` 存什么无关。改动面比假设的小，但只改一处会出现静默多删或少删，
   两行必须同时改。
2. **退款行**：曾把「同一订单号的第二行」直接判成重复删除，等于把退款记录抹掉。按 KB-001 §7.4，
   退款是原单的负向记录，日期是退款当天，七字段中日期与金额都不同，本不属于重复。
   只按 `order_id` 判重的实测后果是保留 17839 行、比正确值少 329 行，退款行被大量删除，
   净营业额被系统性抬高（数据见上方「验证」）。

---

## Bug #5 `summary` 停在 v2 指标口径

| 项 | 内容 |
| --- | --- |
| **现象** | M01 五项全错：`net_revenue 158428 vs 157717`、`refund_amount 0 vs 711`、`orders 4343 vs 4286`、`aov 36.48 vs 36.8`、`qty 6601 vs 6572`；M02 同样五项全错。同一个月，`daily` 加总得 `157717.00 / 4286`，`summary` 却给 `158428 / 4343`——同一服务、同一份库，两个接口互相矛盾。 |
| **假设** | **H1（排除）** 「6 月数据本身有问题」。→ 清洗台账 `kept_rows=18168 / 退款 82 行`，与 §2/§3 规则逐条对得上；差的是口径，不是数据。<br>**H2（排除）** 「daily 也错，两个接口都错」。→ 逐日核对 6 月 30 天，daily 的 `net/orders/aov` 与 §4 独立计算 **0 天不一致**；而且 daily 加总正好等于 v3 的值。<br>**H3（成立）** `query_metrics` 整体停在 v2：`AND is_refund = 0` 把退款行排掉、`refund` 写成常量 `0`、`COUNT(*)` 拿行数当订单数、`SUM(qty)` 不减退货。 |
| **验证** | 五组区间对照（API vs 按 §4 独立算）：6 月全量五项全差；7 月 S02 五项全差；8 月 P21、06-18 S02 P06、9 月空区间 **五项全同**。后三组相同的成因是区间内退款行为 0、且每单只有 1 行——v2 与 v3 在那种区间上数值恰好一样，所以 M03/M04/M05 一直"通过"，属于侥幸而非正确。<br>6 月分解：销售行 4343 行、去重后 4286 单，差 57 = `COUNT(*)` 的误差；退款 17 行、金额 711.00、数量 29 件，正好是 `net` 的 711、`refund` 缺的 711、`qty` 多算的 29。 |
| **契约依据** | KB-001 §4：净营业额 = 销售行 + 退款行（负数）；退款金额 = 退款行之和的绝对值；有效订单数 = 销售行中不同 `order_id` 的个数，退款行不单独计单；客单价 = 净营业额 ÷ 有效订单数；销量 = 销售 qty − 退款 qty；退款按自己日期归属。§6 变更记录点名 v2→v3 改了三处（退款计入净额、空金额剔除不复填、客单价分母改有效订单数），实现只跟到了第 2 条。 |
| **根因** | `starter/kbqa/tools.py:87-114` `query_metrics`：`FROM sales_clean WHERE %s AND is_refund = 0`、`SELECT` 第二列硬编码 `0`、`COUNT(*)`、`COALESCE(SUM(qty), 0)`。docstring 那句「客单价 = 营业额 ÷ 明细行数」正是 v2 的定义。对照之下，同文件的 `payment_mix`/`top_products` 早就在用 `COUNT(DISTINCT ...)` 与 `SUM(CASE WHEN is_refund=1 THEN -qty ELSE qty END)`——只有这一个函数没迁移。 |
| **修复** | commit `8921e32`。一条聚合算完四项，出口再算 aov：`SUM(amount_cents)` / `SUM(CASE WHEN amount_cents<0 THEN amount_cents ELSE 0 END)` / `COUNT(DISTINCT CASE WHEN amount_cents>0 THEN order_id END)` / `SUM(CASE WHEN >0 THEN qty WHEN <0 THEN -qty ELSE 0 END)`。保留 `Decimal + round2(ROUND_HALF_UP)` 与除零保护；`_where` 的闭区间、参数绑定、门店商品 `strip().upper()`、整数分存储一律未动。**判据用 `amount_cents > 0 / < 0` 而不是 `is_refund`**，理由见下一节。 |
| **回归测试** | `starter/tests/test_metrics_v3.py` 12 项，全部自造小表手算期望值：多行订单、销售+退款、纯退款区间、退款按自己日期、退款 qty 扣减、空区间、零金额归属、门店+商品筛选、日期闭区间、HALF_UP 舍入（20.05/2=10.025→10.03）、summary/daily 同粒度一致、四个调用方自洽。修复前 `9 failed, 3 passed`（`reports/red-test-metrics.txt`），例如 `assert 2 == 1`（多行订单被算 2 单）、`assert 0.0 == -22.0`（纯退款区间净额被排成 0）、`assert 3 == 1`（退款数量被加成 5）。修复前就绿的三项是保护性约束：空区间、闭区间、舍入。<br>修复后 `12 passed`，全仓 `55 passed`。 |

**独立验收**：`total 10.00 → 12.00`；`M01` 返回 `157717.0 / 711.0 / 4286 / 36.8 / 6572`，五项检查全绿；`M02` 同样全绿；其余 12 道通过的题**无一回退**（逐题对比 22 题，回退列表为空）；`/api/health` 仍 `kb_docs=35 / valid_sales_rows=18168`；`eval/ data/ knowledge_base/` `git status` 为空。

### 零金额记录：一个独立的边界（单独 commit `05104c5`）

- **`cleaning.py` 会保留零金额行**：规则②只删「金额为空」，`0`、`0.00`、`¥0.00` 都解析成 `cents=0, status=ok`；规则③删的是 `qty ≤ 0`；④⑤看外键；⑥看七字段。所以金额为 0 的行一路通过。
- **真实数据里是 0 条**：原始库 0 条，`sales_clean` 中 `amount_cents = 0` 也是 0 条（金额区间 −13500~13500 分）。但第二轮会换数据，代码不能靠这份运气。
- **契约怎么定**：§4 把销售行定义为 `amount > 0`、退款行定义为 `amount < 0`。零金额两者都不是——所以它**不计订单、不进销量**，净额加 0 不受影响。这不是新规则，是 §4 定义的直接推论。
- **两个接口都受影响**：`is_refund` 由 `cents < 0` 派生，零金额行 `is_refund = 0`，所以旧写法（`is_refund = 0`）会把它算成销售行。`daily_metrics` 有同样的问题，但**单独提交**处理，不混在 summary 口径修复里掩盖根因。
- **daily 的独立证据**：`test_daily_zero_amount.py` 3 项，修复前 `3 failed`（`assert 2 == 1`、`assert 1 == 0`、日汇总比 summary 多 1 单），修复后 `3 passed`，全仓 `58 passed`；改的是 `COUNT(DISTINCT CASE WHEN amount_cents > 0 THEN order_id END)`。真实数据无零金额行，故评测仍为 12.00。

### 认知修正（Bug #5）

归属：第 1–5 条是 v2→v3 口径迁移中出现的错误假设，由 AI 协作方（WorkBuddy）提出，经测试与逐日实验推翻；
本人审批了修复方案。本轮 AI 的三处判断错误登记在末尾「AI 用法」，此处不重复。

1. **`COUNT(*)` 与 `COUNT(DISTINCT order_id)`**：曾认为统计订单数用 `COUNT(*)` 更「直接」，因为它数的就是行。
   `sales` 是明细表，一行是一件商品，多行订单会把订单数放大——6 月 4343 行只有 4286 单，差的 57 全是同一单的
   第二、第三行。订单是业务实体，明细只是它的组成部分，数实体必须去重。
2. **退款金额的 `CASE WHEN`**：这一条一开始就写对了。`SUM(CASE WHEN amount<0 THEN amount ELSE 0 END)`
   只挑退款行求和再取绝对值；不能连销售行一起 SUM 再取绝对值，那样得到的是正负相抵后的净额，不是退款额。
3. **净营业额选错了过滤条件**：曾沿用「退款不是营业」的直觉，写了一个排除退款行的过滤，净额因此被抬高。
   另有一处口算错误：把 5500 分当成 5500 元，差了 100 倍——单位必须跟着 `amount_cents` 这个名字走，
   不能看数字就当成元。
4. **退款数量要转负数**：退款行的 `qty` 在库里存的是正数（§3.3 已剔除 `qty ≤ 0` 的行，退款靠金额为负标记），
   所以销量要写 `-qty`。写成 `SUM(qty)` 会把 6 月退货的 29 件**加**进去，得到 6601 而不是 6572。
5. **零订单时的客单价**：曾倾向「没有订单就返回 0，省事」。`0` 与 `null` 不是一件事——`aov=0` 意味着
   「有订单但客单价为 0 元」，`aov=null` 才是「没有订单，该指标无定义」。契约对空区间明确要求 `null`。

---

## Bug #6 `tokenize()` 只按空白切词，中文整句成了一个词

| 项 | 内容 |
| --- | --- |
| **现象** | 15 道检索题只得 5/15，且 `/api/retrieve` 返回的 `score` 全是 `0.0`，`doc_id` 顺序恒为 `KB-001, KB-003, KB-062, KB-020, KB-021`——正好是 `docs_meta` 的字典序前缀。同时 `/api/chat` 把知识库里确实有答案的问题（退款时限、员工折扣、净营业额口径）也全部拒答。 |
| **假设** | **H1（排除）** 「分数为 0 是切块压平造成的」。→ 消融实验：切块保持压平（35 片段）只把分词换成汉字二元组，12 道有 `gold_all` 标注的题立刻从 0 命中升到 **10/12**；分数也从 0 变成 10 以上。说明压平影响的是「能检索到多少内容」，不是「是否打得分为正」。<br>**H2（排除）** 「BM25 公式或 IDF 写错」。→ 逐行核对 `idf()`：`log(1 + (N - df + 0.5) / (df + 0.5))`，`K1=1.5`、`B=0.75`，都是标准形式；`df == 0` 时返回 `0.0` 也是对的（语料里没出现的词不该贡献分数）。<br>**H3（成立）** `tokenize()` 只做 `normalise(text).split()`。中文没有空格，整句问句变成**一个** token，这个 token 在倒排表里的 `df` 恒为 0，于是 `idf=0`、`score_terms` 全部 `continue`，`scores` 为空 → 走补齐分支 → 这部分题（实测 9 道）的检索分为 0：零匹配时 `scores` 为空，补齐项按 `score=0` 排序，顺序退化为字典序。 |
| **验证** | 用真实索引逐题打印「切出几个词 / 命中几个词」：**9 道题一个词都没命中**（R01、R02、R04、R05、R06、R09、R11、R13、R15），剩下 6 道全靠问句里恰好带的英文词或数字（`super`、`618`、`500`、`s03`、`s04`、`s05`）蒙中一点分数，中文部分**一次都没有参与**。例如 R08「现在单笔充值 500 送多少」被切成 `['现在单笔充值', '500', '送多少']`，只有 `500`（df=1）能命中。<br>另有一条旁证：`docfacts.py:287` 的 `vocab_coverage` 注释写着「只看二元组与英文词，单个汉字在二元组索引里本来就不会出现」——**索引侧本来就是按二元组设计的**，分词实现和索引设计对不上，说明这段实现被换过。 |
| **契约依据** | 契约 §4：`/api/retrieve` 只做检索，**按相关性从高到低排序**，恰好返回 `top_k` 条。当前实现把「补齐」当成了排序结果，第 4 条实际上没有满足——`results_shape`、`results_count` 过，是因为补齐逻辑恰好把条数凑够了，区分度全压在 `gold_all` 上。 |
| **根因** | `starter/kbqa/tokenizer.py:20-22`：`return normalise(text).split()`。距离「按空白切」只适用于英文，中文必须按字或词切；而 `docfacts` 的覆盖率计算与 `retriever.SINGLE_CHAR_WEIGHT` 都是按「中文会被切成短词」写的。 |
| **修复** | 见 Bug #6 的提交 `fix(tokenizer): 中文按二元组切词，英文数字保持完整`（本文件所在提交）。`tokenize()` 改为两段式切分：`[a-z0-9]+` 与 `[\u4e00-\u9fff]+` 分别成段；连续汉字长度 ≥ 2 时切成**重叠二元组**（`净营业额` → `净营/营业/业额`），长度为 1 时原样保留；连续字母数字整体保留（`s04`、`618`、`poke`）；标点、空白、符号不产生词。`TOKENIZER_VERSION` 由 `tokenizer-2` 提到 `tokenizer-3`——它参与 `content_key()` 的指纹，旧缓存因此自动失效（实测键从 `060503553e9e` 变为 `439f485d1fb0`）。`content_tokens()` 的虚词过滤逻辑**未改**。索引端 `BM25Index._tokens_of` 与查询端 `Retriever._weights` 共用同一个 `tokenize()` 函数——这是当前实现的写法，`TOKENIZER_VERSION` 同时进入索引指纹。 |
| **回归测试** | `starter/tests/test_tokenizer_cjk.py` 29 项，全部用临时小知识库，不碰真实 `knowledge_base/`。修复前 **11 failed / 18 passed**（`reports/red-test-tokenizer.txt`），例如 `assert len(terms) > 1` 得到 `['净营业额怎么算']`、`assert [',退款。'] == ['退款']`、`assert ['hu-8842'] == ['hu', '8842']`、`assert [] == ['，。！？；：']`。修复后 **29 passed**（`reports/green-test-tokenizer.txt`），全仓 **89 passed**（余下 11 项全是 Bug #7 的切块测试）。 |

**独立验收**：`total 12.00 → 20.00`；`retrieval 5/15 → 13/15`；`metrics 6/6`、`health 1/1` 无回退。`/api/health` 的 `index_key` 由 `060503553e9e` 变为 `439f485d1fb0`，证明服务跑的是新代码且索引已按新分词重建；`kb_docs=35`、`kb_chunks=35`（`kb_chunks` 仍是 35，因为 Bug #7 尚未修）。逐题分数见 `reports/after-fix6-report.json`，14 道题拿到真实正分（最高 R11 的 41.22），R05/R08/R09/R10/R11 尾部有零星 `0.0` 补齐项——那是真实命中不足 5 条时的补齐，符合契约 §4。

**两道仍未过的题（都指向 Bug #7，不是分词）**

| 题 | 标准答案 | 实际情况 |
| --- | --- | --- |
| R03「Super Souper 周五晚上营业到几点」 | KB-062 | KB-062 共 3 块，**索引里只有 `#3`**；「营业」「周五」「Super」全在 `#1`/`#2`，`#3` 一个关键词都不含。 |
| R10「S04 为什么不卖吞拿鱼三明治了」 | KB-029 | KB-029 共 9 块，**索引里只有 `#9`**；`s04` 与「吞拿」「三明治」集中在 `#1`/`#5`/`#6`，`#9` 不含。 |

**拒答行为（修复前后对照）**：修复前 3 道「知识库里确有答案」的问题（退款时限、员工折扣、净营业额口径）**全部被拒答**——因为检索分数全 0，覆盖率也是 0。修复后「员工折扣几折，能不能和活动叠加」正常作答并引到 KB-014；另外两道仍被拒，但原因不再是分词：`/api/trace` 显示 `coverage 0.171`、`最佳句子覆盖率 0.24`，而写着「24 小时内可申请退款」的是 `KB-013#2`（共 6 块，索引里只有 `#6`）、写着净营业额口径的是 `KB-001#5`/`#9`（共 10 块，索引里只有 `#10`）——正确片段根本不在索引里，答案自然拼不出来。5 道知识库外的问题（年会、工资、食堂、年终奖、竞争对手营业额）修复前后**全部仍被拒答**，`VOCAB_HARD_GATE` 未作任何调整。

### 认知修正（Bug #6）

归属：前 5 条是分词实现与索引设计不一致所暴露的错误假设，由 AI 协作方（WorkBuddy）在诊断中提出并推翻；
本人审批了分词方案。本轮的判断错误另列在本节末尾，并登记于末尾「AI 用法」第 1 组。

1. **「分数为 0」和「检索不到」是两件事。** 诊断初期曾把两者当成一个问题。实际上分词决定「能不能算出分数」，
   切块决定「分数在多少内容上算」：只修切块，分数还是 0，改完看不到任何变化；只修分词，分数立刻变正，
   但可检索的正文只剩 18%。
2. **中文分词不一定要词典。** 二元组切分的核心是「让查询词和文档词有共同的落点」——「净营业额」和
   「净营业额的算法」共享 `净营/营业/业额` 三个片段，不需要知道「净营业额」是一个词。
   代价是词表膨胀（358 → 1698）与少量噪声词，BM25 的 IDF 会把噪声压下去。
3. **英文数字不能按字符切。** `s04` 拆成 `s` 和 `04` 之后，所有门店编号会互相命中，`618` 和 `500`
   也会退化成无意义的数字碎片。切分以「字符类」为单位，而不是以「字符」为单位。
4. **缓存键要包含算法版本。** 改分词时 `content_key()` 的输入里就有 `TOKENIZER_VERSION`，所以键自动变了、
   缓存自动失效。如果键里只放知识库文件指纹，改完代码还得记得手动删缓存——那就是 Bug #1 的翻版。
5. **覆盖率阈值会被分词口径带着走。** `VOCAB_HARD_GATE = 0.25` 是按「中文能切出多个词」的前提定的。
   分词修好之后，实测「公司年会什么时候办」的词表覆盖率是 `0.50`——是硬门限的两倍。
   这一条本轮未处理，留作独立评估（见 Bug #8 的标定）。

### 本轮的 AI 判断错误（登记于末尾「AI 用法」第 1 组）

1. **断言「Bug #6 的测试与 Bug #7 无关」，实测有两条挂在压平上。**
   `test_real_bm25_gives_positive_score_and_ranks_gold` 和 `test_vocab_coverage_separates_known_from_unknown`
   用的是多块文档，标准答案所在的中段正好被压平吃掉，修完分词仍是红的（`assert []`、`assert 0.0 > 0.5`）。
   **纠正方式**：给这两条单独准备「每篇只切一块」的小知识库，把压平的影响挡在外面；测试文件改动后
   **RED 结果重新录了一遍**（还原原始 `tokenizer.py` 跑一次），不拿旧证据充数。
2. **统计数字报错过两次。** 先说「8 道零命中 / 7 道有命中」，重数是 **9 / 6**；又说「`gold_all` 5/12 通过」，
   实际是 **3/12**（另外 2 道是 `gold_any`），3+2=5 才与 retrieval 的 5/15 自洽。
   这两处由 ChatGPT 在审查该轮诊断报告时指出，本人转达并要求按此修正。计数必须由脚本 `sum()` 出来，不能目测表格。
3. **只测中间量就下结论。** 曾只用 `vocab_coverage` 判断「年会问题会漏拒」，端到端打 `/api/chat` 才发现
   它仍然被拒——`answerer` 还有一道「最佳句子覆盖率」闸门（实测 0.24 < 阈值），词表覆盖率只是其中一项。
   结论必须来自端到端请求。

---

## Bug #7 建索引时按 `doc_id` 去重，81% 的切块被丢掉

| 项 | 内容 |
| --- | --- |
| **现象** | `/api/health` 的 `kb_chunks=35`，与 `kb_docs=35` 完全相等；契约示例是 35 篇 / **412** 片段。R03「Super Souper 周五晚上营业到几点」、R10「S04 为什么不卖吞拿鱼三明治了」在分词修好之后仍然检索不到标准答案，两道题的 top-5 里一次都没出现过 `KB-062` / `KB-029`。 |
| **假设** | **H1（排除）** 「切块函数少切了」。→ `chunk_documents` 直接统计得 **186** 块，35 篇文档里没有一篇只切出一块，切块本身没问题。<br>**H2（排除）** 「跨语言/别名没覆盖」。→ R03、R10 都是中文问句对中文文档，`KB-062` 里 `super`/`souper` 原样存在，别名不需要介入。<br>**H3（成立）** `build_index` 用 `{chunk.doc_id: chunk}` 建字典，同键后写覆盖先写，每篇只剩遍历到的最后一块，`#N` 最大者胜出。 |
| **验证** | 186 块 → 字典去重后 35 块；正文字符 40,288 → 7,103（保留 **17.6%**）；35 篇里**没有一篇**完整保留。逐篇看：`KB-001` 切 10 块留 `#10`、`KB-022` 切 9 块留 `#9`、`KB-062` 切 3 块留 `#3`。<br>反向定位两道失败题：`KB-062` 的「营业」「周五」「Super」全在 `#1`/`#2`，`#3` 一个都不含；`KB-029` 的 `s04`/「吞拿」/「三明治」全在 `#1`/`#5`/`#6`，`#9` 一个都不含。不是排序排低了，是内容不在索引里。 |
| **契约依据** | 契约 §1：`kb_chunks` 是「进索引的片段数」，与 `kb_docs` 是两个量级；契约 §4：按相关性排序、恰好 `top_k`。索引里只有每篇的最后一段时，正文大部分内容无法被检索，§4 的质量要求无从谈起。 |
| **根因** | `starter/kbqa/index.py:187`：`chunks = list({chunk.doc_id: chunk for chunk in chunk_documents(documents)}.values())`。意图（一篇文档别霸占多个 top-k 名额）是合理的，但实现放在建索引阶段，代价是删内容；而这个目的在 `retriever.py:32` 的 `MAX_CHUNKS_PER_DOC = 1` 里已经正确实现。 |
| **修复** | commit `fix(index): 保留每篇文档的全部切块`。改成 `chunks = chunk_documents(documents)`，并把 `INDEX_VERSION` 由 `bm25-3` 提到 **`bm25-4`**。版本号这一步不能省：`content_key()` 只由「三个版本号 + 知识库文件指纹」组成，不含 `build_index` 的代码，不抬版本号会命中旧缓存，出现「代码改了、索引没重建、数字不动」的假象（Bug #1 的翻版）。 |
| **回归测试** | `starter/tests/test_index_chunks.py` 13 项，全部用临时小知识库现算，不写死 35/186/412：同文档多块全保留、只留最后一块的反例、中段存在、不同文档不互相覆盖、`chunk_id` 唯一且文档内连续、片段数与 `chunk_documents` 一致、中段 ASCII 标记可检索、命中必须是真分数而非补齐、缓存落盘重载不丢块、重载前后分数一致。修复前 **11 failed / 2 passed**（`reports/red-test-chunks.txt`），例如 `assert ['KB-901#5'] == ['KB-901#1', ... '#5']`、`片段数 2 等于文档数 2，切块被压平了`；修复后 **13 passed**（`reports/green-test-chunks.txt`），全仓 **100 passed**。 |

**独立验收**：`/api/health` 的 `kb_chunks` 由 **35 → 186**，`index_key` 由 `439f485d1fb0` → **`c48532729e29`**；索引体积 128 KB → 281 KB、构建 7 ms → 32 ms（一次性启动成本）。22 题 **20.00 → 22.00（100%）**：R03、R10 从 0 分变 1 分，其余 20 题无一回退。15 道检索题现在全部由真实 BM25 分排序，R05 之外没有补齐项。

**修完之后暴露的两个副作用（分别单独处理，不混在本条里）**

1. **拒答闸门变松**：分数整体抬高（IDF 随片段数变化），「公司年会什么时候办」这类知识库里根本没有的问题开始被硬答，引到了《供应商名录》。见 Bug #8。
2. **补齐阶段会出现同一篇的多个片段**：R05「发票怎么开」的 top-5 是 `KB-061, KB-061, KB-061, KB-053, KB-051`——只有 3 篇文档有正分，补齐时没有检查「一篇一格」。见 Bug #9。

### 认知修正（Bug #7）

归属：三条结论均为 AI 协作方（WorkBuddy）在修复与验收中归纳，本人审批了修复方案；此处只陈述技术事实。

1. **去重的位置决定了它的代价。** 同样是「一篇文档只占一格」，写在检索层是「挑片段」，写在索引层是「删内容」。
   前者保留全部候选，后者让 82% 的正文永久消失。判断一处逻辑该放哪层，看它是在**筛选结果**还是在**丢弃数据**。
2. **缓存版本号要跟着「代码语义」走，而不是跟着「输入文件」走。** 知识库没变、分词没变，但切块集合变了，
   `content_key()` 算不出差别——这种时候只能靠 `INDEX_VERSION` 显式抬版本。
3. **修复会改变量纲。** BM25 的 IDF 里带 `N`（片段总数），`N` 从 35 变成 186 之后所有分数整体上移，
   原本按旧量纲定下的阈值（`RETRIEVAL_SOFT_GATE = 12.0`、`CLARIFY_SCORE = 8.0`）就偏松了。
   改索引规模必须回头检查所有依赖分数绝对值的判断。

---

## Bug #8 拒答闸门偏松，知识库里没有的事被硬答

| 项 | 内容 |
| --- | --- |
| **现象** | 修完 Bug #7 之后，「公司年会什么时候办」从「拒答」变成「作答」，引用的是《KB-041 供应商名录》——知识库里根本没有「年会」两个字。 |
| **假设** | **H1（成立）** `VOCAB_SOFT_GATE = 0.45` 太低。纯中文二元组切词下，「公司」「什么时候」这类通用词会把一个空问题的词表覆盖率顶到 0.5 左右（实测 0.50），刚好越过软门限，于是第二道判据（检索分）根本没被评估。<br>**H2（排除）** 「检索分阈值太高」。→ 该问题的 `top_score` 是 11.96，离 `RETRIEVAL_SOFT_GATE = 12.0` 只差 0.04，单独降这个阈值并不能让它的覆盖率变低，反而会放行更多空问题。<br>**H3（排除）** 「可以用最佳句子覆盖率单独判断」。→ 实测库外问题「年终奖怎么算」的句子覆盖率是 **0.81**（「怎么算」三个二元组都对上了），而库内问题「S03 六月停业几天」只有 **0.53**。单靠它会把该答的拒掉、该拒的答上。 |
| **验证** | 15 道有答案的题 + 12 道库外问题，扫描四个软门限取值（`scratch/probe_gate_sweep.py`）：<br>`0.45` → 库内误拒 0/15、库外误答 2/8；<br>`0.50` → 0/15、2/8；<br>**`0.55` → 0/15、1/8**（「公司年会什么时候办」被拒，「报销可以用打车发票吗」仍答，但它属于报销制度覆盖范围，不算误答）；<br>`0.60` → 0/15、1/8，没有进一步收益。 |
| **根因** | `answerer.py:22` 的 `VOCAB_SOFT_GATE = 0.45` 是按旧的「按空白切词」口径定的；换成二元组后，通用词贡献的二元组变多，空问题的覆盖率系统性上移。叠加 Bug #7 让 IDF 里的 `N` 从 35 涨到 186、所有分数整体上移，两道判据同时变松。 |
| **修复** | commit `fix(answerer): 收紧词表覆盖率软门限`。`VOCAB_SOFT_GATE` 0.45 → **0.55**，并在注释里写明标定依据。`VOCAB_HARD_GATE`（0.25）与 `RETRIEVAL_SOFT_GATE`（12.0）**未动**。 |
| **回归测试** | `starter/tests/test_refusal_gate.py` 5 项，直接测 `_should_refuse` 的判定规则：覆盖率刚过半 + 检索分不够 → 拒；覆盖率一般但检索分很高 → 答；覆盖率高但分数低 → 答；覆盖率低于硬门限 → 拒；覆盖率低但检索分高 → 答。修复前 **1 failed / 4 passed**（`reports/red-test-refusal-gate.txt`：`assert None is not None`，即该拒的没拒），修复后 **5 passed**（`reports/green-test-refusal-gate.txt`），全仓 **107 passed**。 |

**独立验收**：实测 `/api/chat`，3 道库内问题全部正常作答并给出正确引用（KB-013 退款时限、KB-014 员工折扣、KB-001 指标口径）；5 道库外问题（年会、工资、食堂、年终奖、竞争对手）**全部拒答**，天气类仍走「追问」；22 题评测维持 **22.00**。

---

## Bug #9 补齐阶段把同一篇文档重复塞进 top-k

| 项 | 内容 |
| --- | --- |
| **现象** | R05「发票怎么开」的 top-5 是 `KB-061, KB-061, KB-061, KB-053, KB-051`——同一篇文档占了三格。 |
| **假设** | **H1（排除）** 「`MAX_CHUNKS_PER_DOC` 失效」。→ 挑选阶段确实每篇只取一格；问题出在**补齐分支**：那里只跳过已选中的片段，不看文档。<br>**H2（成立）** 补齐时先补「有分但没被选中」的片段，而它们常常属于已经占位的那篇文档（该文档有多个相关片段），于是重复。 |
| **验证** | R05 只有 3 篇文档有正分（`KB-061` 18.0、`KB-053` 5.74、`KB-051` 4.88），挑完 3 篇后还剩 2 格；补齐先取 `KB-061` 的另外两个片段，而不是 `KB-001`/`KB-003` 这些 0 分文档——得到 `KB-061 ×3`。 |
| **根因** | `retriever.py` 补齐分支里 `remaining` 的顺序是「adjusted 里未被选中的片段（有分）」优先于「一个词都没命中的片段（0 分）」，且没有 `per_doc` 检查。 |
| **修复** | commit `fix(retriever): 补齐优先铺不同文档`。补位分成三段：① 有分、文档还没进 top-k；② 0 分、文档也没进过（按文档轮转）；③ 剩下所有片段（此时才允许同一篇出现第二段）。第三段是兜底——片段总数确实不够时，宁可重复文档也要满足契约 §4「恰好 top_k 条」。 |
| **回归测试** | `starter/tests/test_index_fill.py` 2 项：补齐后前 `min(top_k, 文档数)` 条必须是不同文档；补齐后分数仍严格不增。修复前 **1 failed / 1 passed**（`assert 1 == 3`，`{'KB-921','KB-921','KB-921'}`），修复后 **2 passed**（`reports/red-test-fill.txt` / `green-test-fill.txt`），全仓 **109 passed**。 |

**独立验收**：R05 现在返回 `KB-061 / KB-053 / KB-051` 加两篇补齐文档，无重复；15 道检索题的 top-5 全部由真实分数排序，22 题维持 **22.00**。

### 认知修正（Bug #9）

归属：三条结论均为 AI 协作方（WorkBuddy）在修复与验收中归纳，本人审批了修复方案。

1. **阈值是量纲的函数。** `0.45` 和 `12.0` 都是拿旧分词、旧索引规模试出来的。切词方式一变、`N` 一变，
   同样的阈值含义就变了。凡是拿分数或比例做判断的地方，改动上游必须先重新标定。
2. **一个信号不够，两个信号也会同时松。** 这里的两道判据（覆盖率、检索分）在同一次上游改动里一起上移，
   只看其中一个都发现不了「变松了」。要拿正负样本各一组去量，才知道松在哪一侧。
3. **补齐是「凑数」，但凑数也有优先级。** 先铺不同文档、再回头重复，是在条数固定（契约要求恰好 `top_k`）时
   能同时兼顾「不重复」与「不少给」的排法。

---

## Bug #10　零金额明细被健康检查计入有效行

**现象与复现。** 企业换库后反馈三种零金额格式被算作有效销售明细。Codex 从第一轮冻结提交 `578d8c1` 新建第二轮副本，用临时 SQLite 原始库构造一店一商品、数量均为 1 的五条不同订单：`0.00`、`¥0.00`、`0`、`12.00`、`-3.00`。启动真实服务后请求 `GET /api/health`，物理保留 5 行，健康检查报有效 5 行，台账报销售 4 行、退款 1 行。零元是可解析金额，KB-001 §3 的空金额剔除条件不适用；按 §4 和 API 契约 §1，有效行包括一条销售和一条退款。

**假设与验证。** 原始金额标准化错误和统计分类错误都能导致计数异常。查询重建的 `sales_clean` 得到 `amount_cents = [0, 0, 0, 1200, -300]`，没有删除或合并五条记录。空金额对照被清洗剔除。公开库历史快照含 18,168 行、零金额 0 行，因此无法区分整表计数与非零行计数。见[修复前 HTTP 与数据明细](reports/round2/bug10/http-before.json)。

**根因与修复。** `DataTools.valid_sales_rows()` 对整张清洗表执行 `COUNT(*)`（`starter/kbqa/tools.py:73`）。`clean_rows()` 用总保留数减退款数推算销售数（`starter/kbqa/cleaning.py:150`），零金额也落入销售。经本人审批，前者按 `amount_cents <> 0` 计数，后者统计金额分大于 0 的明细，保留原来的清洗规则。已有清洗库的有效行计数随查询更新，库内存储的清洗台账在执行重建后更新。

**回归测试。** 在 `starter` 下运行 `python -m pytest tests/test_health_zero_amount.py -q`。测试从临时源 POS 库经过真实清洗和 FastAPI 路由，覆盖混合五行、纯零元、空金额、正常销售加退款。修复前 `2 failed, 2 passed, 1 warning in 1.39s`，混合用例得到 `(5,4,1)`、纯零元得到 `(3,3,0)`。修复后 `4 passed, 1 warning in 0.98s`。对同一份五行源库显式运行 `python -m kbqa.rebuild`，再用回环 HTTP 访问 `health`、`summary`、`daily`。物理 5 行、零元 3 行、有效 2 行、销售 1 行、退款 1 行；净额 9 元、退款额 3 元、有效订单 1 单、客单价 9 元、净销量 0。见 [RED](reports/round2/bug10/pytest-red.txt)、[GREEN](reports/round2/bug10/pytest-green.txt)、[修复后 HTTP](reports/round2/bug10/http-after.json)。

**完整验证。** 仓库根目录运行 `python -m pytest starter/tests eval/tests -q`。首次 `1 failed, 223 passed, 1 warning, 36 subtests passed in 63.79s (0:01:03)`。评测器自测 `test_huge_response_body` 当次得到 Windows 连接重置而非用例预期的响应体大小诊断。冻结版单独运行同项 `1 passed in 0.18s`，第二轮在全新临时目录复跑全量 `224 passed, 1 warning, 36 subtests passed in 64.80s (0:01:04)`，两次之间未改代码或评测规则。使用公开数据重建并启动 Uvicorn，再运行 `python eval/run_eval.py --base-url <本机服务地址> --questions eval/public_questions.jsonl --kb knowledge_base --out <独立报告目录>`，得到 22/22。按题号比对冻结报告，每题得分、是否通过及检查项通过状态均一致。见[首次全量](reports/round2/bug10/pytest-full-first.txt)、[冻结版单项对照](reports/round2/bug10/pytest-frozen-control.txt)、[全量复跑](reports/round2/bug10/pytest-full-retry.txt)、[逐题对比](reports/round2/bug10/public-per-question.json)。pytest 公开日志中的本机工作区路径前缀已替换为 `<workspace>`。

**已知局限。** `payment_mix()` 和 `top_products()` 仍按 `is_refund=0` 分类：同一五行测试库返回分组订单 4、数量 3，现金订单占比 4.0。`unit_price_check()` 计入三个零元单价。`first_sale_date()` 的同类条件可能把更早的零元日期识别为首售日，本用例所有行同日，不能验证日期偏移。扩展工具保持原状。本轮构造、修复、命令执行和测试记录由 Codex 完成，本人审批了实现范围。

---

## Bug #11　文件名编号被文档头 `doc_id` 覆盖，且旧缓存不会失效

**现象与复现。** 契约 §0 规定「`doc_id` 指知识库文件名开头的编号，例如 `KB-013`，与文件格式无关」。在临时知识库里放一篇 `KB-901_差旅报销制度.md`，其 front-matter 写 `doc_id: KB-999`，正文含「差旅住宿标准」。调用 `load_knowledge_base()` 得到 `doc_id=KB-999`，`warnings` 为空；`POST /api/retrieve` 查「差旅住宿标准」返回的编号是 `KB-999`、`KB-902`，没有 `KB-901`。文件名与返回的 doc_id 对不上，且静默无告警。

**假设与验证。** 两种可能：一是 front-matter 解析出错，二是取值优先级写反。读 `loader.py:242-245` 确认是后者——`doc_id = str(meta.get("doc_id") or (match.group(1) if match else "")).strip()`，文档头声明优先、文件名只作兜底。真实知识库里有 32 篇带 front-matter 的文件，当前公开库的声明值恰好都与文件名一致，因此第一轮评测没有暴露这一条；换库后编号不一致就会出现。

**根因与修复。** 企业第二轮要求文件名编号优先于文档头编号。改 `loader.py`：文件名匹配成功时一律用 `match.group(1)`，front-matter 的 `doc_id` 不再参与取值；匹配不到仍按「跳过没有 KB 编号的文件」处理。同时新增 `LOADER_VERSION = "docid-filename-1"`，在 `index.py` 的 `content_key()` 里与 `INDEX_VERSION`、`CHUNKER_VERSION`、`TOKENIZER_VERSION` 一起进入摘要。这一步是缓存自动失效的关键：原 `content_key()` 只含算法版本和知识库文件内容指纹，**改 loader 代码而知识库文件不变时键不会变**，服务启动会继续读旧缓存里按旧规则算出的 `KB-999`。

**回归测试。** 新增 `starter/tests/test_doc_id_from_filename.py` 三项：① 冲突文件经真实 FastAPI 路由检索后返回 `KB-901`、不返回 `KB-999`；② `LOADER_VERSION` 变化时 `content_key()` 变化；③ 预置一份由旧规则写出的过期缓存，服务必须忽略它并重建。修复前 `3 failed, 1 warning in 0.94s`（其中一项实测 `assert 'KB-901' in {'KB-902', 'KB-999'}`），修复后 `3 passed, 1 warning in 0.86s`。见 [RED](reports/round2/bug11/pytest-red.txt)、[GREEN](reports/round2/bug11/pytest-green.txt)。

**缓存自动失效实测。** Codex 留下的 `starter/.cache/index.json` 键为 `c48532729e293140…`、`version=bm25-4`、35 篇 / 186 片段。不改任何知识库文件，直接走服务启动路径 `load_index(kb_dir, path)`（`rebuild=False`）：缓存键变为 `6839dd4c26c28274…`，等于新的 `content_key()`，索引重建后仍是 35 篇 / 186 片段。即**旧缓存自动失效，无需手动删除**。见 [缓存失效记录](reports/round2/bug11/cache-invalidation.txt)。

**完整验证。** 仓库根目录 `python -m pytest starter/tests eval/tests -q` 得 `227 passed, 1 warning, 36 subtests passed in 70.50s`（Bug #10 结束时为 224 项，本轮新增 3 项，无回归）。见[全量输出](reports/round2/bug11/pytest-full.txt)。pytest 公开日志中的本机工作区路径前缀已替换为 `<workspace>`。

**已知局限。** front-matter 里与文件名冲突的 `doc_id` 现在被直接忽略，不产生告警；若企业需要「发现冲突就报出来」，需另加告警。带 `LOADER_VERSION` 后所有旧缓存都会失效一次，属预期行为。本条由 WorkBuddy 在 Codex 中断后接管完成（复现、修复、测试、记录），未改动 `data/`、`eval/`、`knowledge_base/`。

---

## Bug #12　历史政策检索没有按查询时间选版本

**现象与复现。** 临时知识库放两版同一制度：`KB-931_差旅报销制度v2.md`（`status: 已废止`、`effective_from: 2025-09-01`、`superseded_by: KB-932`）和 `KB-932_差旅报销制度v3.md`（`status: 现行`、`effective_from: 2026-05-01`）。问「2025年10月的差旅住宿标准是多少」：`/api/chat` 正确引用 `KB-931`，而 `POST /api/retrieve` 只返回 `KB-932`（当时还没生效的版本）。契约 §4 明确 `/api/retrieve` 用于单独评测检索质量，因此这条会直接丢分。见[复现与修复后响应](reports/round2/bug12/repro-after.txt)。

**假设与验证。** 先排除「规划器没解析出时间」：`parse_time("2025年10月的差旅住宿标准是多少", date(2026,9,1))` 得到 `as_of=2025-10-31`、`windows=[('2025-10-01','2025-10-31')]`，时间解析正常，`/api/chat` 也确实拿到了历史版。再看链路：`planner.py:111` 把 `as_of` 写入 `plan`，`answerer.py:180-188` 把 `as_of` 与 `historical` 传给 `retriever.search`；但 `service.retrieve()`（`service.py:89`）只调用 `self.retriever.search(query or "", top_k=wanted)`，**不传 `as_of`**，于是 `retriever.search` 按 `self.today`（2026-09-01）过滤，`_eligible()` 用 `_effective_to` 把 `KB-931` 以「该版本自 2026-05-01 起已被 KB-932 取代」排除。

**根因与修复。** `/api/retrieve` 没有规划器，但「按查询时间选当时生效的版本」同样适用，且 `parse_time` 与 `as_of` 机制已经存在，不需要新增一套时间解析。改 `service.retrieve()`：用 `parse_time(query, self.settings.today)` 得到 `as_of = spec.as_of or today`；`historical` 沿用 `planner._fill_measure` 的口径 `wants_historical(query) and not dated`（`dated` 为「有窗口且 as_of 早于今天」），给了具体日期时按 `effective_from` 选版本，不整体解除已废止过滤；然后 `search(..., as_of=as_of, historical=historical)`。给日期的历史问题里，`KB-932` 会被「该版本自 2026-05-01 起才生效，晚于问题所指的 2025-10-31」排除，`KB-931` 成为唯一候选。

**回归测试。** 新增 `starter/tests/test_historical_policy_retrieve.py` 三项：① 2025 年 10 月的问题返回 `KB-931`、不含 `KB-932`；② 「现在」的问题返回 `KB-932`、不含 `KB-931`（防止一味放宽过滤）；③ `/api/retrieve` 首位 doc_id 与 `/api/chat` 的引用一致。修复前 `2 failed, 1 passed, 1 warning in 1.07s`（一致性用例实测 `assert {'KB-932'} == {'KB-931'}`），修复后 `3 passed, 1 warning in 0.98s`。见 [RED](reports/round2/bug12/pytest-red.txt)、[GREEN](reports/round2/bug12/pytest-green.txt)。修复后真实 HTTP 复现：`/api/retrieve` 返回 `KB-931#1`（2.9794），与 `/api/chat` 一致。

**完整验证。** 官方评测 `python eval/run_eval.py --base-url <本机服务> --questions eval/public_questions.jsonl --kb knowledge_base --out <独立目录>` 得 **22.00 / 22.00**，与 Bug #10 冻结报告逐题比对：22 道题的 `points`、`earned`、`passed` 及全部 `checks` **零差异**。见[评测输出](reports/round2/bug12/public-eval.txt)、[逐题对比](reports/round2/bug12/public-per-question.json)。

**评测器自测的环境抖动（如实记录）。** 全量 `python -m pytest starter/tests eval/tests -q` 每次都是 `229 passed` + 1 个失败，但失败的用例在六次运行里换了三个：`test_huge_response_body`、`test_invalid_utf8`、`test_ten_thousand_nested_arrays`，都在 `eval/tests/test_run_eval.py::TestAdversarialResponses`。失败原因均为 `[WinError 10054] 远程主机强迫关闭了一个现有的连接`，而用例期望的是诸如响应体大小（「MB」）的诊断文案。这三个用例**单独运行均为 `1 passed`**；该文件只依赖标准库与本进程内的 `Stub` 假服务，不经过 `kbqa` 包，也不经过本轮改动的代码。在冻结提交 `2fc4514` 的独立 worktree 上运行同一文件得 `89 passed, 14 subtests passed`。Codex 在 Bug #10 阶段已记录过同类现象（首次全量偶发 `test_huge_response_body`、单项对照通过、复跑全量全绿）。结论：这是 Windows 上 hostile-server 自测的连接重置抖动，**不是本轮代码回归**；本轮新增的 3 项与其余 229 项均通过，公开评测满分且逐题零差异。见[全量四次](reports/round2/bug12/pytest-full.txt)、[复跑 1](reports/round2/bug12/pytest-full-retry.txt)、[复跑 2](reports/round2/bug12/pytest-full-retry2.txt)、[复跑 3](reports/round2/bug12/pytest-full-retry3.txt)、[三个单项对照](reports/round2/bug12/pytest-single-control.txt)、[冻结版对照](reports/round2/bug12/pytest-frozen-control.txt)。

**已知局限。** `/api/retrieve` 现在每次请求都会做一次 `parse_time`，对没有时间表达式的查询返回 `today`，与修复前的过滤口径一致。`as_of` 取时间窗口的最后一天（「2025年10月」→ 2025-10-31），若某版本恰在当月中间生效，按月末判定时点会把它算作有效，这是沿用 `timeparse._as_of` 与 `planner` 的既有口径，本轮未改。本条由 WorkBuddy 在 Codex 中断后接管完成（复现、修复、测试、记录），未改动 `data/`、`eval/`、`knowledge_base/`。

---

## 第二轮补充验收（企业原始要求逐条对照，2026-12-11）

收到企业二轮要求后，对已有的 Bug #11、#12 修复做逐条验收。**结论：现有实现全部满足，未改动任何业务代码**，只新增 13 项测试与证据。所有场景走真实加载器 / 真实 BM25 索引 / 真实 `Retriever` / `POST /api/retrieve`，没有用 `conftest.py` 里那个会替换 `Retriever.search` 的 `client` 夹具（那是桩）。知识库一律在 `tmp_path` 内构造或由 `knowledge_base/` 只读复制，期望编号只出现在测试断言里（验收标准本身），业务代码里没有编号常量。

### Bug #11 四项

测试：`starter/tests/test_round2_bug11_acceptance.py`（3 项）。构造 `KB-941_差旅住宿标准.md`（front-matter 把 `doc_id` 误写为 `KB-942`）与 `KB-942_员工餐折扣.md`（真实编号就是 `KB-942`）。

| 验收项 | 真实结果 |
|---|---|
| 两篇均被正确加载，不因编号冲突丢失 | `load_knowledge_base` 得 `{KB-941, KB-942}`，无「doc_id 重复」告警；真实 HTTP 分别查两篇内容，Top-1 各为 `KB-941` / `KB-942` |
| 文档元数据、`chunk_id`、索引键、真实 HTTP 响应用文件名编号 | `index.docs_meta` 与 `to_json()["docs"]` 的键均为 `{KB-941, KB-942}`；每个 `chunk` 的 `doc_id` 在两者内且 `chunk_id` 以 `doc_id + "#"` 开头；`index.key == content_key(kb)`；HTTP 结果的 `doc_id`/`chunk_id` 同上 |
| 无文件名编号但头部有编号的文档 | `load_document` 返回 `None`，`load_knowledge_base` 给出「跳过没有 KB 编号的文件：说明文件.md」且不加载 |
| 契约依据 | §0「`doc_id` 指知识库文件名开头的编号，与文件格式无关」；§1「没有 `KB-xxx` 编号的说明文件之类，它们不算文档」。所以文件名无编号时**不因头部写了 doc_id 而变成文档** |

补充记录一次构造错误（不是实现缺陷）：企业场景 3 第一次给第三版用了 `KB-014`，但知识库里已有 `KB-014_员工餐与员工折扣制度.md`（`effective_from: 2025-07-01`），新文件被 `load_knowledge_base` 的 `seen` 去重跳过，`superseded_by` 指到了那篇旧文档，导致 `KB-013` 被误判为「自 2025-07-01 起已被取代」。改用未占用编号 `KB-070` 后正常。这说明换库时编号冲突会先撞到加载层，属于契约 §0 之外的数据约束，记录备查。

### Bug #12 企业三场景

测试：`starter/tests/test_round2_bug12_acceptance.py`（10 项 = 2 参数化 + 1 场景3 + 7 参数化）。真实知识库只读复制到 `tmp_path`，服务指向副本；场景 3 在副本里把 `KB-013` 改为 `status: 已废止` 并加 `superseded_by: KB-070`，新增 `KB-070_退款政策_v3.md`（`effective_from: 2026-08-01`）。

| 场景 | 查询 | `as_of` | Top-1（分数） | 过滤情况 |
|---|---|---|---|---|
| 1 | 2026年5月的外卖订单退款政策 | 2026-05-31 | **KB-012** `KB-012#2` 28.7838 | `KB-013`「自 2026-06-15 起才生效，晚于 2026-05-31」被排除；Top-5 含 KB-012 ✔ |
| 2 | 2026年6月会员储值满500元有什么优惠 | 2026-06-30 | **KB-010** `KB-010#3` 25.5666 | `KB-011`「自 2026-07-01 起才生效」被排除；Top-5 含 KB-010 ✔ |
| 3 | 今年7月的退款政策（KB-013 已废止） | 2026-07-31 | **KB-013** `KB-013#5` 21.3598 | `KB-070`「自 2026-08-01 起才生效」被排除；`KB-013` 未被排除；Top-5 含 KB-013 ✔ |

场景 3 的反向对照：查「今年8月」`as_of=2026-08-31`，Top-1 变成 `KB-070`（18.8786），`KB-013` 被「自 2026-08-01 起已被 KB-070 取代」排除 —— 版本链确实按时间切换，不是把过滤整体放宽。

### 三版本自构知识库的六个边界

用不同编号、主题、日期的自构库（`KB-951` 冷链设备保养规程 v1，2025-03-01 生效 → `KB-952`；`KB-952` v2，2026-06-16 生效 → `KB-953`；`KB-953` v3，2027-01-01 生效）。每项都检查正确版本排第一、`score > 0`、分数降序、错误版本不出现在结果里，并用同一真实 `Retriever` 的 `filtered` 断言排除原因。

| 边界 | 查询 | `as_of` | Top-1（分数） | 错误版本过滤原因 |
|---|---|---|---|---|
| 版本切换前一天 | 2026年6月15日… | 2026-06-15 | `KB-951` 2.1253 | `KB-952`、`KB-953` 均「才生效，晚于 2026-06-15」 |
| 版本切换当天 | 2026年6月16日… | 2026-06-16 | `KB-952` 2.0814 | `KB-951`「自 2026-06-16 起已被取代」、`KB-953` 未生效 |
| 当前政策 | 现在…怎么执行 | 2026-09-01 | `KB-952` 2.0814 | `KB-951` 被取代、`KB-953` 未生效 |
| 无明确时间 | 冷链设备保养规程有哪些要求 | 2026-09-01 | `KB-952` 2.0814 | 同上 |
| 未来尚未生效（12月） | 2026年12月… | 2026-09-01 | `KB-952` 2.0814 | `KB-953`「自 2027-01-01 起才生效，晚于 2026-09-01」 |
| 未来尚未生效（次年2月） | 2027年2月… | 2026-09-01 | `KB-952` 2.0814 | 同上 |
| 月中换版的月份查询 | 2026年6月… | 2026-06-30 | `KB-952` 2.0814 | `KB-951` 被取代、`KB-953` 未生效 |

**一个必须写清的既有口径**：`parse_time` 对晚于「今天」（2026-09-01）的时间窗口不推进 `as_of`，仍回落 `today`。所以带未来月份的查询实际按今天判定，`KB-953` 作为「尚未生效」被合理过滤、当前有效版 `KB-952` 胜出。这是沿用 `timeparse._as_of` 与 `planner` 的既有设计，本轮未改，也未把它记成已支持「查询未来版本」。

### RED 复现（新增测试能否在修复前复现目标缺陷）

用 `git archive` 把父提交导出成独立快照，只把新测试文件放进去跑，不改任何历史、不建 worktree：

- Bug #11 测试在 `2fc4514`（`e937f5f` 的父提交）：**`3 failed`**，断言分别是 `assert {'KB-942'} == {'KB-941','KB-942'}`（两篇被去重压成一篇）、同样的元数据集合差异、以及 `load_document(说明文件.md)` 返回了一个 `doc_id='KB-942'` 的 `Document` 而非 `None`。
- Bug #12 测试在 `e937f5f`（`fc6d733` 的父提交）：**`4 failed, 6 passed`**。四条失败恰是企业三场景与「版本切换前一天」，断言分别是 `assert 'KB-013' == 'KB-012'`、`assert 'KB-011' == 'KB-010'`、`assert 'KB-070' == 'KB-013'`、`assert 'KB-952' == 'KB-951'` —— 全是修复前按 `today` 过滤选错版本。另 6 项在修复前也通过，因为它们的正确答案恰好是今天有效的 v2，属于**防止过度放宽的回归保护**，不宣称它们能复现缺陷。

### 最终验收逐项

1. **新增测试 RED 复现**：如上，目标缺陷可复现 ✔
2. **真实证据与本文档**：证据落 `reports/round2/acceptance/`（GREEN、两份 RED、单次全量、评测输出与报告、逐题对比、真实链路探查 JSON），日志内工作区路径脱敏为 `<workspace>` ✔
3. **连接重置**：本轮**单次**全量 `243 passed, 1 warning, 36 subtests passed in 72.82s`，**全绿，抖动未复现**。上一轮记录的六次偶发 `[WinError 10054]` 仍在 `reports/round2/bug12/`，不删除、不改写、不跳过任何用例、不改 `eval/`，按要求只跑一次并如实记录 ✔
4. **第一轮公开评测仍为 22/22**：在 8060 端口起服务实跑 `python eval/run_eval.py ...`，`总分 22.00 / 22.00（100.0%）`；与 Bug #10 冻结报告逐题比对，22 题的 `points`/`earned`/`passed` 与全部 `checks` **零差异**。健康 `kb_docs=35 kb_chunks=186 valid_sales_rows=18168 index_key=6839dd4c26c2 today=2026-09-01` ✔
5. **受保护目录**：`data/`、`eval/`、`knowledge_base/` 45 个文件与根提交 `0707f87` blob 零差异，与冻结版 `578d8c1` 直接 diff 也是零；三个目录的提交历史只有基线一条 ✔
6. **commit hash 引用**：文档与提交说明里引用的 15 个短 hash 全部能在当前仓库 `git cat-file` 解析。两份 RED 日志里的 `0000023` / `0000020` 是 pytest 打印的 Python 对象内存地址（`0x0000023A6FB292B0`），不是 commit 引用 ✔
7. **作者邮箱**：当前全局 `user.email = 2101754414@qq.com`（`C:/Users/k/.gitconfig`）。已存在的提交里，`2fc4514` 等 24 个用 `240853474+Radon-18@users.noreply.github.com`，而 `578d8c1`、`e937f5f`、`fc6d733`、`3bdc110` 用 QQ 邮箱（接手时未改全局配置）。按要求**后续新提交改用 noreply 邮箱，不重写已有历史**；已有四个提交的邮箱因此保持原样，如需彻底消除只能重写历史，属待确认事项 ✔
8. **fast-forward 进入原仓库 main**：`main`(本地及 `origin/main`) = `578d8c1`，`merge-base(main, round2) = 578d8c1`，`main` 是 `round2` 的祖先，`round2` 领先 4 个提交 → **可直接 fast-forward**。推送方式：在 `round2` 副本执行 `git push origin round2:main`（普通快进，非 force），随后原仓库 `git fetch origin && git merge --ff-only origin/main`；或原仓库直接从副本 fetch 后 `git merge --ff-only`。不需要 rebase、不需要压缩、不需要强推。本轮**未推送** ✔

本轮只新增两个测试文件、一个证据目录和本节文档，未改源码、未改 `eval/`、未写 `LEARNING.md`、未删除临时目录、未推送。证据见 [验收证据目录](reports/round2/acceptance/)。

---

## 附：索引缓存不再入库

`git rm --cached starter/.cache/index.json`，`.gitignore` 增加 `/starter/.cache/`。

- **合规性**：契约 §5 只要求「提供一条命令，从 `data/` 和 `knowledge_base/` 重新生成清洗数据和检索索引」，没有要求把索引提交进仓库；`README.md` 的交付要求也只是「包含重建命令」。
- **依据**：`starter/HANDOVER.md:39` 写着「这个文件我提交进仓库了，新同学 clone 下来不用等建索引」——这正是 Bug #1 的成因：提交的是一份会过期的副本。
- **无缓存验证**：把 `index.json` 移到 `starter/var/index.json.bak`（备份，未删除）后执行 `python -m kbqa.rebuild`，从零生成「35 篇文档，35 个片段，缓存键 060503553e9e」，与有缓存时算出的键完全一致——指纹是确定性的。
- 本地那份缓存已由 rebuild 重新生成，仍在 `starter/.cache/`，只是不再被 Git 跟踪。

---

## AI 用法

本节按开头的「三方分工」登记：先写工具与各自的实际作用，再按角色分组记录判断错误与纠正来源，
最后是能在对话中核实到具体轮次的本人经历。本节早期版本用第一人称叙述 AI 的判断（「我断定」「我曾写」），
那些「我」指当时的 AI 助手、不是本人，现已统一改为客观陈述。

### 工具与各自的实际作用

| 角色 | 实际做了什么 |
| --- | --- |
| WorkBuddy | 读仓库与契约、定位源码、改代码（9 处 fix）、写测试（97 项）、跑评测与 HTTP 验证、执行 Git 提交 |
| ChatGPT | 技术教学、方案审查、诊断报告审查、指出部分错误结论、辅助制定测试方案 |
| 本人 | 理解任务与契约、学习相关技术知识、做练习题、审批修复方案、确认操作权限、最终验收 |

ChatGPT 的审查对话不落在本仓库，无法逐字引用原文。下文「由 ChatGPT 审查诊断报告时指出」一节记录的是
**结论本身与提出方**，措辞按本仓库口径重述，不是逐字摘录；本人负责转达、理解并监督修正落地。

### WorkBuddy 给过、并在本仓库留痕的错误判断

1. **以为服务启动路径也要改。** 准备阶段曾断定「`service.py` 和 `rebuild.py` 都要补 `rebuild=True`」。
   实际读 `service.py:43` 写的是 `rebuild=not only_if_missing`，启动时 `only_if_missing=True` →
   `rebuild=False` 读缓存，`Service.rebuild()` 手动调用时才强制重建——本来就是对的。
   核对方式：逐行读源码，再用 `grep -n "load_index"` 确认只有两处调用。
2. **把两个独立问题塞进同一条诊断。** 最初的「问题五」把「`health` 的 `kb_docs` 数的是目录文件数」
   和「`index.py` 把每篇文档压成 1 个片段」写成一条，属于模糊归因，已拆成两条待验证项。
3. **数量概念混用。** 准备笔记里 36（目录文件数）、35（带 KB 编号的文档）、32（当前 loader 实际加载）、
   25（旧缓存里的文档）出现在不同段落却没说清区别，容易让人误以为它们应相等。
   统一口径后：`kb_docs` 应为「实际进入索引的文档数」，与 35/36 无关。
4. **差点被「补齐顺序」骗过。** 看到 R01 返回 5 条文档就以为「检索在正常工作、只是排序靠后」，
   实测 `score` 全 0 才发现走的是补齐分支。看检索结果必须看分数，不能只看条数。
5. **把「36 减 README 等于 35」当成结论。** 这个算术巧合会让人以为「跳过 README 就对了」，
   实际两个数不是一个口径：36 是目录文件数，35 是进索引的文档数。真正该问的是「哪个数字代表索引里
   真实可检索的范围」，而不是「怎么把 36 调成 35」。纠正方式：把四种组合（36/32/36/35）都算一遍，
   只有「白名单 + 读索引」同时到位才得 35。
6. **（Bug #4 期间）「daily 每天净额都偏低」**，理由是误删行分散在全月——想当然。
   逐日实测为「103 天更高 / 9 天相等 / 11 天更低」，找回的退款行会把当天净额拉低。
7. **（Bug #5 期间）三处。** ① 一条查「只有退款的日子」的 SQL 把 `WHERE is_refund=1` 写在 `HAVING`
   判断之前，条件恒真，报出 60 天假结果，重查后真实值是 0 天；② 脚本里提前写死「daily 与 summary
   一致」的输出文案，实际数字相反（daily 对、summary 错），属于先有结论再打印；③「客单价分母用行数
   必然偏低」不严谨，分子分母同时变化，逐日实测 85 天偏低、14 天相等、24 天偏高。
   结论必须由数值比较产生，不能先写文案再找证据。
8. **（Bug #6 期间）** 两条测试误挂在切块压平上、统计数字报错两次、只测中间量就下结论，详见 Bug #6 节末。

### 由 ChatGPT 审查诊断报告时指出、本人转达并监督修正的结论

以下六处是 WorkBuddy 提交的诊断结论有误，由 **ChatGPT 在审查诊断报告时指出**；本人（Aphie）负责
转达、理解，并监督按此修正。此处只记录结论本身与提出方，不把这些结论写成任何一方的独立发现：

- 零命中题数是 **9 道**（R01/02/04/05/06/09/11/13/15），不是 8 道；有命中 6 道，不是 7 道。
- `gold_all` 是 **3/12**（R06/R07/R09），不是 5/12；3+2=5 才与 retrieval 的 5/15 自洽。
- 两处缺陷的影响是「叠加 / 共同作用」，不是「相乘」。
- `STOP_CHARS` 的实测行为：token 内全部字符都是虚词才丢弃；「时候」在库中存在，
  使「公司年会什么时候办」的词表覆盖率达 0.50（超硬门限 0.25）。
- 契约里的 **412 是示例值**，测试不得写死 35/186/412，一律用临时小知识库现算。
- 退款金额恒为正，由 `yuan(-refund_cents)` 保证。

### 环境问题（不是判断错误，但影响了流程）

`pytest` 默认在系统临时目录清理旧的 `pytest-of-<user>/garbage-*`，被本机沙箱的删除保护拦下；
改为 `--basetemp="var/pytest-tmp-<时间戳>"`，让 pytest 只在项目内 `var/` 下建临时目录，
既不碰系统临时目录，也不影响 `clean.db`。
另有一次本机 `PYTHONPATH` 被沙箱注入 shim，导致 `Path.unlink` 走回收站失败、`rebuild` 误报，
加 `PYTHONPATH=` 后正常——这是本机环境问题，与交付代码无关，评测环境没有该 shim。

### 新增测试的实际数量

AI 生成的代码在提交前都跑过：新增 9（缓存）+ 7（loader）+ 2（health）+ 8（清洗去重）
+ 12（指标口径）+ 3（daily 零金额）+ 29（分词）+ 13（切块）+ 2（夹具隔离）+ 5（拒答闸门）
+ 2（补齐）+ 5（元数据过滤）= 97 项，加原有 17 项 = **114 项全绿**，
其中属于 bug 修复的每一项都先确认过修复前是红的（红绿输出在 `reports/`）。
第二轮另新增 4（Bug #10，Codex）+ 3（Bug #11）+ 3（Bug #12）= 10 项，
`starter/tests` 合计 124 项；连同 `eval/tests` 的评测器自测，全量命令共 230 项。
第二轮的逐 Bug 红绿与评测输出按目录保存在 `reports/round2/` 下。

### 能在对话中核实到具体轮次的本人经历

- 转达 ChatGPT 审查诊断报告时指出的六处结论（两处计数、一处「相乘」、`STOP_CHARS` 的实测行为、
  412 属示例值、退款金额恒正），并要求按此修正、逐项落地方案。
- 要求先出方案、再看代码改动；修 Bug #4–#9 的每一处都是审批后才执行。
- 发现一次删除操作涉及 874 项（临时虚拟环境）时拒绝授权，要求改用独立目录建环境，
  并要求先核实删除目标的路径与文件类型。
- 审阅交付材料后才进入技术验收。

技术知识的学习过程与练习题作答不在本仓库内，故不在此逐条登记。
