# 智用力执行入口

当前生产为 `worker.py` → `rebuild/production_worker.py` 的PMJE流程；当前规则为[质量规则v2.1](../../docs/ZHIYONGLI_SCORING_RULES_PROCESS_20261130.md)。状态、每日增量、周/月交付与安全操作统一见[当前总览](../../docs/ZHIYONGLI_CURRENT.md)。

## 实现定位

- `rebuild/production_runner.py`：Pi执行、原累计预算及检查点续跑。
- `rebuild/stream_source.py`、`collection.py`、`evidence.py`：真实来源、索引和证据校验。
- `rebuild/preparation_cadence.py`、`execution_window.py`：准备轮次与允许窗口；正式队列还须结合后端调度。
- `rebuild/retention.py`：任务间、持锁且按引用保护的自动留存，不是清空状态目录。
- `candidate_*.py`：隔离候选，不是默认生产链路；完整初评/复核/裁定仍未验收。
- `pipeline.py`及研究目录下的旧1.6工具：历史能力，不作为当前生产启动指令；具体旧命令按[Git原文](../../docs/ZHIYONGLI_HISTORY.md)查阅，不在本入口重复维护。

## 操作边界

Pi1.6.1、DeepSeek Local high、每作业累计100次、单Worker单槽及既有资源/窗口不变。恢复不清账，未知与技术失败不转成分数，成功零来源不调用模型。

生产源码先合入并推送 `feature-zhiyongli`，从干净提交按明确白名单构建。只改Worker时不更新AIHub、PostgreSQL或Redis；完整Compose与env复用实际运行回执，不照抄旧模板启动第二个Worker。

验证数据和缓存只放指定SSD，先保存必要结论再清理无依赖的过程产物；[文档与产物索引](../../docs/ZHIYONGLI_DOCUMENT_INDEX.md)说明保留范围。历史规则展示文件、原来源、失败账簿、检查点、成绩和回退包不能因版本旧而删除。
