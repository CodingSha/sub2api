# 12月3日昨日56个作业即时续跑

> **历史归档，不是当前运行手册。** 本文保留当时的事实、失败和验收边界；“当前/最新/进行中”、临时许可与发布条件均属当时快照，不自动延续。当前状态及有效入口见[智用力总览](ZHIYONGLI_CURRENT.md)，分类见[文档与产物索引](ZHIYONGLI_DOCUMENT_INDEX.md)。不要按本文重启、补跑或清理生产。

用户明确要求昨日未完成作业现在处理；今晚23:00接入今日数据，两者分开。此前登记的恢复token继续使用，不重新发放预算或重建作业。

## 单次许可

`control/daytime-once.json`版本2支持`preparation-recovery`，精确绑定当前自然周、准备轮次、范围版本、账户名单和不超过一天的有效期。Worker仅选择名单内已登记且目录一致的pending作业，模型HTTP出口再次验证目录和期限，禁止目录逃逸。名单不写入业务代码。

本次范围：2026-11-30周、第三轮、`process-worktime-20261201.1`的56个有来源原作业；49个零来源已完成账户不再评审。到22:55失效，全部完成提前自动收回。原Pi、高推理强度、100次累计预算、检查点、单Worker及单模型槽保持。白天不领取正式周/月作业。

## 验证与部署

本地40项测试通过，覆盖旧版许可、指定用户/轮次、过期/权限/非法字段、目录逃逸、仅恢复已有作业、完成收回、常规执行窗口、原生产恢复及真实隔离运行快照。实际Linux镜像同样通过40项测试，436份运行源码摘要一致。隔离测试启动曾缺少Python路径及日历挂载，随后改为仅在测试主进程设置路径，避免路径泄漏到故障隔离子进程；这些失败均在切换前，不涉及生产模型请求。部署脚本另修正未完成队列省略completed_round及Compose数值字符串的检查方式，没有改写生产队列来迁就校验。

13:48:35仅更新唯一Worker：`zhiyongli-worker:process-20261203-daytime-9a76b659f`，镜像摘要`sha256:582446c3ecc84cb7189550c4d4fab016d8d0014e3f230ffacc1d37504a81ed3c`，env为`/data/zhiyongli/release-private/pmje24-20261201/runtime-daytime-20261203.env`。完整Compose比较仅Worker镜像变化，原队列、采集配置、日历摘要保持，主应用/PG/Redis容器ID未变。

13:50:06实查原作业107的`attempts/5`处于requesting：已发19个新请求、有19份HTTP回执，实际模型`deepseek-v4.1-flash-local`、`reasoning_effort=high`、继承6次请求、累计上限100。模型/Worker各一个进程，无新工具故障、顶层worker-error为空；此时56个作业尚未完成，启动成功不等于整批完成。

生产回执在`/data/zhiyongli/releases/aihub-20261203/daytime/`，`daytime-result.json`、`start-status.json`、`linux-tests.log`和最终部署脚本已SFTP取回本机本轮SSD制品目录。
