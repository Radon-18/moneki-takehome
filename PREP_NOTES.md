# 准备工作记录（辅助素材，不是正式交付物）

生成时间：2026-12-07 23:2x。正式计时从 **2026-12-08 10:00** 开始，截止时间以对方消息为准。
本文件只记录「环境准备 + 只读排查」，**没有修改任何 starter 源码**，也没有碰 `eval/`、`data/`、`knowledge_base/`。
正式的 `README.md`、`DEBUG_LOG.md`、`LEARNING.md` 需要自己用自己的话写。

## 1. 环境与运行方式

- 工作目录：`D:/workbuddy项目/2026-12-07-12-09-35/moneki-takehome`
- Python 3.12.13：`C:/Users/k/AppData/Roaming/uv/python/cpython-3.12.13-windows-x86_64-none/python.exe`
- 虚拟环境 `starter/.venv` 已建好，依赖已装（fastapi / uvicorn / httpx / pytest）
- 本机 **没有 make**，等价命令（在 `starter/` 目录下执行）：

```bash
.venv/Scripts/python.exe -m kbqa.rebuild                                   # 重建
.venv/Scripts/python.exe -m uvicorn kbqa.server:app --host 127.0.0.1 --port 8000   # 起服务
.venv/Scripts/python.exe -m pytest tests -q                                # 自带测试
```

- 评测（在仓库根目录执行，注意用 `127.0.0.1`，服务只绑 IPv4）：

```bash
python eval/run_eval.py --base-url http://127.0.0.1:8000 --questions eval/public_questions.jsonl
```

- 评测方按你的 README 在干净环境里跑，所以 README 里必须写清楚**重建命令**（`make rebuild` 或等价命令）。

## 2. Git 状态

- 已去掉原仓库的 `.git`，重新 `git init`，初始提交 `7a383a9`（85 个文件，原样导入作业包）
- 本文件与 `reports/` 为第二次提交
- 硬性要求「按过程分次提交」：之后每修一处就一个 commit，只有一个提交的仓库不看

## 3. 基线（修复前）

- 总分 **7.00 / 22.00（31.8%）**
- 分类：metrics 2/6、retrieval 5/15、health 0/1
- 通过的题：M04、M05、R06、R07、R09、R12、R14
- 原始报告：`reports/baseline-report.md`、`reports/baseline-report.json`（DEBUG_LOG 里「修复前确实是红的」证据）
- 自带测试 `17 passed`，但全是冒烟测试：只查 200 和字段存在，从不校验数值，所以全绿也发现不了这些 bug

## 4. 只读诊断（未改代码，均已用实验验证）

### 问题 1 · 清洗去重按错键

`starter/kbqa/cleaning.py:142-146` 用 `order_id` 单独判断重复，把「同一订单点了不同商品」的合法多行删掉。
KB-001 §3.6 / §7.3 要求按**七个规范化字段完全一致**才算重复。
实验：按七字段去重 → **18168 行**（题库 N01 期望值），当前 17839，误删 329 行。

### 问题 2 · 指标用的是被取代的 v2 口径

`starter/kbqa/tools.py:87-114` `query_metrics`：排掉退款行、`refund_amount` 恒为 0、`orders=COUNT(*)`（明细行数）、`qty` 不减退款。
KB-001 v3：净营业额含退款负数、`orders` = 销售行中不同 `order_id` 数、`qty` = 销售 qty − 退款 qty、`aov` = 净营业额 ÷ 有效订单数。
实验：按 v3 重算 M01 → `net_revenue 157717.0 / refund_amount 711.0 / orders 4286 / aov 36.8 / qty 6572`，与题库逐字段吻合。

### 问题 3 · 索引缓存永远命中（最隐蔽）

`starter/kbqa/index.py:23-27` `content_key()` 只哈希三个版本字符串，**完全不看知识库内容**；
仓库里提交的 `starter/.cache/index.json` 是只有 25 篇文档的旧快照，且它的 key 与当前 `content_key` 完全相同
→ `make rebuild` 直接读旧缓存，换数据 / 换知识库后索引纹丝不动。契约 §5 明确要求「索引必须能感知知识库的变化」。
实验：缓存 key `8651fac326e2` == 当前 `content_key`；绕过缓存直接 `build_index` 得到 32 篇 / 32 片段。

### 问题 4 · loader 丢掉 .txt / .html

`starter/kbqa/loader.py:13` `SUPPORTED_SUFFIXES` 只有 `.md` / `.markdown`，而知识库里有 2 个 `.txt`（KB-022、KB-062）和 1 个 `.html`（KB-061）。
R03 / R04 / R05 期望的正是这三篇，必然搜不到。
实验：放开三种后缀 → **35 篇**（题库 N01 期望 35）。
`HANDOVER.md` 里「md、txt、html 三种格式都支持，当时专门试过」是错的。

### 问题 5 · health 的 kb_docs 数错 + 切块被压平

`starter/kbqa/service.py:70` 用 `kb_dir.rglob` 数目录里所有文件（36，含没有编号的 README.md），
契约要求「实际进入索引的文档数，不是目录里的文件数」。
另外 `starter/kbqa/index.py:161` `{chunk.doc_id: chunk for ...}` 把每篇文档压成 1 个片段，检索粒度太粗。

> 交接文档里「检索命中率 95%」「三种格式都支持」「月底差一点是四舍五入」三句都与事实不符。
> README 最后一句「不要默认任何人说的都是对的，包括前同事的交接文档」说的就是这里。

## 5. 建议的动作顺序（**等你确认后再改代码**）

1. 先修问题 3（缓存键），否则后面所有检索改动都会被旧缓存吃掉，分数纹丝不动 —— 这正是 README 说的「问题会互相遮挡」。
2. 修问题 4（后缀），跑 `--only retrieval`，重点看 R03 / R04 / R05。
3. 修问题 1（去重），跑 `--only health`，确认 `valid_sales_rows` 变成 18168。
4. 修问题 2（v3 口径），跑 `--only metrics`，逐题对 5 个字段。
5. 修问题 5（health 计数、切块），再跑全量评测。
6. 每修一处：**先写一个在修复前会跑红的回归测试 → 留证据 → commit → 在 DEBUG_LOG.md 记一条**（六列格式 + 末尾「AI 用法」）。
7. 自测换数据：把 `data/`、`knowledge_base/` **复制一份到别处**改动后执行重建命令，确认服务照常工作；不要动原目录。
8. 把根目录 `README.md` 改成交付版（跑起来步骤 + 重建命令），截止前 push，并把仓库链接发给对方。

## 6. 还需要你本人做的

- 在 GitHub 新建 public 仓库并加 remote（我没有你的账号授权，也没有替你创建外部仓库）
- 确认是否同意改写根目录 `README.md`（目前还是题目说明原文）
- 正式计时从 12/8 10:00 开始，在此之前不要提交解答代码；本文件与基线报告只是准备材料
