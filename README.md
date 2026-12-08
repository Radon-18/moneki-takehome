# Moneki.ai 实操任务：经营看板 + 文档问答服务

数字走 SQLite，规定走本地知识库文档。检索、指标、清洗三层只用 Python 标准库，
HTTP 层是 FastAPI + Uvicorn（`starter/kbqa/server.py`），调大模型时才用到 `httpx`（`starter/kbqa/llm.py`）。
本仓库是在前同事留下的 `starter/` 上做的修复，**公开评测 22 题全部通过（22.00 / 22.00）**，
测试 114 项全绿。

原始任务书见 [`docs/ASSIGNMENT.md`](docs/ASSIGNMENT.md)，API 契约见 [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md)。

---

## 快速开始

需要 Python 3.12。以下命令都在仓库根目录执行；路径是 POSIX 写法，Windows 下换成 `\`，
注释里给了对应的 Windows 路径。

```bash
# 1. 装依赖
cd starter
python3.12 -m venv .venv                            # Windows: python -m venv .venv
.venv/bin/pip install -r requirements.txt           # Windows: .venv\Scripts\pip.exe install -r requirements.txt

# 2. 从 ../data 与 ../knowledge_base 重建清洗表和检索索引（一条命令搞定）
.venv/bin/python -m kbqa.rebuild                    # Windows: .venv\Scripts\python.exe -m kbqa.rebuild

# 3. 起服务
.venv/bin/python -m uvicorn kbqa.server:app --host 127.0.0.1 --port 8000

# 4. 另开一个终端跑评测（用同一个 venv 的解释器：评测脚本要 import httpx）
starter/.venv/bin/python eval/run_eval.py --base-url http://127.0.0.1:8000 \
    --questions eval/public_questions.jsonl
# Windows: starter\.venv\Scripts\python.exe eval\run_eval.py --base-url http://127.0.0.1:8000 --questions eval\public_questions.jsonl
```

装了 `make` 的话，`.venv` 建好后 `make rebuild` / `make run` / `make test` 是等价写法。

**重建是可选但推荐的**：`load_index` 发现缓存不存在、或缓存键与当前知识库对不上时，会自己重建；
服务首次启动也会自动生成 `var/clean.db`。想换一份数据或知识库，用环境变量指过去再 rebuild 即可：

```bash
DATA_DIR=/path/to/data KB_DIR=/path/to/kb .venv/bin/python -m kbqa.rebuild
```

其他环境变量：`VAR_DIR`（清洗库与临时目录）、`TODAY`（默认 `2026-09-01`，契约规定的“今天”）、
`LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`（不配就是 mock 模式，本任务不需要大模型）。

## 测试

```bash
cd starter
.venv/bin/python -m pytest tests -q
# 114 passed
```

> 本机沙箱会拦截 pytest 对系统临时目录的清理，需要时加 `--basetemp="var/pytest-tmp-<时间戳>"`。
> 这不影响 CI 或普通环境。

## 修了什么

七处缺陷，一处一个 commit，`DEBUG_LOG.md` 里有每一处的现象 / 假设 / 验证 / 根因 / 修复 / 回归证据。

| # | 问题 | 位置 | commit |
|---|---|---|---|
| 1 | 索引缓存键不含知识库内容，仓库里的旧缓存永远命中 | `index.py` `content_key()` | `693a074` |
| 2 | 加载器只认 `.md`，`.txt` / `.html` 文档被静默丢弃 | `loader.py` | `a36dad7` |
| 3 | `health.kb_docs` 数的是目录文件数 | `service.py` | `6bb544b` |
| 4 | 清洗去重只比 `order_id`，一单多行与退款行被误删 | `cleaning.py` | `e48d42f` |
| 5 | 指标口径停在 v2（退款不进净额、订单数按行数算） | `tools.py` | `1d9de2c` / `4f4128d` |
| 6 | 分词只按空白切，中文整句成了一个词，BM25 分数恒为 0 | `tokenizer.py` | `2cf01cb` |
| 7 | 建索引按 `doc_id` 去重，186 个切块只剩 35 个 | `index.py` `build_index()` | `f6d4594` |

另外三处是修复过程中暴露出来、独立处理的：

| # | 问题 | commit |
|---|---|---|
| 8 | 拒答闸门偏松，知识库里没有的事被硬答 | `0887077` |
| 9 | 补齐阶段把同一篇文档重复塞进 top-k | `9cd9047` |
| — | 测试夹具全局替换 `Retriever.search` 导致红绿不可信 | `7ee1c47` |

## 几个关键设计

**分词**（`tokenizer.py`）：连续汉字切重叠二元组（`净营业额` → `净营/营业/业额`），
单字保留，连续字母数字整串保留（`s04`、`618` 不能拆）。索引端与查询端共用同一个函数，
口径不可能分叉。`TOKENIZER_VERSION` 变了会通过缓存键让旧索引自动失效。

**切块与缓存**（`index.py`）：每篇文档的全部片段都进索引；「一篇文档在 top-k 里只占一格」
是检索层 `MAX_CHUNKS_PER_DOC` 的职责，不在建索引时删内容。缓存键 = 三个算法版本号 +
知识库每个文件的相对路径与内容 sha256，**算法语义变了要显式抬版本号**（`INDEX_VERSION`）。

**检索**（`retriever.py`）：BM25（`k1=1.5, b=0.75`）+ 别名词典扩展 + 文档级先验 + 元数据乘子
（年份、生效日期、门店、时间窗、估算文档降权）。已废止版本默认排除，问「旧口径」时才取回。
top-k 挑选时一篇一格；不足时按「有分且未出现过的文档 → 0 分且未出现过的文档 → 剩余片段」
三段补齐，保证恰好 `top_k` 条且按分数不增排序。

**拒答**（`answerer.py`）：词表覆盖率 `< 0.25` 直接拒；覆盖率 `< 0.55` 且检索最高分 `< 12`
也拒；两者只要有一项站得住就作答。阈值是按真实语料的 15 道有答案题 + 12 道库外问题标定的，
不针对具体题目。

## 目录

```
data/                 POS 导出（只读，未改动）
knowledge_base/       公司文档（只读，未改动）
eval/                 公开题库与评测脚本（只读，未改动）
docs/                 API 契约、原始任务书
starter/kbqa/         服务实现
starter/tests/        测试（114 项）
reports/              每次修复的评测报告与红绿测试输出
DEBUG_LOG.md          逐个问题的调试记录
```

## 已知限制与剩余风险

- **拒答阈值依赖分数绝对量纲。** BM25 的 IDF 里带片段总数 `N`，换一份知识库（片段数变化）
  之后 `RETRIEVAL_SOFT_GATE = 12.0` 的含义会漂移。第二轮换数据时应重新标定，而不是照抄。
- **中文分词是纯二元组，没有词典。** 词表会膨胀（358 → 1698），靠 IDF 压噪声；
  长专有名词（超过 4 字）只能靠片段重合间接匹配，可能出现「沾边但不精确」的召回。
- **跨语言靠别名词典。** 中文问句命中英文文档（如「三文鱼断供」对 `salmon` 邮件）
  依赖知识库里登记的商品别名；没登记的别名无法桥接。
- **补齐只是凑数。** 真实命中不足 `top_k` 时补上的片段 `score = 0`、标 `padded=True`，
  问答链路不会拿它们作答，但 `/api/retrieve` 会返回（契约 §4 要求恰好 `top_k` 条）。
- `starter/var/index.json`、`starter/var/index.json.bak` 是历史遗留文件，服务不读它们
  （真实缓存路径是 `starter/.cache/index.json`）。交付前已移出仓库另行备份，运行时不需要这两个文件。
