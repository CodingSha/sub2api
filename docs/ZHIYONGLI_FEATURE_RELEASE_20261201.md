# 智用力重构归并与三人菜单发布

> **历史归档，不是当前运行手册。** 本文保留当时的事实、失败和验收边界；“当前/最新/进行中”、临时许可与发布条件均属当时快照，不自动延续。当前状态及有效入口见[智用力总览](ZHIYONGLI_CURRENT.md)，分类见[文档与产物索引](ZHIYONGLI_DOCUMENT_INDEX.md)。不要按本文重启、补跑或清理生产。

## 源码归并

本次将`codex/zhiyongli-rebuild-20261127`的周/月评审重构、工作时段合同、首工作日调度、Pi执行链路和新版报告归并至`feature-zhiyongli`。保留目标分支既有的三次菜单范围修订，再按本次授权开放个人入口。

- 重构提交：`447364ce8`。
- 归并既有菜单历史：`46943f081`。
- 菜单修订及应用制品提交：`6204d61b6dd1470772b5e19fc42baa8bc37a3fbb`。
- 远端：`github.com/CodingSha/sub2api`，`feature-zhiyongli`；已推送并回读一致。

## 菜单规则

试用名单为`liyu`、`shasp`、`liuwb`，用户名或邮箱本地段匹配，忽略大小写及两端空白。名单内账户显示个人智用力入口；同时具有`admin`角色才显示管理入口。名单外账户保持隐藏。菜单可见性不替代后端既有权限校验，不修改任何账户角色。

发布前生产只读核验：`liyu`（28）与`shasp`（1）为管理员，`liuwb`（63）为普通用户。因此当前前两人显示两个入口，`liuwb`只显示个人入口；以后具有管理员身份时管理入口自动显示。

## 发布边界与验证

本次仅更新`sub2api`主应用，保留原PostgreSQL、Redis和唯一评审Worker。评审模型/high、评分规则、权重、工作日历、调度配置、准备队列和检查点均不修改，不触发重评。

主应用镜像为`sub2api:zhiyongli-feature-6204d61b6`，对应上述已推送提交。制品保留在本机SSD的`CodexWork/keep/zhiyongli-feature-release-20261201`；生产发布目录为`/data/zhiyongli/releases/zhiyongli-feature-menu-20261201`。操作脚本先校验制品及发布前状态，只执行`up -d --no-deps --no-build --pull never sub2api`，健康失败时仅回退主应用。

前端菜单资格及智用力页面定向回归共91项通过，发布构建（含类型检查和3项语言键检查）通过。Linux/amd64镜像二进制版本检查通过。测试环境存在已有的局部翻译键告警；构建存在Browserslist及资源体积提示，均未导致失败。

## 生产最终回执

2026-12-01 17:05:08 +08:00主应用健康更新完成；17:08:46最终检查通过。新运行env为`/data/zhiyongli/release-private/pmje24-20261201/runtime-menu.env`，完整Compose组合仍为原应用配置、v11的Worker配置及images层、共享日历层，只替换env中的应用镜像。后续部署不可漏掉日历层。

Worker、PostgreSQL、Redis容器ID与发布前完全一致，调度及准备队列摘要不变；日历SHA256仍为`9f265afa65b4203f388b20408c1f9ac9bad53e4683a9a0a2129ebc1e5fb16140`。实际自动调度在应用重启后再次返回`ready`，Worker健康、无错误文件，暂停为false、白天许可为false。生产只有一个智用力Worker，没有新建测试容器。17:07采样为CPU0%、内存36.04MiB/2GiB、PIDs2；仅代表该时刻，不能作为峰值。新范围仍等待23点，不能将本次发布视为全员周评分已经完成。

Chrome真实liyu管理员会话验证：个人入口和管理入口可双向导航，周评分及月评级切换正确，管理页正常显示当前0份结果。桌面截图中两个入口与相邻使用记录、内容审计等条目保持相同图标尺寸、行高、缩进和选中反馈，Beta标记沿用原样；控制台无error/warn。没有代其他账户登录；shasp和liuwb的菜单边界由生产角色核验与单元测试覆盖，不声称已逐人完成真实会话验收。

最终脱敏回执本机保留为`menu-release-public.json`，生产原件为`/data/zhiyongli/release-private/pmje24-20261201/menu-release.after.json`。独立核验命令首次假定错误文件必然存在，遇到`FileNotFoundError`；按错误文件不存在即无错误记录的真实契约修正后通过。这是核验脚本差异，没有导致评审失败或重启Worker。

生产重复上传包与发布目录逐文件摘要一致后已删除（175636480字节），保留制品、原镜像和回退env。回退仅将完整Compose组合的env换回`runtime-worktime.env`，执行同一条仅更新`sub2api`的命令；不回退队列、数据库或评分状态。本机重复外层传输tar和可重建二进制上下文收尾清除，保留镜像、脚本、来源摘要和回执；专用本机Lima虚拟机停止。
