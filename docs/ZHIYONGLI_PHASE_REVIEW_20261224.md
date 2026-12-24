# 智用力阶段梳理与v116统一发布（2026-12-24）

## 范围与不变项

用户要求整理整个智用力阶段资产，把独立v116首发正式归并feature-zhiyongli、提交推送再发布；不误删文件，不影响AIHub相关服务。本轮不切换未验收的完整候选方案，不清零100次账簿，不修改评分、Pi1.6.1、Local high、资源及夜间窗口，不手工清理生产数据，不自动登记失败作业恢复。

## 源码归并

12/23实际首发来自独立分支codex/zhiyongli-v116-stable-20261223的34ad1cb8f，远端首发分支末尾0f7cd7047是文档补充；并未合入当时feature-zhiyongli的85dad141d。这个发布路径遗漏本轮纠正，不能改写历史说成早已归并。

使用从origin/feature-zhiyongli建立的独立整合worktree进行非快进合并，保留主工作树AGENTS脏改及outputs，不强制覆盖。来源解析冲突明确保留主分支的1—9位小数秒解析，不改原始时间字符串，不借用邻近时间；兼容补丁对未知旧聚合条目的拒绝保持。

生产增量制品只允许覆盖production_runner.py、quality_agent_resume_contract.cjs、stream_source.py，固定12/23准确镜像为基层。其余文件继承基镜像并另列摘要，不把候选Evidence、初评/复核/裁定实现或主应用顺带上线。merged runner保留隔离候选拒绝护栏及已有恢复支持，普通PMJE路径沿原合同。

六份output_limit的真实response均为length，仍缺子项；续跑提示仅强调每次一个子项、简短逐判据说明及及时保存，不改工具、评分正文、实际输出额度或已保存判断。15号7/8且100/100无完整报告，继续如实保留失败，不以新case绕过预算。此提示定向修复不等于六份已恢复成功。

## 说明文件与资产审查

62份智用力说明全文读取、分类并记录摘要；58份历史记录保留全文并加非当前提示。有效规则纠正过期交付时刻，主协作入口由多轮叙事缩为当前合同、来源与风险入口。见[文档索引](ZHIYONGLI_DOCUMENT_INDEX.md)。历史正文和固定文件名未删除。另发现168处旧链接缺件，保留名称与原路径并标明缺件，不用失效链接冒充现存证据；缺件清单已入索引。

SSD任务目录盘点约83GB（采样09:14）：linux-state约38GB、sources约12GB、candidate-validation约3.1GB、cache约28GB、receipts约1.3GB，其他为运行时/日志等。这是盘点值，不是可释放量。约23GB cache/artifacts含正式、回退及历史候选包，保留；不以未发布为由删除失败证据。本轮实际只清理逐文件证明的纯Go编译缓存；字节码仅盘点未删除。结果单列，不能把83GB都叫垃圾。

## 验证与发布回执

### 分支和制品

- 归并提交 `2d1fd9b50769dabbded5610c135d816b7864046b`，双父为原feature的 `85dad141de5633547a1a39325350d0fe2454f041` 与首发分支末尾 `0f7cd70479c22a0e59b5484b5e6b53a91ce598a1`，保留完整历史。已推送 `origin/feature-zhiyongli` 并经ls-remote核对，再从该干净提交导出白名单。
- 生产镜像 `zhiyongli-worker:v116-feature-20261224`，准确ID `sha256:455189368556b064ea11c279b4f1d2cb98b49bdda2341ebfa15943b308dd4499`；OCI revision为上述feature提交，release为v116，scope为feature-production-resume。
- 三份覆盖源码逐份摘要等于提交导出；固定继承基镜像 `sha256:da52fe12e14daf19dab856a064bb98e9e266142bdd998a0bb96e7562c85b299b`。其余运行源码继承该层，不能宣称整个运行文件树等于feature整树；基础quality_agent_contract.cjs、quality_rule.py以及Evidence/Worker主循环摘要保持。
- manifest同时记录feature远端头、继承层、全部覆盖文件和摘要；正式Dockerfile只有三份COPY白名单。分两次相同离线构建，第二次命中本地缓存且镜像ID相同；这不是另一主机无缓存重建验收，也不补称完整候选A–D已通过。

### 验证及生产保护

- 合并后Python定向回归78项通过，Node新作业/续跑/八项收口分流通过；生产镜像另在断网、非root、只读根、1CPU/2GiB/PID48的临时容器完成模块导入、七份运行文件摘要及同一Node分流测试。没有调用模型或挂载生产状态写入。
- 原完整Compose从实际运行容器标签核对；正向/回退渲染除唯一Worker image外完全一致。主应用未改动，未构建或重发前端/主应用，没有数据库迁移。
- 北京时间2026-12-24 **09:49:22**，无运行任务、无模型Node进程、取得唯一模型锁后，仅更新唯一Worker；保护期间临时暂停由本脚本创建并在finally解除。
- **09:58:43复验**：四个容器healthy，Worker重启0；AIHub、PostgreSQL、Redis完整容器ID、镜像及StartedAt均未变；Worker有效env、命令、挂载、资源与安全配置一致。
- 正式jobs和全部preparation内 **11295份**指定状态/账簿/规则/报告文件SHA256前后保持；**87203份**request/response/http文件路径、大小、纳秒mtime保持（不是逐正文哈希）；五张智用力业务表全行摘要保持。未新增模型请求、未重置预算或改成绩。计数是保护文件数量，不是人员或评分人数。
- 调度ready、无pause-new-requests、无worker-error；六份output_limit未登记恢复，耗尽100次的15号未续跑；发布后没有把失败转为成功。今晚每日增量、后续周/月调度合同不变，业务出分效果仍须下一正常周期实测，不能由健康验收替代。

### 回退和证据位置

- 本版回退为12/23准确da52镜像，不是更早72eef镜像。回退镜像隔离导入、配置渲染和专用脚本语法已验证；没有为了演练而实际生产切回。脚本检查当前镜像/空闲/模型锁和账簿，失败自动恢复切换前版本，不回滚数据库或历史报告。
- 生产公开制品及脱敏结果在 `/data/zhiyongli/releases/zhiyongli-v116-feature-20261224/`，含manifest、build、offline-verified、deployed、post-verified；私有环境/容器快照、状态摘要、构建日志与cutover.py/rollback.py在 `/data/zhiyongli/release-private/v116-feature-20261224/`，旧包未改写。
- SSD本轮 `cache/artifacts/v116-feature-20261224/` 保留Git导出源码和manifest；`receipts/phase-consolidation-20261224/production-observed.json` 是按Termius真实输出转录的脱敏摘要，原始生产回执仍在上述主机。逐文件清理清单、原验证日志和执行诊断同目录保留；不把转录声称原文件下载。
- 发布脚本生成第一次因旧源码截取后再次查找args片段报错，发生在写入/暂停/切换之前；修正后只切换一次。后验收粘贴警告先观察核对here-doc再提交，未重复启动作业。

## 清理结果

已仅删除两份12/18旧Go编译缓存：14443文件，2390483126逻辑字节，2440691712分配字节。盘可用空间采样增加2451193856字节，可能含同期其他回收，不等同精确本次物理释放量。无打开句柄、无Go构建，预览后逐文件摘要与时间不变才执行。清理失败0。source.tar、两份二进制、构建与测试日志摘要前后一致；README与trim保留。

共用项目清理脚本预览/执行均为0文件、0字节。其余制品、来源、全部模型请求与失败账簿、检查点、回退包、依赖、Git工作树及主目录outputs全部保留；没有清理生产文件。清理脚本首次用任务子目录查diskutil被拒，未删文件；改用已核卷挂载点后通过。
