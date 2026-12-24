# AIHub应用版本恢复

> **历史归档，不是当前运行手册。** 本文保留当时的事实、失败和验收边界；“当前/最新/进行中”、临时许可与发布条件均属当时快照，不自动延续。当前状态及有效入口见[智用力总览](ZHIYONGLI_CURRENT.md)，分类见[文档与产物索引](ZHIYONGLI_DOCUMENT_INDEX.md)。不要按本文重启、补跑或清理生产。

## 问题与根因

用户12/2反馈生产仪表盘侧栏显示`vzhiyongli-runtime-fix-20261202`。实际生产二进制`-version`和`/api/v1/settings/public`均返回模块补丁标识。源码`backend/cmd/server/VERSION`未被改写，仍为`0.2.25`；`feature-zhiyongli`在`37c298fb2`已合入上游0.2.25。本次错误来自临时Go构建参数覆盖`main.Version`，不是页面自行选择了镜像标签。

先前发布仅检查二进制能输出版本、容器健康、前端静态文件一致，未核对版本语义及实际页面，因此没有发现此问题；将这类检查称为“版本检查通过”不足以证明版本正确。原生产二进制还显示commit、built为unknown，镜像OCI提交标签继承旧基底提交。此次一起修正真实构建身份。

## 变更与边界

- 在`feature-zhiyongli`提交并推送`5f8f074ab85cf2b008959e5f4f57888bafa53721`后，从干净源码构建；该提交是本次应用制品的源码身份。
- 新入口`tools/zhiyongli/build_app.py`不注入`main.Version`，直接使用编译器嵌入的源码VERSION；记录真实提交、构建时间、二进制摘要及前端文件摘要。
- `Dockerfile.app`在封装时校验二进制实际版本与提交，OCI标签同步真实版本、提交和源码仓库。镜像标签、智用力规则版本和Worker版本各自保留，不覆盖应用版本。
- 本次没有修改后端业务代码、前端源码、依赖或数据库结构；保留前次生产的192个嵌入前端文件。现有应用BuildType仍为source，没有启用上游自动替换行为。
- 只正常更新主应用容器；保持现有唯一Worker、PostgreSQL、Redis、工作日历、队列、调度、日志配置层和评审状态。正常应用更新有短暂容器切换，不能将其描述成完全没有服务切换。

## 发布前验证

Go交叉构建通过；新Linux/amd64二进制输出`Sub2API 0.2.25`，commit为`5f8f074ab85cf2b008959e5f4f57888bafa53721`，built为真实构建时间。192个原前端文件逐一存在于旧生产二进制中，新构建使用完全相同的文件。新增镜像版本门禁已实际拒绝旧错误版本二进制，正确版本通过。

应用镜像`sub2api:0.2.25-zhiyongli-5f8f074ab`；镜像config摘要`sha256:9ad0af29e50b6c578776eac3309576a00a31a16d0ecfa68090e13152e88860b4`；二进制SHA256`c7bcb551be8dfc9b99aa6a9b97eec9f346db020c0a2d0c6cd761e3fe6f8a34e8`。传输包SHA256`e11e5878dfb34db079d5f2b594e5e0f3d0b5ab9a3f49a8063c307d6817a41c49`。

## 生产核验

2026-12-02 13:02:56 +08:00生产独立核验通过。主应用正常更新为上述镜像，运行env为`/data/zhiyongli/release-private/pmje24-20261201/runtime-version.env`；原完整Compose（含共享calendar和retention日志层）只有应用镜像字段变化，唯一Worker、PostgreSQL和Redis容器ID未变，队列/调度/工作日历摘要保持。

二进制实际SHA与本机清单一致；`-version`、公开配置接口返回0.2.25，OCI真实提交及应用版本一致。Chrome现有生产仪表盘刷新后侧栏实际显示`v0.2.25`，版本详情同为`v0.2.25`，原仪表盘数据正常加载，控制台错误0。详情提示上游最新`v0.2.26`，这是既有更新机制；本次未升级上游，也未改写该提示。

103份当前准备报告和5人程序收尾链全部验签，报告集合摘要与修复前一致，原请求文件数量保持；唯一Worker健康，无当前worker-error，白天模型准入仍为false，新增评审模型请求0，自动巡检继续保持暂停。

生产回执在`/data/zhiyongli/releases/zhiyongli-version-20261202/{deploy-result,final-result}.json`，已取回SSD的`CodexWork/keep/zhiyongli-version-fix-20261202/version-final-20261202.json`，页面验收摘要保存同目录`browser-acceptance.json`。回退使用原完整Compose及`runtime-retention.env`仅恢复旧应用镜像，不回滚Worker、数据库或评审状态。此次重复上传脚本包已清理，必要镜像与回执保留。
