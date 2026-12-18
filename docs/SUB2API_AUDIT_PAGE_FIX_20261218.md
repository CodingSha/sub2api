# AIHub 0.2.30 与 LLM 请求审计页联合交付（2026-12-18）

## 范围与状态

用户要求审计页修复与上游 0.2.30 一起提交发布，不单独上线；后续明确要求发生产。上游 `v0.2.30` 来源提交 `bbdd6de93857a7c3c1a678488f9a963ba4406896` 已合入 `feature-zhiyongli`，合并提交 `f1a3bdcd5`。修复提交 `bc86070fd8dc3fe3f5622bd065f2617d11050148` 已推送 origin，`git ls-remote` 核对一致。2026-12-18 15:46:29（Asia/Shanghai）主应用发布回执为 `published`，二进制、公开版本接口及正式域名控制台均已核验为 `0.2.30`。

## 根因与改造

- 原窄列工具栏把平台选择项挤压，原生下拉箭头占据文字空间。指标改为独立整行，筛选保留可读宽度；平台框使用 `appearance-none`、40px右留白和距右12px的独立箭头。
- 原列表逐页读取完整会话正文，再在前端解析；一个会话可能积累上千轮。列表新增 `summary_only=true`，SQL直接投影空正文，不读取正文后再清空。选中行才以主键 GET `/api/v1/admin/audit/:id` 读取详情，详情错误与列表错误独立。
- 原查询先精确 `COUNT(*)`，百万行模糊搜索时总数会阻塞列表。页面现在发送 `skip_count=true`，只多取一条判断 `has_more`；未统计的 `total/pages` 明确为 null，展示“第N页”而非虚构总数。精确总数由用户按需触发 `/api/v1/admin/audit/count`，独立加载、取消和错误状态，不阻塞列表或翻页。
- 旧调用方不传新参数时仍保留完整正文与精确分页，不改智用力来源采集合同。页面摘要查询最多100条、20秒超时；按需统计15秒超时；原正文列表调用不增加新超时。
- 对旧表允许NULL的元数据列加COALESCE，避免扫描到NULL时字符串转换失败。这是兼容性防护，不代表已取得生产偶发错误的完整日志根因。
- 文本筛选300ms防抖，等待期间立即取消并使旧请求作废；列表、详情和统计分别校验请求身份，防止旧响应或错误覆盖新筛选。重置只查询一次，翻页后改条件回首页，卸载取消请求。
- 根工作区高度适应 AppLayout 64px顶栏及响应式边距，`100dvh`有`100vh`回退，整体最小560px；表格和详情独立滚动，分页固定在卡片底部。
- 加载遮罩为滚动容器的兄弟节点，覆盖整个表格可视区，不插在数据上方或随滚动丢失；`aria-busy`和`inert`阻止操作旧数据，加载时不显示空结果。

## 数据库发布注意事项

2026-12-18 14:35左右通过既有Termius生产连接只读检查：审计表估算2,826,111行、总占用25GB；`pg_trgm` 1.6已安装。这是统计估算，不是当前精确行数。现有索引按created_at或单updated_at，缺少稳定排序及平台复合索引。

- `255_optimize_llm_audit_listing_notx.sql` 使用两条幂等并发Btree建索引：`(updated_at DESC,id DESC)`、`(platform,updated_at DESC,id DESC)`。不使用事务内普通建索引。
- `deploy/llm-audit-search-indexes.sql` 是生产受控的独立发布步骤，需核对扩展、磁盘及负载后执行，不能包事务；对原有七个搜索元数据列建立多列GIN trigram索引。不索引正文，不改变ILIKE子串匹配语义，不把可选扩展能力变为所有环境启动前提。
- 大表索引应在旧应用仍提供服务时完成并核实valid，再切换主应用，避免把大表构建时间全部放入启动停机窗口。短于三字符、极宽泛或深页OFFSET查询仍可能较慢，不宣称所有查询固定毫秒级。
- PostgreSQL依据：[trigram索引](https://www.postgresql.org/docs/18/pgtrgm.html)、[多列GIN](https://www.postgresql.org/docs/18/indexes-multicolumn.html)、[并发建索引](https://www.postgresql.org/docs/18/sql-createindex.html)。

## 验证证据

- 前端全量回归：418个文件、3500项通过；其中本轮审计接口/页面12项通过，覆盖摘要详情拆分、延迟响应、取消、防抖、重置、翻页、卸载、统计失败与加载层。
- `npm run typecheck`通过；`git diff --check`通过。
- 干净源码独立副本的前端生产构建通过，随后 `build_app.py` 联合构建通过；构建前后Git工作区干净，嵌入版本0.2.30、提交bc86070fd。仅存在上游既有大chunk警告，不视为构建失败或本轮性能验收。
- 后端六包定向回归通过：repository、handler/admin、server/middleware、service、server/routes、migrations。覆盖摘要SQL投影、旧正文合同、轻量分页无COUNT、详情及缺失、并发迁移规范、上游视频读路由及复合路由。
- 后端新增HTTP合同测试覆盖默认精确分页、新版null总数/has_more、独立统计及参数错误；完整 `go test -tags=unit ./...` 退出码0，全部通过，包括service、路由、迁移和智用力模块。
- 内置浏览器使用真实AuditView和等效AppLayout框架、模拟数据独立验收，不连接生产API：1366×768与1920×1080文档宽高均等于视口，工作区底部分别736/1048，分页首屏可见；长平台选项、加载遮罩、按需统计时翻页、空结果、重置、暗色主题均实测。统计数字2842510完整显示，DOM宽77/scrollWidth77。
- 初版隔离验收入口曾因未替换AppLayout而有初始化错误，修复后重载验证；不能把历史Console记录称为全程无错误。
- 详情当前仍按整会话读取，前端只渲染最近10轮并逐批展开；本轮没有实现服务端按轮分页。此次组件模拟验证不能替代生产大正文的真实耗时验证。

## 边界

只升级主应用及审计索引；不重建唯一Worker、PostgreSQL、Redis，不改变评审模型、评分、预算、来源、检查点或执行窗口。保留原AGENTS.md修改及outputs。正式构建须从已推送的feature-zhiyongli干净源码执行build_app.py，全部重型制品和缓存存SSD。

本轮已按共用清理脚本预览并删除5个临时组件验收入口，释放3183字节；交付前再次预览和执行清理，新增删除0项、释放0字节。正式测试、原有outputs、AGENTS.md原有修改及SSD私有回执保留，无失败项。

## 发布前实时基线与历史暂停点

14:50—14:58通过既有Termius连接观察，主应用仍为0.2.29镜像摘要 `sha256:a38c3f47ec200e1667cfc1c1518692e9858b28ee41e325ecde9433ea15291f74`。完整Compose由生产容器标签确定，使用 `/data/sub2api/deploy` 下四份local/override/zhiyongli/zhiyongli.host配置和两份既有env文件。当前有效环境与运行中主应用逐键比较无变化。发布前容器检查和完整配置备份保存在受保护的 `/data/zhiyongli/release-private/aihub-audit-20261218`，未输出凭据值。

实时Worker镜像摘要为 `sha256:90abd19e29a9ddad933849429d8ab653893bc5fce1c2322c728c11f68e481cb2`，与旧文档不同；本次以实时容器为保留基线，不使用旧文档镜像重建Worker。Worker、PostgreSQL、Redis均healthy。

早期生产终端出现本轮之外输入及命令拼接，曾暂停上传、索引和切换。用户后续明确“得发生产”，恢复既有Termius连接后完成以下实际发布；本段暂停是历史过程，不是当前发布状态。准备脚本曾因字符串转义失败退出，修正并编译检查后重新启动；失败日志保留，没有把早期失败称为索引成功。

## 已就绪制品

SSD任务目录：`/Volumes/Gary SSD 1T/CodexWork/private/zhiyongli/aihub-audit-0.2.30-20261218`；正式制品在 `runs/release-package`，构建回执在 `receipts`。SSD UUID已核对为项目登记值。Linux/amd64 ELF二进制SHA256：`397c55376356dc5b6fa586978e7fd67546d65680ae0f5a06a1a289ada3c441cb`；build.json SHA256：`3645813dcc61c809835bc460f921cae42a1030bd7b5e9da16ffd95ec961ffbae`；压缩上传包SHA256：`290e1af84837e827dbda656851b1bb9057ccd5cc46458a4776f105741df0d111`。

Dockerfile使用真实APP_VERSION/APP_COMMIT核验实际二进制版本；七份上传文件在生产逐项 `sha256sum -c SHA256SUMS` 全部OK。生产镜像构建使用原应用镜像作为基础、`--network none`，没有更换基础运行环境。

## 实际生产发布与回退

- 发布目录：`/data/zhiyongli/releases/aihub-audit-20261218`；完整容器、配置备份、准备/切换日志及JSON回执在受保护的 `/data/zhiyongli/release-private/aihub-audit-20261218`，不提交私密环境或原始审计正文。
- 15:43:32索引准备回执为 `ready`。三条索引独立核对均 `indisvalid=true`：排序Btree约86MB、平台Btree约110MB、搜索GIN约566MB；这是该次采样大小。并发建索引会话设置5秒锁超时、30分钟语句超时、128MB维护内存、并行维护最多2个Worker，不修改数据库全局参数。
- 15:45:50开始切换，15:46:29完成健康、版本、摘要及受保护容器核验；没有触发回退。镜像 `sub2api:0.2.30-audit-bc86070fd`，实际digest `sha256:f70ceb163ef3de38a080b06b73e43c36e5d7866cbd674ef5ab25f6705e436760`，OCI version/revision分别为0.2.30及完整bc86070fd提交。
- 新主应用容器 `921d4fd45bb75699af2994a022ee880244e7c3d9aff653e3720d7f96dddbd80f`，实际二进制SHA256与本地制品一致，`-version`含0.2.30及完整源码提交；宿主8180端口 `/api/v1/settings/public` 的 `data.version=0.2.30`。
- Compose实时配置来自 `/data/sub2api/deploy`：依次local、override、zhiyongli、zhiyongli.host四份配置；env来源为该目录 `.env` 与 `/data/zhiyongli/private/compose.env`。参数数组保存在私有 `compose-command.json`，切换前有效配置与备份无漂移。此次没有按旧文档补入不存在的日历层或切换旧runtime env。
- 将新镜像标记为既有 `sub2api-local:latest`，仅执行保存的Compose参数加 `up -d --no-deps --no-build sub2api`；没有执行 `down`，未更新Worker和数据服务。
- 回退标签 `sub2api:rollback-audit-20261218-bc86070fd` 保留旧0.2.29实际镜像。回退时仅将此镜像重新标记latest，沿原完整Compose仅更新sub2api；新增索引向后兼容，不删索引或恢复整库。
- Worker、PostgreSQL、Redis完整ID、镜像digest及StartedAt与发布前相同，后续独立检查均running/healthy；主应用也healthy。暂停标记不存在，本次没有新增/删除暂停、发起评审、重跑或预算重置。
- 切换后直接比较Docker Env数组返回false；逐键差异核验受原生输入工具异常影响未完成，不能据此断定值有变，也不能未经核验归因为仅顺序变化。切换前完整有效Compose无漂移、镜像Dockerfile不增加ENV，但这不代替切换后逐键比较。

## 生产查询与真实页面验收

生产只读SQL设置10秒语句超时，以实际摘要投影、`ORDER BY updated_at DESC,id DESC LIMIT 21 OFFSET 0`执行EXPLAIN ANALYZE，结果不含员工正文：

| 抽样条件 | 数据库执行时间 | 计划说明 |
| --- | ---: | --- |
| 无筛选首屏 | 0.542ms | 原updated_at索引与增量排序 |
| platform=openai | 0.301ms | 原updated_at索引与增量排序 |
| model包含deepseek | 0.455ms | 原updated_at索引与增量排序 |
| 五字段OR模糊搜索，无匹配探针 | 16.017ms | 新GIN索引BitmapOr |

每项计划另有约3.3—4.1ms规划时间，命令墙钟约69—85ms。以上是有限SQL抽样，不是HTTP或页面端到端耗时；没有上线前对照、不量化提速倍数，也不承诺短词、宽泛词或深OFFSET页始终毫秒级。私有结果在 `query-performance.json`。

正式域名 `https://ai.apsatcom.com` 在同一内置浏览器复用已有管理员登录，无复制Cookie或Token：

- 控制台实际版本v0.2.30；内容审计页加载真实20行列表及自动选中详情。表内万轮会话仍能显示摘要，不为验收读取这些大正文。
- 1280×720下文档尺寸1280×720，分页底部675；1366×768下文档尺寸1366×768，分页底部723，均首屏可见、无页面纵向溢出。
- 选择Claude / Anthropic后原生select实际值anthropic，40px右留白、appearance none；截图确认长文字完整且箭头不贴边。真实筛选返回1条anthropic记录与详情。
- 重置触发新查询时 `aria-busy=true`，旧表内容inert；加载层矩形与整个表格内容区完全一致（494×258），不是插在数据上方。结束后busy=false。
- 重置后下一页真实进入第2页、显示20条；上一页/下一页可操作。按需统计期间显示“统计中…”，表格busy=false、两个分页按钮均可用；本次未留存最终精确总数，不编造统计结果。
- 恢复默认筛选，清除临时视口覆盖；该页采集到的Console error为空。原生截图/输入及首次CDP取证出现工具故障，后续使用同一内置浏览器的页面接口完成上述验收，不将故障称为应用错误或全程无错误。
- 本机浏览器直连私网8180曾超时，正式域名正常；不据直连失败判断生产宕机，不切浏览器绕过。没有覆盖超大完整详情下载耗时、全部筛选组合及生产偶发错误日志根因。
