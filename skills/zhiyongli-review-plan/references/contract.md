# 智用力评审方案接入规范 v1

本规范约束可替换的评审业务；采集、法定工作日08:00—18:00来源范围、23:00执行窗口、周/月封口与交付时刻沿用公共服务。Pi 1.6.1、deepseek-v4.1-flash-local/high、单执行槽和原请求预算保持。

## 方案包

包目录包含`plan.json`、`说明.md`和`examples.json`。需要专用算法时声明已登记算法标识，不执行包内任意脚本。作者提供方案，管理员登记可执行版本，作业冻结使用版本；三者是独立状态。

`plan.json`包含format_version、id、version、name、purpose、status、dimensions、items、facets、levels、scoring、review、report、provenance、decisions。所有计分数字使用十进制或有理数字符串，程序使用精确分数计算，显示采用一位小数四舍五入。

- dimensions按方案声明，一项或多项，每项code/name/description/weight；code为独立标识，名称和语义由作者定义，维度权重合计1。
- items定义code/dimension/name/criterion/weight；每个维度至少一项，维度内子项权重合计1。
- facets定义code/item/name/criterion/weight/anchors；每个子项至少一个判据，判据权重合计1，anchors须覆盖全部表现等级。
- levels定义整数id、name、score；至少两个等级，分值0—100且递增。等级编号和分值映射由作者定义。
- scoring声明algorithm、task_aggregation、facet_aggregation、dimension_aggregation、missing_dimensions、minimum_coverage、critical_levels、weekly、monthly、ratings。v1内置算法为hierarchical-v1：任务支持mean/median/minimum，判据和子项支持weighted_mean/minimum；低等级传播由critical_levels声明。周/月均重新汇总本期证据，不平均已展示的周总分。
- missing_dimensions可为require_all或covered_weight；后者按明确minimum_coverage门槛处理，缺证不补分。ratings按min从高到低声明label，必须覆盖0分。
- review给出instructions、evidence_requirements、max_tasks_per_item；只允许使用平台可见、已读取并核验的原文事实。技术失败保持执行失败状态，不改成个人低分。
- report给出summary_instructions、evidence_instructions，指导报告说明分数与依据；报告页面采用统一报告结构。
- provenance记录相对来源path、sha256、section；decisions记录id、question、proposal、status。待作者决定内容必须为pending，不能擅自确认。

status为draft或ready。draft允许保留待决定事项，只能用于明确标记的本地试评；ready要求没有pending决策且样例验证通过。系统只导入已经登记且摘要一致的ready包。包文件摘要、作业快照、报告身份、执行回执一起绑定，检查点不得替换方案。

## 语义和结果

AI逐任务判断state（scored/unobservable/not_applicable）、level和reason，并引用同一任务已保存的本人事实及情境事实；程序计算判据、子项、维度、总分和评级。页面展示方案名称与版本、各维度名称、判据依据、缺证和计算结果。空来源返回无数据说明，不生成分数或评级。

现有PMJE作为默认兼容适配器保留原合同、规则正文及算法；没有方案快照的旧作业继续走原入口。新方案在独立目录执行，原始数据可共享，评价、检查点、请求账簿和结果不能混用。

## 作者验证

Skill先盘点来源，输出缺口清单及追溯位置，再形成候选包。维度数量、算法适配、缺证政策、子项权重或评级口径的变更都应显式解释。维度数量由方案决定；页面动态展示，不合并、不凑空维度、不丢弃原评价内容。

examples.json包含有依据表现、缺证、不适用及周/月计算的可重放样例，预期分数由作者或可核算公式给出。结构和算分验证证明可执行，不冒称语义准确性或独立复核已经通过。

## 登记、选择与恢复

作者侧命令不连接生产。`python3 tools/zhiyongli/plan/cli.py`不适合作为直接文件运行入口，应使用`python3 -m tools.zhiyongli.plan.cli`，或分发Skill内的`scripts/plan.py`。

```sh
python3 -m tools.zhiyongli.plan.cli validate <方案目录> --ready
python3 -m tools.zhiyongli.plan.cli register <方案目录> --output <本地登记目录>
```

登记先校验来源文件摘要和样例；同ID/版本正文不同必须升级版本，不能覆盖。登记文件用完整规则身份的SHA256命名。应用和Worker共享只读`ZHIYONGLI_PLAN_REGISTRY`，新的自动周期由应用的`ZHIYONGLI_REVIEW_PLAN=plan:<id>@<version>`与`ZHIYONGLI_PLAN_EFFECTIVE_WEEK=YYYY-MM-DD`选择，生效周必须是周一。这里的周一是自然周归组边界，实际采集启动、封口与交付仍按法定工作日计算。月评按自然月起点选择方案；生效日期之前的周/月仍使用默认PMJE，既有作业不改绑。未配置新方案时沿用默认PMJE；部署分层能力与启用新的评分方案分别操作。

Worker按job.rules_version冻结`review-plan.json`，准备队列与目录带方案身份摘要；正式作业仍由唯一Worker领取并共用原模型锁、窗口、累计预算。恢复复制同一方案快照；登记正文或身份发生变化就拒绝继续，不清零预算。采集原始缓存可共享，已核同人同范围事实在逐字核对后可复用，判据、分数及评级不继承。旧PMJE报告与恢复入口保持原合同。

方案全文分页交付给Pi，未实际收到全部页就不能保存判断。包只提供声明数据，不执行包内脚本；v1只接受`hierarchical-v1`已列出的汇总方法。主判题准入、条件封顶、独立盲复核等超出当前能力的设计必须登记业务适配并完成验证，不能只把新算法名字写入包就宣称可运行。

维度数量没有四维业务限制。为控制JSON及工具负载，当前每类层级最多128条、包JSON最多2MiB、每项最多4个代表任务，属于当前服务容量边界。1/2维使用能力条，3—8维使用雷达图，更多维度使用能力条，避免标签重叠。页面按显式dimension_code归属新方案子项，不按编号前缀猜测；旧报告继续沿原展示合同。

`critical_levels`表示判据出现该等级时，必要缺口沿子项及维度传播并取适用结果最低值；总分仍按维度权重汇总。缺证判据不进入平均分，不适用不补分；覆盖说明与表现分数分开。覆盖门槛是作者声明的维度权重门槛，并不证明语义准确率。
