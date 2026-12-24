# 智用力评审方案分层能力生产发布

> **历史归档，不是当前运行手册。** 本文保留当时的事实、失败和验收边界；“当前/最新/进行中”、临时许可与发布条件均属当时快照，不自动延续。当前状态及有效入口见[智用力总览](ZHIYONGLI_CURRENT.md)，分类见[文档与产物索引](ZHIYONGLI_DOCUMENT_INDEX.md)。不要按本文重启、补跑或清理生产。

2026-12-02 17:36:45 +08:00完成主应用与唯一Worker更新，17:42:48独立核验通过。当前仍使用PMJE，没有启用领导候选方案或其他方案，今晚23:00继续原增量准备流程。

## 源码与制品

- 分支：`feature-zhiyongli`；已推送源码提交`df8383111967240edb22fe2baaebaa21c433901f`。
- 主应用：`sub2api:0.2.25-zhiyongli-plan-df8383111`；生产镜像配置摘要`sha256:284b1f87cc79595924ce06d5d31780c8237982828ad905c4d556d249973ee901`。
- Worker：`zhiyongli-worker:process-20261202-plan-df8383111`；生产镜像配置摘要`sha256:20cdfef350c403da28b7cc3563af2c8fdd25c8a2558187900bff4e23cb87e622`。
- 应用二进制SHA256：`cb937bf95e94f3857cc2f3e61c7a41289b3409af665b745c200e2e33c6c1a5d5`；实际版本及页面均为`0.2.25`，提交身份为上述源码提交。
- 发布目录：`/data/zhiyongli/releases/zhiyongli-plan-20261202`；运行env：`/data/zhiyongli/release-private/pmje24-20261201/runtime-plan.env`。

前端发布构建、Go交叉编译和本地镜像验证通过。实际Linux Worker镜像在1CPU、2GiB、PID48、只读根目录、无网络的隔离环境中，使用相同共享日历通过54项方案、默认链路、恢复、空来源、工作时段和清理检查。此前本地Go智用力与handler包、前端12项定向回归通过；完整开发验收另见本地验收记录。

## 发布方式与运行边界

先确认生产空闲：103个账户第2轮准备完成，待续0，正式jobs为0，白天模型准入关闭，唯一Worker健康。制品来自该分支已提交的干净源码并嵌入本轮前端，没有注入main.Version；推送完成并回读远端提交一致后，才执行生产封装和切换。

完整镜像包SFTP传输偏慢，取消后改用40.33MiB的已编译二进制与已提交Worker源码包，SHA256为`724fa8e4dd4e65bdd0697dab24b14dd8587e96349e3feb30c5e69bfb84adedb9`。生产仅使用现有已验收的基底镜像封装，不编译Go、不下载依赖。封装时限制1CPU、1GiB并禁用构建网络。原Dockerfile的版本门禁保留，旧版封装器通过直接保留已验证的执行权限替代COPY --chmod。启动后核对二进制摘要及433个Worker源码文件摘要。

沿用原完整Compose组合：应用配置、v11 Worker层、images层、共享calendar层及retention日志层，只替换主应用和Worker镜像。唯一Worker先在空闲时停止，主应用更新并健康后再恢复唯一Worker；主应用正常切换存在短暂服务重启。PostgreSQL、Redis未重建，没有数据库结构变更。

未设置`ZHIYONGLI_REVIEW_PLAN`或`ZHIYONGLI_PLAN_EFFECTIVE_WEEK`，旧作业规则和检查点保持；Pi、固定模型/high、100次累计预算、取数范围、工作日历、周/月交付时刻和清理机制保持。

## 生产核验

| 项目 | 结果 |
| --- | --- |
| 应用版本及品牌 | 二进制、公开配置、实际Chrome侧栏均为0.2.25，品牌APSAT AI HUB保持 |
| 服务 | 应用及唯一Worker健康；PostgreSQL和Redis容器ID与发布前一致 |
| 既有准备结果 | 103份报告和5人程序收尾验签；报告集合摘要保持`847ab9bec5a658992fe559a1c109b91882f62b552b9dc222a40fdee6bf457998` |
| 状态 | 队列、调度配置、工作日历摘要保持；请求记录文件9487个保持，此数不是模型请求次数 |
| 调度 | 新Worker心跳正常，schedule为ready，未暂停，白天模型准入关闭，新增评审模型请求0 |
| 资源 | 1CPU、2GiB、PID48、只读根目录，日志20MiB×3；RestartCount0、OOMKilled=false |
| 页面 | Chrome现有管理员会话刷新后仪表盘正常；智用力管理、个人周/月切换正常，无正式评分时如实显示空状态；控制台error为0 |

17:41左右单次观察为CPU0%、内存29.08MiB/2GiB、PIDs2，仅代表采样时刻。此次未运行真实员工模型评审，不能将页面空结果或发布验收理解为首个正式周/月评分已完成。既有监控自动化未调整。

前置运维脚本曾因docker top缺少PID列、镜像manifest/config摘要口径不同、旧封装器不支持COPY --chmod而停止；均发生在服务切换前，修正后完成发布，没有为绕过检查修改评分逻辑或清除状态。

## 回执与回退

生产原件为发布目录下`deploy-before.json`、`deploy-result.json`和`final-result.json`，脱敏回执已取回本机SSD`CodexWork/keep/zhiyongli-plan-release-20261202/`。完整源码包、原基底镜像和原env保留以便恢复。

回退沿用同一完整Compose，将env切回`runtime-version.env`，仅更新`sub2api`及`zhiyongli-worker`两个服务；不回滚数据库、队列、准备报告或检查点。实际生效路径与最新镜像同步记录在AGENTS.md。

本地用于构建的Lima虚拟机已停止。未采用的完整镜像传输包和旧工具包移至本轮SSD scratch目录，连同可重建中间件标记为可清理；正式制品、构建清单、来源包、回执和恢复记录保留。
