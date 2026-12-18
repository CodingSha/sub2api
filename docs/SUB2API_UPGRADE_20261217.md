# AIHub 0.2.29 升级与智用力评审恢复记录

## 变更范围

2026-12-17 按用户要求在 `feature-zhiyongli` 分支完成 AIHub 上游 `sub2api` `0.2.29` 升级，并恢复生产智用力评审流程。

- 上游版本提交：`b0d97176144fddc6e860a011bb43e10397650165`
- AIHub 分支提交：`0526571f90f73ab68a433e2fcee094909a835050`
- `backend/cmd/server/VERSION`：`0.2.29`
- 当前主应用镜像：`sub2api:0.2.29-zhiyongli-0526571f9`
- 主应用实际镜像摘要：`sha256:a38c3f47ec200e1667cfc1c1518692e9858b28ee41e325ecde9433ea15291f74`
- 回退镜像标签：`sub2api-local:rollback-pre-zhiyongli`

本次只更新主应用。唯一智用力 Worker 镜像、PostgreSQL、Redis、评审规则、评分、模型、预算、检查点和已有作业均未更换或重置。用户输入的 `feature-zhiyongki` 按当前项目有效分支 `feature-zhiyongli` 处理。

## 本地验证与制品

- 前端测试：414 个测试文件、3455 项通过。
- 前端生产构建通过。
- `go test -tags=unit ./...` 通过。
- 构建制品目录：`/Volumes/Gary SSD 1T/CodexWork/private/zhiyongli/aihub-upgrade-0.2.29-20261216/runs/release-package-20261217/`
- 二进制 `sub2api` SHA256：`e28c35dff22fce8441ab2d1a68cda41c866db59eec7d68786fc45b4a78a8db9d`
- `build.json` SHA256：`05830bede0454963b3791b463bc2ac6a08dda1541e7941ec0ee1b9625a9a097a`
- `Dockerfile.app` SHA256：`db61bee43281d7dbad165e366783100c54da3cb331a1d75c1d7fea8999e9b8a4`

发布前已把制品上传到生产主机并完成 gzip 完整性和文件摘要核对。生产临时发布目录为 `/data/zhiyongli/releases/aihub-20261217/`。

## 生产切换

切换前保持 `/data/zhiyongli/state/pmje24/pause-new-requests`，Worker 为停止状态。使用生产既有完整 Compose 组合，仅执行主应用服务更新。切换前为旧主应用镜像保留 `sub2api-local:rollback-pre-zhiyongli` 标签，未执行 Worker、PostgreSQL 或 Redis 的 Compose 重建。

切换后核验结果如下。

- 主应用容器为 `running/healthy`。
- 主应用实际二进制输出为 `Sub2API 0.2.29`，提交为 `0526571f90f73ab68a433e2fcee094909a835050`。
- 主应用镜像标签为 `sub2api-local:latest`，指向本轮 `0.2.29` 镜像。
- Redis 与 PostgreSQL 容器 ID 与切换前保持不变。
- Worker 仍使用 `zhiyongli-worker:process-20261205-publication-b9ec0a394`，切换期间未重建。
- 切换前后评审快照保持 `jobs: 220`、`pending_entries: 0`、`participants_at_cutover: 103`，没有新增任务、历史重跑或预算清零。

## 评审流程恢复

主应用健康和版本核验通过后，先将暂停标记备份到生产受保护目录，再移除原暂停标记，并使用 `docker start deploy-zhiyongli-worker-1` 恢复原 Worker 容器。

- 暂停标记备份：`/data/zhiyongli/backup/pause-new-requests-20261217-124512`
- Worker 恢复后：`running/healthy`
- `pause-new-requests`：已移除
- 调度状态：`ready`
- `paused`：`false`
- `daytime_permission`：`false`，没有遗留一次性白天许可
- `worker_error`：空
- `pending_entries`：`0`
- Worker 镜像仍为原生产镜像
- 评审执行器仍为单槽位，现有队列和检查点沿原状态继续

## Git 交付

- 分支：`feature-zhiyongli`
- 远端分支已核对到：`0526571f90f73ab68a433e2fcee094909a835050`
- 本次推送通过本机已有 SSH GitHub 认证完成，未读取或写入凭据值。
- 工作区原有 `AGENTS.md` 修改及 `outputs/` 文件保持未提交。

## 边界与未覆盖项

本轮完成了生产容器、版本输出、数据服务保持、评审恢复及脱敏观察快照核验。没有在本轮重新执行浏览器页面验收，也没有重新读取公开页面版本或员工页面内容。浏览器页面验收不作为本记录的已完成证据。

本地交付清理脚本预览和执行均未发现可安全删除的测试产物，删除文件数为 0，释放空间为 0。正式文档、用户已有 `AGENTS.md`、`outputs/`、生产状态、回退标签和私有回执均保留。
