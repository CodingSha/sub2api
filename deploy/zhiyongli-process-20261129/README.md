# 智用力 Pi 周/月流程发布包

> **历史制品模板。** 旧封口时刻、80次预算及“尚未发布”仅描述当时阶段，不是当前合同。当前唯一入口见[智用力总览](../../docs/ZHIYONGLI_CURRENT.md)；不得用本包示例覆盖现网完整Compose或重跑旧任务。

业务状态（2026-11-30）：工程链路已验证，但使用效率E维业务验收未通过，须按`docs/ZHIYONGLI_EFFICIENCY_REVIEW_20261130.md`修订并验证后再判断发布就绪。现有镜像和评分保留为旧规则验收记录。

本包替代旧版日评启动方式。不要使用`zhiyongli-host-deploy.sh prepare/worker`或11/26的`cutover.py`：旧脚本包含两线程、3000请求预算、日评切换及仅镜像回退，均不适用于本版。

当前仅完成本地隔离验证；没有生产执行授权，不在本阶段运行生产命令。镜像为未提交源码的本地验收产物，交付清单登记实际digest，不能冒充远端可重建发行版。

## 固定合同

- Pi 1.6.1；模型`deepseek-v4.1-flash-local`；实际请求`reasoning_effort=high`，由执行器逐请求检查，无需依赖平台页面默认值。
- 正式报告`zhiyongli-process-report-20261129.3`；规则`pmje8-quality-aspects-20261129.1`。
- 单Worker、单模型槽、单来源连接、1 CPU、2 GiB内存、48 PID、只读根目录；持久`/state`不得换空卷或清除检查点。每人累计80请求，恢复不清预算。
- 启动入口先创建私有`/state/tmp`并设置SQLite临时目录，再执行Python，避免大数据排序写满128MiB `/tmp`。状态卷保留原有20GiB/15%磁盘余量检查；不得绕开镜像入口启动正式Worker。
- 北京时间周一00:00封口上周，09:00前交付；月初首个工作日交付月总分与评级。工作日22:00至次日09:00及周末运行，当前周增量准备只存事实。
- 真实无数据或无法归属本人时给出明确观察报告；四维不齐不补零、不出综合分。

## 发布前准备

1. 只读核对现有生产Compose项目、镜像digest、状态卷、所有旧评审服务/一次性容器、数据库角色及来源保留窗口；备份组合文件和私有配置到受限目录。不得删除无关容器或重置数据库角色。
2. 停止旧评审的新请求并等待当前请求落盘，确认旧Worker及一次性评审进程均已退出。新旧执行器不并行。主应用与数据库照常服务。
3. 使用现有已验证备份方式保存完整数据库及全局角色，备份放公司受限目录；在隔离数据库执行恢复并校验表数、报告数、来源记录数。`publications.py snapshot`额外保存公开修订指针；指针快照不能代替完整备份。
4. 私有目录配置`worker.key`、`model.key`、`model.json`、`product.dsn`、`source.dsn`、`schedule.json`。模板见本目录。配置文件归UID1000可读，目录0700、文件0400；密钥不进入镜像或版本库。
5. `schedule.json`使用version 3，填写实际管理账户`actor_id`，首个周一默认2026-11-23，初始`enabled=false`。正式启用同时设置调度配置enabled=true和Worker的`ZHIYONGLI_SCHEDULE_MODE=enabled`。仅启动容器不会附带授权重跑历史积压。
6. 数据库先应用正常应用迁移，包含253；按`deploy/zhiyongli-permissions.sql`授权两个专用角色。来源角色必须能读`user_agent`，用于识别DSH草稿语义；产品角色仅读用户/队列及更新任务状态，报告只经专用HTTP接口接入。来源连接只读，最多2连接。

## 切换顺序

在现有生产Compose组合后追加`deploy/docker-compose.zhiyongli.yml`和本目录`images.yml`，保留原有网络、数据库、应用资源配置。显式指定两个已核镜像digest、私有目录、持久状态目录、评审Key ID；仅开启一个`zhiyongli` profile Worker，禁止`--scale`。

先仅替换应用，核对健康检查、迁移253、旧报告仍能读取、他人/匿名不能读个人报告。再启动调度关闭的Worker核对心跳和资源限制；它仍会消费已有同规则队列，必须事先核对队列。最后在用户发布授权范围内启用新周期调度，观察首批每人采集、八项处置、Go独立复算、导入和公开状态对账。

不直接将本地11月验收报告导入生产。生产应从生产只读来源重新采集。每人每周期应有1个正式结果或明确的执行故障告警；故障告警不算已评分，也不能改成缺证。

## 报告与应用回退

1. 停止新请求，等待执行退出，保存当前状态和日志。禁止只切回不识别正式报告的旧应用镜像。
2. 使用Python3.12和已安装的`psycopg`运行下列工具；DSN通过文件传入，不放命令行。快照、计划和结果均放受限备份目录。

```sh
python publications.py snapshot --dsn-file /private/admin.dsn --output /private/before-publications.json
# 上一行在发布之前执行；以下两行只在实际回退时执行。
python publications.py plan-rollback --dsn-file /private/admin.dsn --input /private/before-publications.json --output /private/rollback-plan.json
python publications.py apply-rollback --dsn-file /private/admin.dsn --input /private/rollback-plan.json --output /private/rollback-receipt.json
```

3. `plan-rollback`仅允许撤回快照之后本正式流程的新公开报告。执行时重新核对全部公开指针、旧报告正文和无running作业，事务中恢复旧published指针、新报告改为superseded。发生并发变化整次拒绝，重复执行幂等。没有旧报告的周期恢复为未发布。
4. 核对用户看到旧报告后，再切旧应用镜像和原组合；不回滚迁移、不删除新报告、Run、事实、来源快照或状态卷。若需要整库恢复，应作为独立数据库灾备操作处理，避免覆盖发布后其他AIHub业务数据。

## 证据与交付

完整审查、整批验收和实际风险见`docs/ZHIYONGLI_PRODUCTION_READINESS_20261129.md`。本地模型调用经过已授权AIHub固定模型；本地资源和来源夹具的耗时不代表生产磁盘实测，应以首个正式周期的截止时间对账。
