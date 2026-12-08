# 评测报告

- 服务地址：`http://127.0.0.1:8000`
- 题库：`D:\workbuddy项目\2026-12-07-12-09-35\moneki-takehome\eval\public_questions.jsonl`
- 生成时间：2026-12-08 11:42:29
- 知识库：载入 35 份文档（用于 quote 逐字校验）

## 总分

**20.00 / 22.00（90.9%）**，20 题全绿 / 共 22 题。

每题耗时：中位数 0.01 秒，最大 0.03 秒，合计 0.3 秒。

## 分类别

| 类别 | 得分 | 满分 | 比例 | 全绿题数 |
|---|---|---|---|---|
| 指标接口（`metrics`） | 6.00 | 6.00 | 100.0% | 6 / 6 |
| 检索质量（`retrieval`） | 13.00 | 15.00 | 86.7% | 13 / 15 |
| 健康检查（`health`） | 1.00 | 1.00 | 100.0% | 1 / 1 |

## `/api/health` 快照

```json
{
  "status": "ok",
  "llm_mode": "mock",
  "kb_docs": 35,
  "kb_chunks": 35,
  "valid_sales_rows": 18168,
  "today": "2026-09-01",
  "data_period": {
    "start": "2026-05-01",
    "end": "2026-08-31"
  },
  "cleaning_report": {
    "raw_rows": 18506,
    "removed": {
      "1_unparseable_date": 8,
      "2_empty_amount": 150,
      "3_qty_le_zero": 30,
      "4_store_not_in_stores": 10,
      "5_product_not_in_products": 40,
      "6_duplicate_row": 100,
      "note_unparseable_amount": 0
    },
    "kept_rows": 18168,
    "kept_sales_rows": 18086,
    "kept_refund_rows": 82
  },
  "index_key": "439f485d1fb0",
  "kb_warnings": [
    "跳过没有 KB 编号的文件：README.md"
  ]
}
```

## 没通过的题（2 道）

### R03（retrieval，0.00 / 1.00 分）

- 第 1 轮（未通过）：Super Souper 周五晚上营业到几点
  - 回答：["KB-030", "KB-053", "KB-034", "KB-027", "KB-052"]
  - ❌ `gold_all`：top-5 里缺少 KB-062
    - 期望：["KB-062"]
    - 实际：["KB-030", "KB-053", "KB-034", "KB-027", "KB-052"]

### R10（retrieval，0.00 / 1.00 分）

- 第 1 轮（未通过）：S04 为什么不卖吞拿鱼三明治了
  - 回答：["KB-033", "KB-040", "KB-025", "KB-060", "KB-001"]
  - ❌ `gold_all`：top-5 里缺少 KB-029
    - 期望：["KB-029"]
    - 实际：["KB-033", "KB-040", "KB-025", "KB-060", "KB-001"]

## 全部题目

| 题号 | 类别 | 得分 | 满分 | 耗时（秒） |
|---|---|---|---|---|
| M01 | metrics | 1.00 | 1.00 | 0.02 |
| M02 | metrics | 1.00 | 1.00 | 0.00 |
| M03 | metrics | 1.00 | 1.00 | 0.00 |
| M04 | metrics | 1.00 | 1.00 | 0.00 |
| M05 | metrics | 1.00 | 1.00 | 0.00 |
| M06 | metrics | 1.00 | 1.00 | 0.03 |
| R01 | retrieval | 1.00 | 1.00 | 0.01 |
| R02 | retrieval | 1.00 | 1.00 | 0.02 |
| R03 | retrieval | 0.00 | 1.00 | 0.00 |
| R04 | retrieval | 1.00 | 1.00 | 0.03 |
| R05 | retrieval | 1.00 | 1.00 | 0.00 |
| R06 | retrieval | 1.00 | 1.00 | 0.03 |
| R07 | retrieval | 1.00 | 1.00 | 0.01 |
| R08 | retrieval | 1.00 | 1.00 | 0.02 |
| R09 | retrieval | 1.00 | 1.00 | 0.01 |
| R10 | retrieval | 0.00 | 1.00 | 0.02 |
| R11 | retrieval | 1.00 | 1.00 | 0.00 |
| R12 | retrieval | 1.00 | 1.00 | 0.00 |
| R13 | retrieval | 1.00 | 1.00 | 0.02 |
| R14 | retrieval | 1.00 | 1.00 | 0.01 |
| R15 | retrieval | 1.00 | 1.00 | 0.00 |
| N01 | health | 1.00 | 1.00 | 0.03 |
