# 智能诊断报告

- **关联运行 (correlation_run_id)**: crun_f251f93578dc40e9add77c0f5544dde4

## ① 异常现象 (phenomena)
| 事件 ID | 实体 | 严重度 | 时间窗 |
|---|---|---|---|
| ae_187814829cf242c4bb3d860fa9dadd9d | payment-db, payment-service | HIGH | 2026-11-16T05:47:28.398871 ~ 2026-11-16T05:52:28.398871 |

## ② 候选根因 (candidates)
| 排名 | 实体 | 分数 | 不确定性 | 证据摘要 |
|---|---|---|---|---|
| 1 | payment-db | 0.92 | medium | payment-db 异常分数高 |
| 2 | payment-service | 0.6 | medium | payment-service 异常分数高 |

## ③ 支持证据 (evidence)
- [detection_result/dres_6fd74f7225774c1f882feb9e554001e0] payment-db 异常分数 0.95
- [detection_result/dres_da92a327ccc444eaa91b0f2a754e8fee] payment-service 异常分数 0.7
- [detection_result/dres_1af41099e6414dc7b6fa5140d72bdbaa] order-service 异常分数 0.4
- [metric_record/mrec_1509f18827d848238f12fa88d8bfaf51] payment-db cpu_usage=0.99
- [metric_record/mrec_0f79fed4f3784e4bacda2c17f40d95c7] payment-service cpu_usage=1.2
- [graph_edge/gsp_28c1ca5d65bf46f8a8b6023a139c859c:1] order-service->payment-service (CALLS)
- [graph_edge/gsp_28c1ca5d65bf46f8a8b6023a139c859c:2] payment-service->payment-db (CALLS)
- [knowledge/kdoc_demo] payment-db 连接池耗尽排查：检查连接数与 processlist，调整连接池上限

## ④ 推断过程 (reasoning)
基于已收集的检测异常、根因候选、指标与拓扑证据，推断最可能的根因位于排名第一的候选实体，异常沿调用链向上游传播。由于日志与 trace 数据缺失，以上为候选推断而非已确认结论，需结合运行时日志进一步验证。

## ⑤ 不确定性说明 (uncertainty)
本报告为基于现有证据的候选根因推断，非已确认真实根因。 缺失数据源：get_logs, get_traces，证据完整性受限。

## ⑥ 待确认事项 (to_confirm)
- 确认 payment-db 是否为真实根因
- 获取并分析get_logs数据以进一步验证
- 获取并分析get_traces数据以进一步验证

## 事实记录 (facts)
```json
[
  {
    "entity_id": "ent_a8bdfff326aa4e52aad2ae3f71914ee0",
    "entity_name": "payment-db",
    "fact": "检测异常分数=0.95",
    "ref_type": "detection_result",
    "ref_id": "dres_6fd74f7225774c1f882feb9e554001e0"
  },
  {
    "entity_id": "ent_5e5f59a327ac47669c75de7fff28606a",
    "entity_name": "payment-service",
    "fact": "检测异常分数=0.7",
    "ref_type": "detection_result",
    "ref_id": "dres_da92a327ccc444eaa91b0f2a754e8fee"
  },
  {
    "entity_id": "ent_7681eec4e6fd439d9c13992191759663",
    "entity_name": "order-service",
    "fact": "检测异常分数=0.4",
    "ref_type": "detection_result",
    "ref_id": "dres_1af41099e6414dc7b6fa5140d72bdbaa"
  },
  {
    "entity_id": "ent_a8bdfff326aa4e52aad2ae3f71914ee0",
    "entity_name": "payment-db",
    "fact": "cpu_usage=0.99",
    "ref_type": "metric_record",
    "ref_id": "mrec_1509f18827d848238f12fa88d8bfaf51"
  },
  {
    "entity_id": "ent_5e5f59a327ac47669c75de7fff28606a",
    "entity_name": "payment-service",
    "fact": "cpu_usage=1.2",
    "ref_type": "metric_record",
    "ref_id": "mrec_0f79fed4f3784e4bacda2c17f40d95c7"
  }
]
```

## 不可用数据源 (unavailable_sources)
- get_logs: 当前数据集无日志数据（core_scenario 仅含指标与拓扑）
- get_traces: 当前数据集无 trace 数据（core_scenario 仅含指标与拓扑）

## 知识片段 (knowledge)
- [kdoc_demo] payment-db 连接池耗尽排查：检查连接数与 processlist，调整连接池上限

## 原始报告数据 (JSON)
```json
{
  "business_result_code": null,
  "candidates": [
    {
      "entity_id": "ent_a8bdfff326aa4e52aad2ae3f71914ee0",
      "entity_name": "payment-db",
      "evidence_summary": "payment-db 异常分数高",
      "rank": 1,
      "score": 0.92,
      "uncertainty": "medium"
    },
    {
      "entity_id": "ent_5e5f59a327ac47669c75de7fff28606a",
      "entity_name": "payment-service",
      "evidence_summary": "payment-service 异常分数高",
      "rank": 2,
      "score": 0.6,
      "uncertainty": "medium"
    }
  ],
  "correlation_run_id": "crun_f251f93578dc40e9add77c0f5544dde4",
  "evidence": [
    {
      "available": true,
      "ref_id": "dres_6fd74f7225774c1f882feb9e554001e0",
      "ref_type": "detection_result",
      "summary": "payment-db 异常分数 0.95"
    },
    {
      "available": true,
      "ref_id": "dres_da92a327ccc444eaa91b0f2a754e8fee",
      "ref_type": "detection_result",
      "summary": "payment-service 异常分数 0.7"
    },
    {
      "available": true,
      "ref_id": "dres_1af41099e6414dc7b6fa5140d72bdbaa",
      "ref_type": "detection_result",
      "summary": "order-service 异常分数 0.4"
    },
    {
      "available": true,
      "ref_id": "mrec_1509f18827d848238f12fa88d8bfaf51",
      "ref_type": "metric_record",
      "summary": "payment-db cpu_usage=0.99"
    },
    {
      "available": true,
      "ref_id": "mrec_0f79fed4f3784e4bacda2c17f40d95c7",
      "ref_type": "metric_record",
      "summary": "payment-service cpu_usage=1.2"
    },
    {
      "available": true,
      "ref_id": "gsp_28c1ca5d65bf46f8a8b6023a139c859c:1",
      "ref_type": "graph_edge",
      "summary": "order-service->payment-service (CALLS)"
    },
    {
      "available": true,
      "ref_id": "gsp_28c1ca5d65bf46f8a8b6023a139c859c:2",
      "ref_type": "graph_edge",
      "summary": "payment-service->payment-db (CALLS)"
    },
    {
      "available": true,
      "ref_id": "kdoc_demo",
      "ref_type": "knowledge",
      "summary": "payment-db 连接池耗尽排查：检查连接数与 processlist，调整连接池上限"
    }
  ],
  "facts": [
    {
      "entity_id": "ent_a8bdfff326aa4e52aad2ae3f71914ee0",
      "entity_name": "payment-db",
      "fact": "检测异常分数=0.95",
      "ref_id": "dres_6fd74f7225774c1f882feb9e554001e0",
      "ref_type": "detection_result"
    },
    {
      "entity_id": "ent_5e5f59a327ac47669c75de7fff28606a",
      "entity_name": "payment-service",
      "fact": "检测异常分数=0.7",
      "ref_id": "dres_da92a327ccc444eaa91b0f2a754e8fee",
      "ref_type": "detection_result"
    },
    {
      "entity_id": "ent_7681eec4e6fd439d9c13992191759663",
      "entity_name": "order-service",
      "fact": "检测异常分数=0.4",
      "ref_id": "dres_1af41099e6414dc7b6fa5140d72bdbaa",
      "ref_type": "detection_result"
    },
    {
      "entity_id": "ent_a8bdfff326aa4e52aad2ae3f71914ee0",
      "entity_name": "payment-db",
      "fact": "cpu_usage=0.99",
      "ref_id": "mrec_1509f18827d848238f12fa88d8bfaf51",
      "ref_type": "metric_record"
    },
    {
      "entity_id": "ent_5e5f59a327ac47669c75de7fff28606a",
      "entity_name": "payment-service",
      "fact": "cpu_usage=1.2",
      "ref_id": "mrec_0f79fed4f3784e4bacda2c17f40d95c7",
      "ref_type": "metric_record"
    }
  ],
  "knowledge": [
    {
      "chunk_index": 0,
      "ref_id": "kdoc_demo",
      "ref_type": "knowledge",
      "score": 0.02507874994863828,
      "source": "kdoc_demo.md",
      "text": "payment-db 连接池耗尽排查：检查连接数与 processlist，调整连接池上限"
    }
  ],
  "markers": [],
  "phenomena": [
    {
      "entities": [
        "payment-db",
        "payment-service"
      ],
      "event_id": "ae_187814829cf242c4bb3d860fa9dadd9d",
      "severity": "HIGH",
      "window": "2026-11-16T05:47:28.398871 ~ 2026-11-16T05:52:28.398871"
    }
  ],
  "reasoning": "基于已收集的检测异常、根因候选、指标与拓扑证据，推断最可能的根因位于排名第一的候选实体，异常沿调用链向上游传播。由于日志与 trace 数据缺失，以上为候选推断而非已确认结论，需结合运行时日志进一步验证。",
  "to_confirm": [
    "确认 payment-db 是否为真实根因",
    "获取并分析get_logs数据以进一步验证",
    "获取并分析get_traces数据以进一步验证"
  ],
  "unavailable_sources": [
    {
      "reason": "当前数据集无日志数据（core_scenario 仅含指标与拓扑）",
      "tool": "get_logs"
    },
    {
      "reason": "当前数据集无 trace 数据（core_scenario 仅含指标与拓扑）",
      "tool": "get_traces"
    }
  ],
  "uncertainty": "本报告为基于现有证据的候选根因推断，非已确认真实根因。 缺失数据源：get_logs, get_traces，证据完整性受限。"
}
```
