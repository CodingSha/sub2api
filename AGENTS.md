# 项目协作入口

## 项目定位

- 本工程是 AIHub 使用的 `sub2api`，智用力是其中的业务模块，沿用同一应用、PostgreSQL、Redis 和生产主机。
- 后端：`backend/`，Go；前端：`frontend/`，Vue 3 + TypeScript。
- 智用力后端：`backend/internal/zhiyongli/`、`backend/internal/handler/zhiyongli_handler.go`。
- 智用力前端：`frontend/src/features/zhiyongli/`。
- 评审入口：`tools/zhiyongli/worker.py`；新版执行、来源处理和评分业务：`tools/zhiyongli/rebuild/`；容器配置：`deploy/`。
- 本文件记录项目事实与操作入口。当前任务范围、授权及用户最新确认优先；进度、临时许可和镜像版本须结合最新执行记录核对。

## 智用力本机验证与升级数据存放（2026-12-06）

- 用户已明确要求：本项目后续评审流程验证、优化、自测、容量试验和升级产生的相关数据统一放SSD，不在项目目录或系统临时目录累计。此授权包含本机智用力评审所需的私有来源副本、数据库/索引、模型请求与回执、检查点、影子结果及诊断日志；不等于允许发布、修改生产配置或正式成绩。
- 默认数据根目录为 `/Volumes/Gary SSD 1T/CodexWork/private/zhiyongli`，建议使用环境变量 `ZHIYONGLI_VALIDATION_ROOT`，每项任务使用独立子目录。生成数据前核对卷已挂载、可写且UUID为 `D5E8BEBA-511B-4B30-855E-2A2BD54A30B2`；不可用时停止相关落盘并说明，不静默回退到仓库、`outputs/`、`.codex/private/`或内置盘批量写入。
- 私有任务目录分开存放 `sources/`、`runs/`、`tmp/`、`cache/`、`receipts/`。模型正文、员工来源和凭据值不得进入可提交文档；私有目录至少700、文件600，SSD忽略所有权时须配置并核对明确的私有ACL，不只依赖POSIX所有者。原有凭据继续使用既有Mac私密配置，不随数据迁移扩大分发。
- 执行前显式把 `--output`、状态目录、日志、下载目录和可配置缓存指向本任务SSD目录；`TMPDIR`、`SQLITE_TMPDIR`、`PYTHONPYCACHEPREFIX`、`XDG_CACHE_HOME`及工具自己的临时/缓存参数也指向该目录，或使用Python `-B`禁止生成字节码。虚拟机和Docker数据盘、可落盘缓存使用SSD；源码、Git工作树及精简脱敏验收文档保留在仓库。不得把内存限制调大来掩盖容量问题；生产等价容器继续使用原CPU、2GiB内存及PID合同，Mac全局交换文件不通过修改项目路径来迁移。
- 本轮实际数据目录为 `/Volumes/Gary SSD 1T/CodexWork/private/zhiyongli/review-validation-20261206`。旧路径仅可保留指向SSD的兼容链接；新增试验直接使用SSD真实路径，不在旧位置创建第二份数据。
- 迁移先复制并逐文件核对SHA256、大小、权限和纳秒mtime，保留冻结来源、检查点、所有已用请求及旧结果；确认作业安全结束后再切换路径并核验恢复。不得改写旧case_id或清零预算来迁移，不得直接搬走活动作业正在依赖的文件。保留必要依赖与失败证据；未经核对不自动清理私有数据目录。

## 生产访问：先确认已有连接

生产主机是 **`10.251.32.231`**，属于私网地址。已验证的本机访问入口是 **Termius 中保存的 `zhiyongli-production` 连接**，登录用户为 `boss_prod_yw`。这个名字只是原 AIHub 主机的连接别名，不代表另建了一套智用力服务器。Termius 中另一条堡垒机连接是跳板入口。

接手生产查询时按以下顺序定位：

1. 先发现当前 Agent 可用的连接与原生应用控制工具。具备应用控制能力时，查看 Termius 的 `zhiyongli-production` 会话，确认当前连接和终端前台状态，再复用该会话。Codex 已通过原生应用控制在此连接执行过生产命令。
2. 本次发布没有另行配置可复用的 SSH CLI 别名、密钥或 VPN 配置。不要猜测 `ssh zhiyongli-production` 能用，也不要从 Termius 内部存储提取密码、私钥或会话凭据。
3. 本机 `ping`、TCP 探测或直接 SSH 到 `10.251.32.231` 失败，只能说明本机直连路径不通；不能据此判断生产宕机、已有 Termius 会话不可用，或直接要求用户先开 VPN。
4. 当前 Agent 没有原生应用控制、现有会话断开，且没有其他已配置的合法连接时，再报告具体缺口并请求所缺的连接条件。区分“缺少操作工具”“现有会话未连接”和“目标主机不可达”；不要混为一个网络故障。

Termius 会话是否连接、终端是否有前台任务属于实时状态。先观察，不能照搬旧交接里的元素编号、Shell 提示符或前台进程描述。

## 智用力生产定位

以下为 2026-12-08 已验证的部署基线，后续部署变更应同步更新本节及生产记录：

| 对象 | 配置 |
| --- | --- |
| Compose 项目 | `deploy` |
| 唯一评审 Worker 容器 | `deploy-zhiyongli-worker-1` |
| 持久状态目录 | `/data/zhiyongli/state/pmje24` |
| 容器内对应状态目录 | `/state` |
| 发布制品根目录 | `/data/zhiyongli/releases` |
| 私有配置与备份根目录 | `/data/zhiyongli/release-private` |
| 本轮操作包 | `/data/zhiyongli/releases/zhiyongli-worktime-20261201` |
| 最新统一发布与修复包 | `/data/zhiyongli/releases/aihub-20261203` |
| 周评发布兼容修复包 | `/data/zhiyongli/releases/zhiyongli-publication-20261205` |
| 清理机制发布包 | `/data/zhiyongli/releases/zhiyongli-retention-20261202` |
| 应用版本恢复包 | `/data/zhiyongli/releases/zhiyongli-version-20261202` |
| 评审方案分层发布包 | `/data/zhiyongli/releases/zhiyongli-plan-20261202` |
| 当前主应用镜像 | `sub2api:0.2.30-audit-bc86070fd`（运行标签`sub2api-local:latest`） |
| 当前Worker镜像 | `zhiyongli-worker:process-20261205-publication-b9ec0a394` |
| 当前主应用env | 既有完整Compose的有效环境，见下述2026-12-18记录 |
| 当前Worker env | 保持本次发布前运行容器；私有快照在`aihub-audit-20261218/containers-prepublish.json` |
| 本次应用升级包 | `/data/zhiyongli/releases/aihub-audit-20261218` |

通过已连接的生产终端执行下列已验证观察命令：

```sh
sudo -n python3 /data/zhiyongli/releases/zhiyongli-worktime-20261201/observe.py
```

这个命令读取状态并保存脱敏观察快照，不启动或重启评审。生产操作包版本变化后，以最新生产记录中的实际路径更新入口。状态 JSON 中的 `/state/...` 在宿主机须映射为 `/data/zhiyongli/state/pmje24/...`。

现有生产 Compose 组合包含原应用及附加覆盖配置，不能把仓库中的单个 Compose 示例当成完整生产组合。部署细节、镜像摘要、配置位置和回退记录见 [生产发布记录](docs/ZHIYONGLI_PRODUCTION_RELEASE_20261201.md)。凭据值、DSN、Token、员工原文和数据库备份不写入本文件或其他可提交文档。

## 应用构建与版本边界

- 智用力是同一AIHub应用中的模块，任何修改不得覆盖sub2api应用版本、共享品牌、原有页面或服务行为。当前上游应用版本以`backend/cmd/server/VERSION`为准；智用力规则、Worker版本和镜像标签均不能写入`main.Version`或页面版本字段。
- 生产应用必须先在`feature-zhiyongli`提交并推送，再从该分支干净源码构建。使用`python3 tools/zhiyongli/build_app.py --output <本轮制品目录> --cache <Go缓存目录>`，直接嵌入源码VERSION，记录真实提交及前端文件摘要；不再临时编造Go版本参数。重型制品与缓存按SSD规则存放。
- 使用`deploy/zhiyongli-process-20261130/Dockerfile.app`封装时，传入清单中的`APP_VERSION`与`APP_COMMIT`；镜像构建必须核对二进制实际版本和提交，OCI标签同步真实源码信息。已有前端没有变更时保留原嵌入文件，发布前核对摘要一致。
- 只有Worker变更时只更新唯一Worker。主应用确需更新时，保留完整Compose配置、当前Worker、数据服务与评审状态，发布后同时验证二进制、版本接口和实际页面显示，不能只检查容器healthy。

## 当前评审配置与调度

2026-12-18 15:46已仅发布主应用0.2.30与审计索引，来源提交`bc86070fd8dc3fe3f5622bd065f2617d11050148`；二进制、公开版本接口及正式域名页面已核验。Worker、PostgreSQL、Redis完整ID、镜像摘要和启动时间与本次发布前一致，均healthy；未发起评审、重跑或重置预算。实际完整Compose为`/data/sub2api/deploy`下local、override、zhiyongli、zhiyongli.host四份配置，使用该目录`.env`及`/data/zhiyongli/private/compose.env`；不得直接套用历史runtime env或补加本次有效组合中没有的配置层。当前Worker虽沿用原标签，实际镜像摘要为`sha256:90abd19e29a9ddad933849429d8ab653893bc5fce1c2322c728c11f68e481cb2`，禁止按旧摘要重建。发布回执、只读查询抽样、真实页面验收及尚未完成的切换后Env逐键核对见[0.2.30与审计页联合发布记录](docs/SUB2API_AUDIT_PAGE_FIX_20261218.md)。

2026-12-08 15:25已仅更新主应用至上游0.2.28，来源提交`f4dddd584`；实际二进制、公开接口与Chrome页面版本一致。唯一Worker、PostgreSQL、Redis未重建，3574个评审状态/配置文件及5张智用力表内容摘要保持；模型、评分、预算、检查点和执行窗口不变。本地优化分支及105个原修改文件保持，候选流程未带入生产。主应用与Worker当前env分别登记于上表，不要混用。详见[0.2.28升级与生产验收](docs/SUB2API_UPGRADE_20261208.md)。下述12/5及更早发布为历史记录。

2026-12-05 20:47仅更新唯一Worker，源码提交`b9ec0a394`，修复复合事实的触发引用混入工具回执及发布上下文含NUL字符导致的报告接入失败。20:48原作业2222、2235分别取得Run1706、1707并发布，新增模型请求0，原评分、证据和请求用量保留。20:49数据库实查本周107/107作业完成、107份正式报告published，其中59份有总分、48份观察说明，失败/运行/排队均0；20:50核验Worker健康、调度ready、无暂停及顶层错误。主应用、PostgreSQL及Redis容器保持；当前镜像/env以上表为准。正式报告按人完成即发布，不统一等待周一；本周交付截止仍为12/7 08:00。详见[周评发布修复与验收](docs/ZHIYONGLI_PUBLICATION_FIX_20261205.md)。下述12/3及更早操作为历史记录。

2026-12-03已统一发布sub2api 0.2.27与执行依赖/恢复修复，来源提交`6338c1180`。页面、版本接口、二进制及唯一Worker核验通过，数据库与Redis未重建，原事实、分数、请求用量和检查点保持。56个有来源的第三轮失败作业已登记一次受控恢复，token为`runtime-fix-20261203-6338c1180`，最初等待12/3 23:00原执行窗口。用户随后明确要求即时处理，13:48仅更新唯一Worker至`9a76b659f`，启用精确限定这56个第三轮原作业的一次性白天许可，22:55失效且完成提前收回；49个已完成零来源不重跑。13:50已实查原作业107的第5次执行有19个新模型请求与19份HTTP回执，high、继承6次用量、累计预算100；不是56人已经重新完成。今晚23:00今日增量仍正常接入，详见[单次白天续跑](docs/ZHIYONGLI_DAYTIME_RECOVERY_20261203.md)。真实失败检查点的初始化及目录读取预检通过，新增模型请求0。详见[统一发布与恢复登记](docs/ZHIYONGLI_UPGRADE_RELEASE_20261203.md)。下述12/2部署为历史记录，当前镜像和env以上表为准。

2026-12-02 17:36:45已发布评审方案分层能力，17:42:48独立核验完成。源码提交`df8383111`，应用版本仍为`0.2.25`；只更新主应用与唯一Worker，PostgreSQL和Redis容器保持。未设置新方案选择及生效周，当前仍执行PMJE。103份准备报告、5份程序收尾、队列、日历、调度和请求记录数量保持。详见[分层能力生产发布](docs/ZHIYONGLI_PLAN_RELEASE_20261202.md)。

2026-12-02应用补丁构建曾错误将智用力补丁标识写入应用版本。现已从`feature-zhiyongli`提交`5f8f074ab`构建并正常更新主应用，二进制、公开版本接口、实际Chrome仪表盘及版本详情均恢复`0.2.25`；上游提示`0.2.26`为原有更新信息，本次未升级。当前镜像/env以上表为准。保留192个原前端文件，没有修改后端业务代码、依赖或数据库结构，唯一Worker及数据服务保持。详见[应用版本恢复记录](docs/ZHIYONGLI_APP_VERSION_FIX_20261202.md)。

2026-12-02已仅更新唯一Worker的自动清理版本，当时env为`runtime-retention.env`；原完整Compose与共享日历层后追加`/data/zhiyongli/releases/zhiyongli-retention-20261202/retention.yml`，只设置Worker日志20MiB×3轮转。该次应用、PostgreSQL和Redis未更新。清理在允许窗口的任务之间执行，仅回收当前范围内已完成、被替代且无引用的准备目录和无快照引用的缓存；保留正式周/月、最新准备、待续任务及递归恢复依赖，不按昨天整目录删除。最新状态在`/state/retention-status.json`，明细回执在`/state/maintenance/retention/`保留30天。不得绕过worker/model锁或执行全局Docker清理。详见[数据清理与生产验收](docs/ZHIYONGLI_RETENTION_20261202.md)。

2026-12-02 10:30已更新应用与唯一Worker的夜间故障修复镜像，当时env为`runtime-fix.env`；后续Worker清理版以上表为准。5人程序收尾已接入，第2轮准备103/103完成（50有来源、53零来源），不是103份正式周报告。模型、高推理强度、100次累计上限、评分规则与执行窗口不变；零来源新周期由程序出无数据说明，模型请求0次。详情见[夜间故障修复与验收](docs/ZHIYONGLI_NIGHT_FAILURE_FIX_20261202.md)。下段12/1制品为历史切换记录，不能覆盖本段当前部署。

2026-12-01 16:03 +08:00已切换工作时段合同，调度version4；16:27已追加核验的2027官方日历与共享配置层。17:05将主应用更新为`sub2api:zhiyongli-feature-6204d61b6`，当前env为`/data/zhiyongli/release-private/pmje24-20261201/runtime-menu.env`。Worker仍为`zhiyongli-worker:process-20261201-worktime`，容器未重建；评分、调度、队列与日历均保持。范围证据见[工作时段记录](docs/ZHIYONGLI_WORKTIME_CUTOVER_20261201.md)，当前制品和发布边界见[分支与菜单发布记录](docs/ZHIYONGLI_FEATURE_RELEASE_20261201.md)。

智用力源码已归并并推送至`feature-zhiyongli`。菜单试用名单为`liyu`、`shasp`、`liuwb`，按用户名或邮箱本地段识别；三人显示个人入口，同时具备`admin`角色才显示管理入口。2026-12-01发布前核验`liuwb`为普通用户，因此当前只显示个人入口，本次没有提升任何账号角色。入口实现为`frontend/src/features/zhiyongli/menuAccess.ts`及`AppSidebar.vue`，不替代后端权限校验。

- 底座固定 **Pi 1.6.1**；评审模型固定 **`deepseek-v4.1-flash-local`**，实际请求的推理强度为 **`high`**。
- 保留 PMJE 四维，权重 **25% / 30% / 20% / 25%**，八子项、24 个质量判据。模型判断具体质量并引用证据，程序计算分项、维度、总分和评级。整维缺证不补零，四维齐备才出总分。
- 唯一 Worker、唯一模型执行槽、顺序处理；资源为 **1 CPU、2 GiB、PID48、UID/GID1000、只读根目录**。当前正式执行器每作业累计请求预算上限为 100，已用预算和检查点不因换目录或恢复而清零。
- 成功冻结且来源记录为0的新周期不进入Pi，使用`source_empty`程序完成证明，不生成分数或评级。工具执行超时等程序故障停止自动模型重试；不得直接提高预算掩盖故障。
- 所有时刻使用 **Asia/Shanghai**。工作日 **23:00—次日09:00**、周末全天为可执行窗口；窗口开放后有待办就处理，无待办则待命。09:00 起停止发送新的模型请求，保留检查点，后续窗口续跑。
- 周准备按本周实际法定工作日逐日23:00增量接入，首个法定工作日23:00启动；空周不生成数值评分。最后法定工作日23:00起即可正式评审并自动发布，利用周末完成剩余人员；截止为下一有工作日的周首个法定工作日08:00。本周对应12/7 08:00。错过轮次合并至最近轮次，未完成作业按原检查点继续。
- 月准备为最后法定工作日前的最近周六00:00及最后法定工作日23:00，保留完整自然月封口；次月首个法定工作日交付月总分与评级。月评与周评采用同一工作时段合同。
- 用户页及管理结果页只保留周评分和月评级。首个正式周周期从 `2026-11-30` 开始，首个月周期从 `2026-12-01` 开始；本次没有补评11月或导入本机验收成绩。
- 自动调度与检查点驱动流程运行。首次发布可按用户要求做有限的运行观察；人工持续盯守或逐人修补不作为常态运行前提。

调度与窗口的实现入口：`tools/zhiyongli/rebuild/preparation_cadence.py`、`execution_window.py`、`production_worker.py`。临时白天许可的实际准入由 `bootstrap_window.py`、`bootstrap_window.cjs` 共同校验；某次白天补跑的授权不自动变成以后白天运行的长期授权。

## 取数与调度合同（2026-12-01已生产生效）

用户补充并确认：周评、月评只纳入 **中国法定工作日北京时间08:00—18:00** 的使用数据。法定工作日包含调休上班日，排除节假日及其余休息日，不能仅用周一至周五判断。日内边界为 `[08:00:00, 18:00:00)`；先转换至 `Asia/Shanghai`，再判定日期与时刻。

这是**数据范围**，与前述夜间、周末可执行窗口分别配置。周末可处理已采集数据，不代表周末休息日的使用进入评分。

用户进一步确认：每个工作周的**首个法定工作日23:00**启动，后续各法定工作日23:00继续接入当天08:00—18:00的新增数据；本周评分在**下一个有工作日的工作周首个法定工作日08:00前自动发布**。沿现有自然周分组查询实际工作日期，不硬编码周一；整周无工作日时不启动该周采集、不生成数值评分。此约定替代固定周一启动、周一/周五/周日三轮准备和下周一09:00交付。每日增量处理不生成日评分。详见[新口径与实施要求](docs/ZHIYONGLI_WORKDAY_SCOPE_20261201.md)。

工作时段范围与v4调度已实施。范围版本`process-worktime-20261201.1`；切换时新参评账户103个，旧范围27/102和1377请求账簿独立保留，不能当作新范围完成数。旧一次性白天许可已结束，暂停标记已解除，新范围从12/1 23:00正常窗口接入本周已结束工作日的数据，不继续旧白天补跑。

工作日历版本、时区、日内边界已绑定至来源范围合同及其身份。采集、索引、取证、缓存接入和最终报告须使用一致范围；已经冻结的旧批次保留，另建有来源关系的范围修订。历史JSON内嵌消息不能仅因在08:00—18:00的请求中再次出现，就被当成该时段发生的新行为；时间依据及可证明范围须如实保留。历史重传在模型读取和事实验证中标为`context_only`背景，禁止登记成本时段新行为。共享日历文件为`backend/internal/zhiyongli/process-calendar.json`，已核覆盖2026及2027全年。2027依据国办发明电〔2026〕10号；应用与Worker均通过`ZHIYONGLI_PROCESS_CALENDAR=/run/zhiyongli/process-calendar.json`读取宿主`/data/zhiyongli/private/process-calendar.json`，有效SHA256为`9f265afa65b4203f388b20408c1f9ac9bad53e4683a9a0a2129ebc1e5fb16140`。生产Compose须在原组合后追加`/data/zhiyongli/releases/zhiyongli-worktime-calendar-20261201/calendar.yml`（仓库模板`deploy/zhiyongli-process-20261130/calendar.yml`），不能漏掉日历配置层。后续变更须同步应用与Worker、保留旧版本与回执；不猜测尚未登记年份的工作日。

## 状态含义与排查入口

- 2026-12-03 09:39实查：11/30周第三轮105账户，49零来源完成、56有来源需处理。默认执行快照漏带`plan`运行源码，恢复另遇`execution-policy.json`冲突；同日已发布修复并为56人登记恢复；用户后续要求即时处理，13:48按单次56人第三轮白天许可启动。详见[12月3日修复原因](docs/ZHIYONGLI_RUNTIME_FIX_20261203.md)及[发布与恢复回执](docs/ZHIYONGLI_UPGRADE_RELEASE_20261203.md)。旧失败目录、错误和累计账簿保留，核对后续新attempt与恢复登记判断是否发生新故障，不重复授权或重置预算。
- 12/2五人收尾修复位于`/state/repairs/finish-20261202/<user_id>/`，`finish-replay.json`绑定真实Pi收尾调用、原判断及原累计100次，新模型请求0。原`run-state.json`仍保留历史失败状态；当前准备完成以队列、`production-state.json`指向的修复目录和验签报告共同核对，不能单凭旧`budget_exhausted`判为当前失败。旧错误已归档至该修复根目录的`acceptance/<user_id>/`，未删除历史证据。
- 新观察入口按范围版本筛选队列；`participants_at_cutover`是切换时账户数103，实时账户名单以当次实际调度为准。`new_scope_account_period_entries`是新范围账户/周期队列项，`completed_round_distribution`按已完成准备轮次统计，均不是用户任务数或正式总分人数。旧`participants/completed`仅保留为历史快照。
- `requests` 是评审模型请求发出次数，不是员工原始请求数或任务数，也不单凭此数判断全部请求成功。
- 周中准备的进度在 `preparation-queue.json` 和 `preparation/<周期>-r<轮次>/<user_id>/`；管理页正式 jobs 列表为空，不代表准备流程未运行。
- 准备错误在 `preparation-errors/`，顶层错误在 `worker-error.json`；按用户目录内 `production-state.json` 指向的执行目录检查 `run-state.json`、`http-*.json` 和 `launch.log`。存在恢复时也核对历史 `attempts/`。
- `daytime-once.json` 文件存在不等于当前许可有效，须核对有效期、scope、周起点、目录及实际准入逻辑。
- 运行数字和资源读数必须带采样时间；准备完成与正式周/月报告完成分别汇报，历史快照不冒充当前状态。

## 接手资料与历史边界

先读 [工作时段切换记录](docs/ZHIYONGLI_WORKTIME_CUTOVER_20261201.md) 和 [生产发布记录](docs/ZHIYONGLI_PRODUCTION_RELEASE_20261201.md)。[12月1日交接清单](docs/ZHIYONGLI_DSH_HANDOFF_20261201.md)保存旧补跑历史，T0已完成，旧102人白天任务不再接续。后者虽然沿用 DSH 文件名，也适用于其他 Codex/Agent 接手。

[11月30日发布就绪审查](docs/ZHIYONGLI_RELEASE_READINESS_20261130.md) 保存本地32项验收和容量证据，其中“尚未上线”“周二首轮”等是当时历史状态。更早手册中的旧权重、80次额度、22:00窗口、日评分及仅限本地阶段，也不能覆盖后续用户确认和当前有效实现。

2026-12-01 已经完成原智用力旧评分备份及授权清理，原始 AIHub 审计数据保留；接手时不再次清理旧表。当前运行如已启动，应沿用现有作业和检查点；观察命令不等于启动命令，不重复执行发布包 `start.py` 来“接手”。

进度、单次授权和交接待办写入对应执行记录；主机入口、部署布局、固定业务配置或调度规则发生正式变更时，同步维护本文件，避免新会话重复猜测。

## 评审方案扩展（2026-12-02）

本轮新增可替换方案入口，默认PMJE配置保持。方案维度数量由作者声明，页面动态展示，不限制为四维。规范见[方案包接入规范](docs/ZHIYONGLI_PLAN_CONTRACT.md)，实现位于`tools/zhiyongli/plan/`、`rebuild/plan_agent.py`和Go的`process_plan*.go`；作者Skill在`skills/zhiyongli-review-plan/`。开发验收与交付索引见[本地验收记录](docs/ZHIYONGLI_PLAN_ACCEPTANCE_20261202.md)，后续生产发布状态另以实际发布记录为准。

应用与Worker使用同一只读方案登记目录。只有显式配置`ZHIYONGLI_REVIEW_PLAN`、`ZHIYONGLI_PLAN_EFFECTIVE_WEEK`及`ZHIYONGLI_PLAN_REGISTRY`才选择新自动周期方案；旧作业继续使用原规则，不能改绑检查点。方案包不执行任意脚本；超出内置计算能力的算法须登记适配后验收。分层能力已发布，当前未启用其他方案；不得从新增入口推导切换正式评分方案或重启生产的授权。
