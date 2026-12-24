# AIHub 0.2.27与智用力修复生产发布

> **历史归档，不是当前运行手册。** 本文保留当时的事实、失败和验收边界；“当前/最新/进行中”、临时许可与发布条件均属当时快照，不自动延续。当前状态及有效入口见[智用力总览](ZHIYONGLI_CURRENT.md)，分类见[文档与产物索引](ZHIYONGLI_DOCUMENT_INDEX.md)。不要按本文重启、补跑或清理生产。

2026-12-03统一发布sub2api 0.2.27及智用力执行依赖、恢复初始化修复，并为昨夜56个未完成作业登记续跑。12:49发布验收时56人仍等待原夜间窗口；用户随后明确要求即时补跑，13:48另行仅更新Worker并启用限定56人第三轮的单次白天许可，见[即时续跑记录](ZHIYONGLI_DAYTIME_RECOVERY_20261203.md)。以下保留12:49发布时的事实与原回退基线，当前Worker与env以即时续跑记录和AGENTS为准。

## 来源与制品

- 分支`feature-zhiyongli`，已推送源码提交`6338c118046bb975fc760281357946ce2bda490e`，包含升级提交`599c38396`。
- 主应用镜像`sub2api:0.2.27-zhiyongli-6338c1180`，配置摘要`sha256:94954384b252a87480f6f910acab3e6646581f257dd4c73d3098661c6f3c8d28`。
- Worker镜像`zhiyongli-worker:process-20261203-fix-6338c1180`，配置摘要`sha256:c0956669bd0bf61936473f04f70b6bbfb77ae48501f09b48e4cb382c3b110ef3`。
- 应用二进制摘要`cb760668c77b6a89dc1f807963af20252a4f4b2a77e10cdc6a4c4f6254a5c2e3`。版本由源码VERSION嵌入，未注入智用力版本后缀。
- 生产目录`/data/zhiyongli/releases/aihub-20261203`，当前env为`/data/zhiyongli/release-private/pmje24-20261201/runtime-20261203.env`。
- 发布包42,428,929字节，传输SHA256为`13201af309e14484a28fc522e548df0c7c9ed6bd217c1b854a60e5d4fb877f32`。

前端正式构建通过，Go应用由已提交推送的干净源码使用`build_app.py`交叉编译。Go缓存及重型制品在已核验UUID的外置SSD，未在生产下载依赖或编译Go。生产使用现有基底封装，构建限1CPU/1GiB、无构建网络。

## 验证与切换

实际Linux Worker镜像在1CPU、2GiB、PID48、只读根目录、无网络的隔离容器中通过80项测试，包含10项新增执行快照/真实工具子进程/恢复初始化回归，测试容器自动移除。合成测试未挂载员工来源或凭据，未调用模型。

沿用实际容器记录的完整Compose组合：原应用配置、v11 Worker层、images层、共享工作日历和retention日志层。配置逐项比较只允许两个镜像变化。单实例应用切换存在短暂重启；PostgreSQL与Redis容器ID、所有原检查点与报告摘要保持一致。评分规则、Pi、固定模型/high、单模型槽、100次累计上限、采集和执行窗口保持。

第一次切换后的校验清单误将仅用于构建的`Dockerfile.worker`列入容器内运行文件，触发自动回退至原镜像。原回执保留为`*.attempt1`和`rollback-result.json`。修正清单后在独立无网络容器先核验436个运行文件，再重新切换并通过全部验收；没有改写业务源码绕过检查。初次向发布根目录的SFTP上传因权限被拒，改用本次独立、限定权限的子目录上传，未扩大其他目录权限。

独立核验确认应用及唯一Worker健康、Worker重启次数0且未OOM；心跳新鲜、schedule为ready、原日历摘要一致。12:49左右单次采样为CPU0%、36.38MiB/2GiB、PIDs2，不代表全程峰值。

Chrome现有管理员会话刷新后，版本0.2.27与品牌APSAT AI HUB正确；仪表盘实际加载、智用力管理结果页及个人周/月切换正常，未发布正式评分时如实显示空状态，控制台error为0。未取得用户先前报错的原始脱敏请求，不能将页面验收当成那条请求的线上复测；该兼容问题的新旧对照和专项测试见[升级记录](SUB2API_UPGRADE_20261203.md)。

## 56个作业恢复

恢复前队列仍为第三轮105账户：49个零来源完成、56个有来源需处理，初始累计266次模型请求保留。发布不会自行重置已耗尽的恢复轮次，因此另行登记一次明确续跑授权。

先在唯一模型锁内复制一个真实失败作业的最后检查点，使用新执行器初始化并实际调用概览和目录工具：读取来源4072条、目录首批12项，新增模型请求0；预检位于`/state/repairs/runtime-init-20261203/1/`，没有替代原作业或伪造完成证明。

随后只对仍处于第三轮、来源非零且需处理的56个原作业写入`resume-authorization.json`，token为`runtime-fix-20261203-6338c1180`，解除这些队列项的退避等待。恢复前队列与控制文件保存在`/data/zhiyongli/release-private/pmje24-20261201/recovery-20261203`；独立核对所有原文件摘要保持一致，队列只改变这56项的`not_before`。49个已完成空账户不重跑。

当前状态为`authorized_waiting_window`，夜间Worker沿原来源、规则、任务事实及累计请求数继续。旧`needs_attention`、`preparing`和错误日志保留为历史，需结合恢复授权及夜间新attempt判断实际推进。接续第三轮后，再按正常调度处理后续工作日增量；本次没有发布日评分或提前发布周/月报告。

## 回执与回退

生产原件：`deploy-before.json`、`deploy-result.json`、`resume-result.json`、`final-result.json`与`worker-linux-tests.log`。最终与恢复回执及镜像测试日志已SFTP取回本机`/Volumes/Gary SSD 1T/CodexWork/keep/aihub-release-20261203/`。

镜像回退沿用同一完整Compose，将env切回`runtime-plan.env`，仅更新主应用及Worker；不恢复整库、不覆盖新请求、不删除来源或检查点。恢复登记单独备份，若需撤回授权须先停新请求并核对是否已产生新attempt，不能在执行后盲目覆盖旧队列。

既有夜间巡检保留，后续按新基线核对这56人的新attempt、累计预算和第三/第四轮进度；发布成功及恢复授权不等于整批评审完成。
