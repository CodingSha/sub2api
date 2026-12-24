# 生产来源兼容补丁发布记录（2026-12-21）

> **历史归档，不是当前运行手册。** 本文保留当时的事实、失败和验收边界；“当前/最新/进行中”、临时许可与发布条件均属当时快照，不自动延续。当前状态及有效入口见[智用力总览](ZHIYONGLI_CURRENT.md)，分类见[文档与产物索引](ZHIYONGLI_DOCUMENT_INDEX.md)。不要按本文重启、补跑或清理生产。

## 结论与边界

- 09:50:55（Asia/Shanghai）仅更新唯一 `deploy-zhiyongli-worker-1`，已核验 healthy。
- 源码：`codex/zhiyongli-source-compat-20261221`，`eee8b4bd3e168f9c06df8440cbef65719a8b0bdf`，已推送并以 `git ls-remote --heads` 对齐。
- 新镜像：`zhiyongli-worker:source-compat-20261221-eee8b4bd3`；ID `sha256:72eef184399084dde1149675a8ab59ba38a59f72f065a0106fddc3ab0385946e`。
- 主应用保持 0.2.30；主应用、PostgreSQL、Redis 的完整容器 ID、镜像 ID、启动时间与发布前一致。没有重建、迁移或重启上述服务。
- **这不是 v116 发布**：不切换评分方案，不导入候选结果。Pi 1.6.1、DeepSeek Local high、累计100次预算、资源和执行窗口均保持。

## 根因及修复范围

原任务2490950在来源索引阶段遇到会话聚合中的 `legacy_content` 包装。正式导出不含 `session_scope`，不能用该字段识别会话。按生产者已有契约，用多请求及会话标识识别聚合，仅还原可证明的一条标准审计记录；保留原 request_id、带时区时间、正文和原包装位置。未知或不完整包装显式阻止模型及发布，不猜测时间。

完整只读形态扫描覆盖原748条记录、880331898字节：2个包装全部可还原，未知聚合项0，原文件不变。两条记录均在18点后，不能按外层17点时间算作工作时段新行为；没有删除正文NUL或更换来源。

只修改运行时 `stream_source.py`、`evidence.py`、`production_worker.py`；测试另有 `test_stream_source.py`。补丁基于生产源码 `bc86070fd` 回移，不带入 v116 候选实现。生产基线定向53项、集成40项分别通过；首次集成因本机缺psycopg失败，补齐固定版本后复验通过，失败证据保留。

## 构建及切换证据

- 从准确现网镜像 `sha256:90abd19e29a9ddad933849429d8ab653893bc5fce1c2322c728c11f68e481cb2` 继承，仅 COPY 三份运行源码，离线构建。
- 制品归档25199字节，SHA256 `f37e0a302eb0123e9eef743043e7f411a2ec6c9db320a949b48ce737c856f07a`；传输后重新核对。
- 无网络、无生产卷、1CPU/2GiB/PID48、只读根、UID1000 的一次性检查确认三份源码摘要及语法一致；镜像继承的入口、命令、环境、用户和健康检查保持。
- 复用 Worker 原有五份 Compose 和 `runtime-publication-20261205.env`，显式选择既有 `zhiyongli` profile。首次 staging 因漏选该 profile 而未找到服务，在构建或切换前停止；没有重复解包或删除检查点。
- 渲染前后 Worker 除 image 外完全一致；切换前后17项有效环境变量逐键一致，资源、挂载、网络模式、日志、重启策略、只读及安全配置保持。
- 切换命令只对 Worker 使用 `up -d --no-deps --no-build --pull never`。切换时白天窗口关闭、模型槽空闲、Worker无子任务。
- 切换后74个受保护原任务JSON摘要保持；经正式页面恢复2490950后仍保持。新增模型请求0。

## 原任务恢复及尚未验收的内容

09:51:29仅通过已有Chrome管理员“恢复校验”提交原任务2490950一次；页面显示“等待恢复”。09:54:41只读数据库查询确认它是 `queued/resume_requested`，原重试记录 attempts=3 未重置。

同期2490932已完成；2490942等待窗口，2490951、2490979等待恢复。全局 running=0、queued=4。**来源索引尚未续建、原任务尚未重新完成**，须由既有 Worker 在正常夜间窗口处理，不能把扫描通过、恢复登记或容器healthy当成评审成功。

生产四条原任务及本周正常准备优先。2179仍未领取、未启动，候选请求0；只在本次授权的12月21日23:00至22日09:00且生产全准入无竞争时领取。夜间观察须按12月21日当前应到准备轮核对全部参评账户，不能复用上周已封口的探针。A未通过不启动B；旧C、D证据不能代替新链路验收。

## 回退入口

- 操作包：`/data/zhiyongli/releases/zhiyongli-source-compat-20261221`。
- 私有回执与原容器快照：`/data/zhiyongli/release-private/source-compat-20261221`，不得输出其中凭据。
- 原镜像已绑定 `zhiyongli-worker:rollback-20261221-90abd19e`，准确ID见上述基镜像；同包 `rollback.yml` 仅覆盖 Worker image。
- 复用私有 `compose-command.json` 中已核验的完整命令，追加 `-f <操作包>/rollback.yml up -d --no-deps --no-build --pull never zhiyongli-worker`；仅在合法停止点及模型槽空闲时执行，再核对环境、资源、旧镜像及其他三个容器不变。不得使用主应用的另一套Compose组合。
- 已准备并核对回退镜像、覆盖层与私有快照，**本次没有为了演练再次切回生产**，不宣称已完成生产回退演练。

## 证据存放与清理

本机证据在指定SSD任务根 `receipts/v116-production-recovery-20261221.y8UXUm/`：包含源码测试、真实形态扫描、制品及 `production-compat-deployment.json`。部署回执由已观察到的Termius输出及Chrome业务状态转录，标记了来源，不冒充机器导出的回执。

共用产物清理脚本预览及执行删除0个文件、释放0字节；当前来源、账簿、失败排障证据、回执和构建缓存仍被后续续跑引用，予以保留。主工作树原有修改不动。
