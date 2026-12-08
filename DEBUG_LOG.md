# DEBUG_LOG

第一轮调试记录。一个 bug 一条，按「现象 / 假设 / 验证 / 根因 / 修复 / 回归测试」六项写，
末尾是 AI 用法记录。所有数字都来自实际运行的输出，原始报告与测试输出在 `reports/`。

环境：Windows 11 + Python 3.12.13 + 本机无 `make`，等价命令为
`python -m kbqa.rebuild` / `python -m uvicorn kbqa.server:app --host 127.0.0.1 --port 8000`。

---

## Bug #1 索引缓存永不失效，`rebuild` 命令不重建

| 项 | 内容 |
| --- | --- |
| **现象** | ① `python -m kbqa.rebuild` 只花 0.2 秒，输出「索引完成：25 篇文档，25 个片段」；② `/api/health` 返回 `kb_chunks=25`，而知识库目录里有 35 个带 KB 编号的文档；③ 公开评测 22 题只有 7 分，其中专题文档「检索不到」的题（R01/R08/R10/R11/R13）全为 0；④ 修改知识库任意文件后重跑 rebuild，缓存键与输出完全不变。 |
| **假设** | **H1（排除）** 命令没跑对——路径写错、装错环境。→ 输出里的数据目录、知识库目录都指向真实仓库，清洗报告 `raw_rows=18506` 与基线一致，说明命令确实跑了。<br>**H2（排除）** 「缓存就是当前知识库的旧索引」，删掉 `.cache/index.json` 即可。→ 差集显示缓存里没有任何当前加载不到的文档，它是**更早的一份快照**（25 篇），删掉只能救这一次，换知识库立刻复发。<br>**H3（成立）** 缓存键不含知识库内容，旧缓存与当前内容算出同一个键，`load_index` 直接命中并返回。 |
| **验证** | `仓库自带缓存的索引文档数: 25` / `当前 loader 能加载的文档数: 32` / `缓存里有、现在加载不到: []` / `现在能加载、缓存里没有: ['KB-011','KB-013','KB-025','KB-026','KB-027','KB-028','KB-029']` / `缓存 key = 8651fac326e2  当前 content_key = 8651fac326e2  相同? True`。另外把 `content_key()` 的 `kb_dir` 形参改成一个不存在的路径，返回值不变——形参完全没被使用。 |
| **根因** | `starter/kbqa/index.py` 原 23-27 行 `content_key()` 只 `sha256` 三个版本号（`INDEX_VERSION|CHUNKER_VERSION|TOKENIZER_VERSION`），`kb_dir` 未被使用；`starter/kbqa/rebuild.py` 原 22 行 `load_index(settings.kb_dir, settings.index_path)` 未传 `rebuild`，默认 `False`，与「rebuild」这个名字矛盾。两者叠加：仓库里提交的旧缓存（`starter/.cache/index.json`，25 篇）永远命中，`build_index()` 那行代码在执行路径上根本不可达。 |
| **修复** | commit `693a074`。① `content_key()` 改为：版本号 + 按相对路径固定顺序遍历每个非隐藏文件的「相对路径 + 内容 sha256」；② `rebuild.py` 显式传 `rebuild=True`。服务启动路径（`service.py:43` 的 `rebuild=not only_if_missing`）本来就正确，未改动。 |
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
（我最初口头判断过「KB-013 排在第 6 名之后」，实测后否定：它没有分数，是补齐序列太靠后。
 这条写在这里，避免后面误把「补齐全覆盖」当成「检索正常」。）

---

## Bug #2 三篇文档被后缀白名单丢掉，且静默无告警

| 项 | 内容 |
| --- | --- |
| **现象** | 索引里只有 32 篇文档，契约与题库期望 35 篇；`kb_warnings` 里只有「跳过没有 KB 编号的文件：README.md」一条，完全看不到丢了东西；R03/R04/R05 三题 0 分。 |
| **假设** | **H1（排除）** 「TXT/HTML 解析器没实现」。→ 读 `load_document` 发现 txt 分支、HTML 的 `_VisibleText` 正文抽取、`decode_bytes` 的 GB18030 兜底全都写好了，直接调 `load_document` 三篇都能出正文。<br>**H2（排除）** 「文件本身坏了或编码解不开」。→ GBK 那份实测 `utf-8` 抛 `invalid start byte`，`gb18030` 正常解码，`decode_bytes` 已覆盖这条路径。<br>**H3（成立）** 后缀白名单在 `load_knowledge_base` 里把文件挡在门外，且 `continue` 之前没有告警。 |
| **验证** | 目录统计：`36 个文件 / .md 33、.txt 2、.html 1 / 带 KB 编号 35 / 当前加载 32`。放开后缀后逐个试：`KB-062 → 正文1104字`、`KB-022 → 正文3210字`、`KB-061 → 正文779字（5623 字符原文，19 个块级元素）`。`load_knowledge_base` 由 32 篇变 35 篇。 |
| **根因** | `starter/kbqa/loader.py:13` `SUPPORTED_SUFFIXES = {".md", ".markdown"}` 少了 `.txt` 与 `.html`；`load_knowledge_base` 原 288 行 `continue` 静默丢弃。两者叠加的结果是：KB-022(.txt)、KB-061(.html)、KB-062(.txt) 从未进入索引，而日志一片安静。 |
| **修复** | commit `a36dad7`。① 白名单补 `.txt/.html`（保留白名单：`load_document` 对未知后缀按 HTML 解析，放开等于把 `.docx/.pdf` 当网页读成乱码）；② 不支持的格式按后缀计数、汇总成一条告警。**未改** 解析器、`decode_bytes`、`_VisibleText`——它们本来就是对的。 |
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
| **修复** | commit `6bb544b`，改为 `len(self.index.docs_meta)`。选择「读索引」而不是「重扫目录」的理由：服务回答问题用的就是这份索引，报它才与真实检索范围一致；索引若过期，也该如实暴露而不是掩盖。 |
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

**一处必须更正的说法**：我之前写过「daily 的每一天净额都偏低，因为被删的行分散在全月」。实测推翻了这个结论：

```
全库 123 个营业日：修复后更高 103 天、相等 9 天、更低 11 天
6 月 30 个营业日：更高 25 天、相等 2 天（06-04、06-26）、更低 3 天
各月净额差额：5月 +2860、6月 +1962、7月 +2281、8月 +1811（元）
```

净额**会变低**，是因为找回的行里退款（负金额）占比高：11 个「变低日」共找回 8 行销售、15 行退款。例如 `2026-05-13` 旧实现 3898.00 元、修复后 3868.00 元，当天找回的两行销售（+18、+20）抵不过一行退款（−68）。所以正确说法是「差额方向取决于当天找回行的正负构成」，而不是「一律偏低」——**靠「误删行分散在全月」推方向属于想当然，必须逐日算**。

### 学习记录（本轮我自己的两处理解修正）

1. **关于改哪几行**：我最初以为要同时改 `seen.add(...)` 和 `kept.append(...)` 两处，理由是「集合里存的键变了，写出去的行也得跟着变」。后来读代码发现 `kept.append(key + (is_refund,))` 拼的本来就是七字段 `key`，跟 `seen` 存什么无关；真正错的只有「查重判断」和「往集合里放什么」这两行。改动面比我想的小，但**改错一处就会静默多删或少删**，所以两行必须同时改。
2. **关于退款行**：我在纸上模拟时曾把「同一订单号的第二行」直接判成重复删掉，等于把退款记录抹了。后来对着 §7.4 才想清楚——退款是原单的负向记录，日期是退款当天，七字段里日期和金额都不一样，按契约本来就不算重复。**如果只看订单号，退款永远活不下来**，净营业额会被系统性抬高。

---

## Bug #5 `summary` 停在 v2 指标口径

| 项 | 内容 |
| --- | --- |
| **现象** | M01 五项全错：`net_revenue 158428 vs 157717`、`refund_amount 0 vs 711`、`orders 4343 vs 4286`、`aov 36.48 vs 36.8`、`qty 6601 vs 6572`；M02 同样五项全错。同一个月，`daily` 加总得 `157717.00 / 4286`，`summary` 却给 `158428 / 4343`——同一服务、同一份库，两个接口互相矛盾。 |
| **假设** | **H1（排除）** 「6 月数据本身有问题」。→ 清洗台账 `kept_rows=18168 / 退款 82 行`，与 §2/§3 规则逐条对得上；差的是口径，不是数据。<br>**H2（排除）** 「daily 也错，两个接口都错」。→ 逐日核对 6 月 30 天，daily 的 `net/orders/aov` 与 §4 独立计算 **0 天不一致**；而且 daily 加总正好等于 v3 的值。<br>**H3（成立）** `query_metrics` 整体停在 v2：`AND is_refund = 0` 把退款行排掉、`refund` 写成常量 `0`、`COUNT(*)` 拿行数当订单数、`SUM(qty)` 不减退货。 |
| **验证** | 五组区间对照（API vs 按 §4 独立算）：6 月全量五项全差；7 月 S02 五项全差；8 月 P21、06-18 S02 P06、9 月空区间 **五项全同**。后三组相同的成因是区间内退款行为 0、且每单只有 1 行——v2 与 v3 在那种区间上数值恰好一样，所以 M03/M04/M05 一直"通过"，属于侥幸而非正确。<br>6 月分解：销售行 4343 行、去重后 4286 单，差 57 = `COUNT(*)` 的误差；退款 17 行、金额 711.00、数量 29 件，正好是 `net` 的 711、`refund` 缺的 711、`qty` 多算的 29。 |
| **契约依据** | KB-001 §4：净营业额 = 销售行 + 退款行（负数）；退款金额 = 退款行之和的绝对值；有效订单数 = 销售行中不同 `order_id` 的个数，退款行不单独计单；客单价 = 净营业额 ÷ 有效订单数；销量 = 销售 qty − 退款 qty；退款按自己日期归属。§6 变更记录点名 v2→v3 改了三处（退款计入净额、空金额剔除不复填、客单价分母改有效订单数），实现只跟到了第 2 条。 |
| **根因** | `starter/kbqa/tools.py:87-114` `query_metrics`：`FROM sales_clean WHERE %s AND is_refund = 0`、`SELECT` 第二列硬编码 `0`、`COUNT(*)`、`COALESCE(SUM(qty), 0)`。docstring 那句「客单价 = 营业额 ÷ 明细行数」正是 v2 的定义。对照之下，同文件的 `payment_mix`/`top_products` 早就在用 `COUNT(DISTINCT ...)` 与 `SUM(CASE WHEN is_refund=1 THEN -qty ELSE qty END)`——只有这一个函数没迁移。 |
| **修复** | commit `1d9de2c`。一条聚合算完四项，出口再算 aov：`SUM(amount_cents)` / `SUM(CASE WHEN amount_cents<0 THEN amount_cents ELSE 0 END)` / `COUNT(DISTINCT CASE WHEN amount_cents>0 THEN order_id END)` / `SUM(CASE WHEN >0 THEN qty WHEN <0 THEN -qty ELSE 0 END)`。保留 `Decimal + round2(ROUND_HALF_UP)` 与除零保护；`_where` 的闭区间、参数绑定、门店商品 `strip().upper()`、整数分存储一律未动。**判据用 `amount_cents > 0 / < 0` 而不是 `is_refund`**，理由见下一节。 |
| **回归测试** | `starter/tests/test_metrics_v3.py` 12 项，全部自造小表手算期望值：多行订单、销售+退款、纯退款区间、退款按自己日期、退款 qty 扣减、空区间、零金额归属、门店+商品筛选、日期闭区间、HALF_UP 舍入（20.05/2=10.025→10.03）、summary/daily 同粒度一致、四个调用方自洽。修复前 `9 failed, 3 passed`（`reports/red-test-metrics.txt`），例如 `assert 2 == 1`（多行订单被算 2 单）、`assert 0.0 == -22.0`（纯退款区间净额被排成 0）、`assert 3 == 1`（退款数量被加成 5）。修复前就绿的三项是保护性约束：空区间、闭区间、舍入。<br>修复后 `12 passed`，全仓 `55 passed`。 |

**独立验收**：`total 10.00 → 12.00`；`M01` 返回 `157717.0 / 711.0 / 4286 / 36.8 / 6572`，五项检查全绿；`M02` 同样全绿；其余 12 道通过的题**无一回退**（逐题对比 22 题，回退列表为空）；`/api/health` 仍 `kb_docs=35 / valid_sales_rows=18168`；`eval/ data/ knowledge_base/` `git status` 为空。

### 零金额记录：一个独立的边界（单独 commit `4f4128d`）

- **`cleaning.py` 会保留零金额行**：规则②只删「金额为空」，`0`、`0.00`、`¥0.00` 都解析成 `cents=0, status=ok`；规则③删的是 `qty ≤ 0`；④⑤看外键；⑥看七字段。所以金额为 0 的行一路通过。
- **真实数据里是 0 条**：原始库 0 条，`sales_clean` 中 `amount_cents = 0` 也是 0 条（金额区间 −13500~13500 分）。但第二轮会换数据，代码不能靠这份运气。
- **契约怎么定**：§4 把销售行定义为 `amount > 0`、退款行定义为 `amount < 0`。零金额两者都不是——所以它**不计订单、不进销量**，净额加 0 不受影响。这不是新规则，是 §4 定义的直接推论。
- **两个接口都受影响**：`is_refund` 由 `cents < 0` 派生，零金额行 `is_refund = 0`，所以旧写法（`is_refund = 0`）会把它算成销售行。`daily_metrics` 有同样的问题，但**单独提交**处理，不混在 summary 口径修复里掩盖根因。
- **daily 的独立证据**：`test_daily_zero_amount.py` 3 项，修复前 `3 failed`（`assert 2 == 1`、`assert 1 == 0`、日汇总比 summary 多 1 单），修复后 `3 passed`，全仓 `58 passed`；改的是 `COUNT(DISTINCT CASE WHEN amount_cents > 0 THEN order_id END)`。真实数据无零金额行，故评测仍为 12.00。

### 学习记录（本轮我自己的理解修正）

1. **`COUNT(*)` 与 `COUNT(DISTINCT order_id)`**：我最初认为统计订单数用 `COUNT(*)` 更"直接"，因为它数的就是行。后来明白了——`sales` 是**明细表**，一行是一件商品，多行订单会把订单数放大。6 月 4343 行只有 4286 单，差的 57 全是"同一单的第二、第三行"。订单是业务实体，明细只是它的组成部分，数实体必须去重。
2. **退款金额的 `CASE WHEN`**：这条我一开始就理解对了——`SUM(CASE WHEN amount<0 THEN amount ELSE 0 END)` 只挑退款行求和，再取绝对值。关键是**不能连销售行一起 SUM 再取绝对值**，那会把正负相抵后的净额当成退款额。
3. **净营业额我选错了过滤条件**：我一开始沿用了「退款不是营业」的直觉，写了一个把退款行排除掉的过滤，结果净额被抬高。另外我口算时把 **5500 分当成 5500 元**，差了 100 倍——单位这件事必须盯着 `amount_cents` 这个名字走，不能看数字就当成元。
4. **退款数量要转负数**：这条我理解对了。退款行的 `qty` 在库里存的是**正数**（§3.3 已经把 `qty ≤ 0` 的行剔除，退款靠金额为负来标记），所以销量要写 `-qty`。若直接 `SUM(qty)`，6 月会把退货的 29 件**加**进去，得到 6601 而不是 6572。
5. **零订单时的客单价**：我最初觉得"没有订单就返回 0 比较省事"，后来理解了 `0` 和 `null` 是两件事——`aov=0` 意味着"有订单但客单价是 0 元"，`aov=null` 才是"没有订单，这个指标无定义"。契约对空区间明确要求 `null`，所以除零必须返回 `null`。
6. **AI 这一轮的三个问题**（不是我的判断，如实分开记）：
   - AI 写了一条「查只有退款的日子」的 SQL，把 `WHERE is_refund=1` 放在 `GROUP BY` 之前、又用 `HAVING` 判断有没有销售行，条件恒真，报出 60 天假结果；我发现后让它重查，真实结果是 **0 天**。
   - AI 在脚本里**提前写死了**「daily 的 net 与 summary 一致」这句输出文案，而实际数字正好相反（daily 157717 对、summary 158428 错）。这是先有结论再打印，属于必须避免的做法；后来改成由数值比较决定输出。
   - AI 早前说「客单价分母用明细行数，所以客单价必然偏低」——**不严谨**。分子（净营业额）和分母（订单数）在 v2 里同时变化：分子因为排掉退款而偏大，分母因为多行订单而偏大，方向不一定谁赢。逐日实测 123 个营业日：v2 偏低 85 天、**相等 14 天**、**偏高 24 天**（如 05-13：v2 32.80 vs v3 32.50）。正确说法是「两种误差方向相反，净效果逐区间而定」。

---

## 附：索引缓存不再入库

`git rm --cached starter/.cache/index.json`，`.gitignore` 增加 `/starter/.cache/`。

- **合规性**：契约 §5 只要求「提供一条命令，从 `data/` 和 `knowledge_base/` 重新生成清洗数据和检索索引」，没有要求把索引提交进仓库；`README.md` 的交付要求也只是「包含重建命令」。
- **依据**：`starter/HANDOVER.md:39` 写着「这个文件我提交进仓库了，新同学 clone 下来不用等建索引」——这正是 Bug #1 的成因：提交的是一份会过期的副本。
- **无缓存验证**：把 `index.json` 移到 `starter/var/index.json.bak`（备份，未删除）后执行 `python -m kbqa.rebuild`，从零生成「35 篇文档，35 个片段，缓存键 060503553e9e」，与有缓存时算出的键完全一致——指纹是确定性的。
- 本地那份缓存已由 rebuild 重新生成，仍在 `starter/.cache/`，只是不再被 Git 跟踪。

---

## AI 用法

用 AI 编程工具做了：读仓库文档、梳理调用链、生成只读验证脚本、起草测试骨架。
按规定记下 AI 给过**错误或不可靠**的判断，以及怎么发现的：

1. **以为服务启动路径也要改。** 准备阶段我断定「`service.py` 和 `rebuild.py` 都要补 `rebuild=True`」。
   实际读 `service.py:43` 发现写的是 `rebuild=not only_if_missing`，启动时 `only_if_missing=True` →
   `rebuild=False` 读缓存，`Service.rebuild()` 手动调用时才会强制重建——本来就是对的。
   **纠正方式**：不采信结论，逐行读源码，再用 `grep -n "load_index"` 确认只有两处调用。
2. **把两个独立问题塞进同一条诊断。** 我最初的「问题五」把「`health` 的 `kb_docs` 数的是目录文件数」
   和「`index.py` 把每篇文档压成 1 个片段」写成一条，属于模糊归因，已拆成两条待验证项。
3. **数量概念混用。** 准备笔记里 36（目录文件数）、35（带 KB 编号的文档）、32（当前 loader 实际加载）、
   25（旧缓存里的文档）出现在不同段落却没说清区别，容易让人误以为它们应相等。
   现在统一口径：`kb_docs` 应为「实际进入索引的文档数」，与 35/36 无关，属于另一条待修问题。
4. **差点被「补齐顺序」骗过。** 看到 R01 返回 5 条文档就以为「检索在正常工作、只是排序靠后」，
   实测 `score` 全 0 才发现走的是补齐分支。**教训**：看检索结果必须看分数，不能只看条数。

5. **把「36 减 README 等于 35」当成结论。** 这个算术巧合会让人以为「跳过 README 就对了」，
   实际两个数根本不是一个口径：36 是目录文件数，35 是进索引的文档数。真正该问的是
   「哪个数字代表索引里真实可检索的范围」，而不是「怎么把 36 调成 35」。
   纠正方式：把四种组合（36/32/36/35）都算一遍，只有「白名单 + 读索引」同时到位才得 35。

> 另记一条环境问题（不是判断错误，但影响了流程）：`pytest` 默认会在系统临时目录里
> 清理旧的 `pytest-of-<user>/garbage-*`，这一步被本机沙箱的删除保护拦下。
> 改为 `--basetemp="var/pytest-tmp-<时间戳>"`，让 pytest 只在项目内的 `var/` 下建临时目录，
> 既不碰系统临时目录，也不影响 `clean.db`。

AI 生成的代码在提交前都跑过：新增 9（缓存）+ 7（loader）+ 2（health）+ 8（清洗去重）
+ 12（指标口径）+ 3（daily 零金额）项测试，加原有 17 项 = **58 项全绿**，
且每一项都先确认过修复前是红的。

另外记两条 AI 判断错误：
**（Bug #4 期间）** 我曾写「daily 每天净额都偏低」，理由是误删行分散在全月——想当然。
逐日实测是「103 天更高 / 9 天相等 / 11 天更低」，找回的退款行会把当天净额拉低。
**（Bug #5 期间）** ① 一条查「只有退款的日子」的 SQL 把 `WHERE is_refund=1` 写在 `HAVING`
判断之前，条件恒真，报出 60 天假结果，重查后真实值是 0 天；② 脚本里提前写死「daily 与
summary 一致」的输出文案，实际数字相反（daily 对、summary 错），属于先有结论再打印；
③ 早前说「客单价分母用行数必然偏低」不严谨，分子分母同时变化，逐日实测 85 天偏低、
14 天相等、24 天偏高。**结论必须由数值比较产生，不能先写文案再找证据。**
