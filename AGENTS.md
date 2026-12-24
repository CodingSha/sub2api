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

## 智用力当前状态与发布入口

- 当前状态、运行手册和待办统一见 [智用力总览](docs/ZHIYONGLI_CURRENT.md)；阶段梳理见 [12月24日梳理记录](docs/ZHIYONGLI_PHASE_REVIEW_20261224.md)，历史文档分类见 [文档索引](docs/ZHIYONGLI_DOCUMENT_INDEX.md)。不要再把历次验收进度堆叠到本文件。
- 正式源码唯一分支为 `feature-zhiyongli`。候选可在 `codex/` 分支开发；必须先合入、提交推送并用 `git ls-remote`核对，再从干净提交构建。只改Worker时仅更新唯一Worker，绝不顺带部署未验收候选或主应用。
- 唯一Worker `deploy-zhiyongli-worker-1`，Compose项目 `deploy`，宿主状态 `/data/zhiyongli/state/pmje24` 对应容器 `/state`。发布包在 `/data/zhiyongli/releases`，私有配置与备份在 `/data/zhiyongli/release-private`。不得换空状态卷、重置账簿或删除历史PMJE成绩。
- AIHub主应用仍为0.2.30，来源提交 `bc86070fd8dc3fe3f5622bd065f2617d11050148`。主应用与Worker的完整Compose组合及env不同，不能混用；以运行容器标签、逐键有效配置和最新回执为准，不套用旧env文件名。
- 12月24日已把独立v116首发归并并推送 `feature-zhiyongli`，从干净提交 `2d1fd9b50` 仅更新唯一Worker（`v116-feature-20261224`）；09:58核验账簿、历史报告和三个共享服务保持。发布范围是续跑与来源兼容修复，完整“初评—独立复核—裁定”候选仍未验收。准确镜像及本版回退以总览/回执为准，健康不等于全部人员出分。

## 应用构建与版本边界

- 智用力是AIHub模块；规则、Worker或v116标识不得覆盖 `backend/cmd/server/VERSION`、`main.Version`、应用品牌或页面版本。
- 主应用确需更新时，从 `feature-zhiyongli` 已推送干净提交运行 `python3 tools/zhiyongli/build_app.py --output <SSD制品目录> --cache <SSD缓存目录>`；保留原前端资产，记录源码提交与摘要，核验二进制、公开版本接口及实际页面。
- Worker增量镜像须固定准确基镜像、明确复制文件白名单、保存源码与继承层清单；不能用独立分支标签或整个未验收候选目录替换正式制品。回退保留原准确镜像及完整Compose，不回滚数据库或历史报告。

## 当前评审配置与调度

- Pi **1.6.1**；模型 **deepseek-v4.1-flash-local**，实际推理 **high**；不要求共享Local空闲。
- PMJE四维 **25/30/20/25**、八子项、24判据；模型判断并引用证据，程序精确计算。整维缺证不补零，四维齐备才出总分；技术失败不伪装为缺证。
- 唯一Worker、单模型槽、顺序处理；**1 CPU、2 GiB、PID48、UID/GID1000、只读根**。每作业累计请求最多 **100**，恢复或换目录不清零，禁止绕过耗尽预算。
- 成功冻结且零来源的新周期由 `source_empty` 程序完成，模型请求0，不生成数值分或评级。程序故障停止自动重试，不用加预算掩盖故障。
- Asia/Shanghai：工作日 **23:00—次日09:00**、周末全天执行；窗口关闭停止新请求并保留检查点。白天一次许可不延续成永久授权。
- 每法定工作日23:00增量准备，无日分；最后法定工作日23:00起正式周评，按人完成即发布；截止为下一有工作日的工作周首个法定工作日08:00。月准备与完整自然月封口沿现有合同，次月首个法定工作日交付。
- 首个正式周起点2026-11-30、首个月2026-12-01；不补评11月或导入本机验收成绩。周/月报告自动调度，常态运行不能依赖人工逐人修补。
- 自动清理只在Worker/模型锁保护下回收无引用的已替代数据；保留正式周期、最新准备、全部待续及递归恢复依赖。最新回执 `/state/retention-status.json`、明细 `/state/maintenance/retention/`。禁止全局Docker清理。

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
