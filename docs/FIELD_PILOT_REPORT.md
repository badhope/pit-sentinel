# 基坑哨兵 · 现场试点数据验收报告

- 生成时间：2026-12-30T14:51:09
- 项目：pilot-demo（现场试点演练项目（合成样例））
- 输入目录：`samples/pilot`
- 总体结论：**通过**

> 边界：现场试点数据接入演练：验证可解析、可入库、可统计；不替代有资质单位出具的正式报告，也不代表真实工地安全结论。

## 检查项

| 检查项 | 结果 | 说明 |
|---|---|---|
| project | 通过 | 项目 pilot-demo（现场试点演练项目（合成样例））已登记 |
| ifc | 通过 | 解析 11 个实体，导入 3 个构件，schema IFC4 |
| sensors | 通过 | 接收 12 条，拒绝 0 条 |
| gb28181 | 通过 | 登记 2 路，拒绝 0 路 |
| ledger | 通过 | BIM 台账 3 个构件，来源 ifc |
| sensors_query | 通过 | 按项目可查询到 4 个测点 |

## 项目态势汇总

```json
{
  "project_id": "pilot-demo",
  "alerts": {
    "pending": 0,
    "confirmed": 0,
    "in_progress": 0,
    "closed": 0,
    "active": 0,
    "total": 0
  },
  "work_orders": {
    "open": 0,
    "in_progress": 0,
    "closed": 0,
    "active": 0,
    "total": 0
  }
}
```

## 数据说明

本目录为 R-23 现场试点数据验收流水线的合成演练样例，全部编号/读数/构件均为演示数据，不代表任何真实施工现场。
