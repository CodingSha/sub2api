# sub2api 0.2.27 本地升级与报错排查

## 当前交付边界

2026-12-03 在 `feature-zhiyongli` 本地合入官方 `v0.2.27`，本轮不推送、不构建生产制品、不部署、不重启生产服务。晚间发布另行执行，不设置自动发布任务。

- 升级前本地提交：`fe3182132`；保留本地回看分支 `codex/pre-upgrade-0.2.27-20261203`。
- 上游仓库：<https://github.com/Wei-Shaw/sub2api>。
- 发行标签对象：`bf6ede462a9d8c4a499a45df7340625b80571756`。
- 实际上游源码提交：`4f41f253f4422753ce7ba16f7ad7ab5d0bdf05e5`。
- 发行说明：[0.2.26](https://github.com/Wei-Shaw/sub2api/releases/tag/v0.2.26)、[0.2.27](https://github.com/Wei-Shaw/sub2api/releases/tag/v0.2.27)。
- 本地应用版本来源：`backend/cmd/server/VERSION`，内容为 `0.2.27`。生产版本与镜像仍以生产实际状态和既有发布记录为准，本轮未连接生产核验。

## 报错根因与证据

用户反馈：

```text
function_call_output requires call_id on HTTP requests; continuation via previous_response_id is only supported on Responses WebSocket v2
```

该文本由本应用 `OpenAIGatewayHandler.validateFunctionCallOutputRequest` 返回，属于本地 HTTP 400 校验。旧版 `normalizeCodexUntrustedContext` 只转换固定名称列表中的客户端上下文；新版 Codex 把 `browser_tabs`、`terminal_info` 等上下文编码为 `namespace=agent`、无 `call_id` 的 `function_call_output` 时，旧版未识别，随后误入工具结果校验。

升级前在真实本地处理函数链（上下文转换 → HTTP 校验）分别输入 `browser_tabs`、`terminal_info`、`future_context`，三者均复现完全相同的 HTTP 400 文本。回归用例为 `backend/internal/handler/openai_upgrade_agent_context_test.go`；原始测试结果保存在本机 `.dev/sub2api-upgrade-20261203/baseline.log`。

上游 `638b48c87` 扩展 agent 上下文识别，`f84d1d3eb` 保留 `external_browser_tabs` 及安全名称对应的上下文标签。0.2.27 已包含这些修复：对 agent 命名空间、缺失或空字符串调用标识、字符串输出的上下文先转换为用户消息，再校验。真实调用标识、非 agent 工具结果、非法类型和重复 JSON 字段仍沿用原校验；没有删除调用标识校验、猜造 `call_id`，也没有把请求强制改走 WebSocket。

结论限定于此类上下文兼容问题。当前没有该用户当时的请求 ID 或脱敏请求样本，不能据此认定所有同文报错都是这一种原因；真实工具结果缺少调用标识仍应拒绝。用户现场复测留待晚间升级后完成。

## 合并处理与本地定制兼容

官方 0.2.25 到 0.2.27 共变更 341 个文件，包含 0.2.26 的协议桥接、工具名还原、用量统计等更新。4 处冲突按以下规则处理：

| 文件 | 合并结果 |
| --- | --- |
| `backend/cmd/server/VERSION` | 使用官方 `0.2.27`，不写入智用力规则或镜像后缀 |
| `backend/internal/service/gateway_upstream_response.go` | 保留本地正文审计采集、完整终态帧与及时收尾；接入上游分段工具名还原及用量合并，正文只采集一次 |
| `frontend/src/components/common/HelpTooltip.vue` | 接入上游定位、翻转及箭头计算；保留本地键盘焦点、Escape、浮层 ID、触发插槽参数和最大宽度保护 |
| `frontend/src/components/common/__tests__/HelpTooltip.spec.ts` | 合并双方测试，补全 DOMRect 数据并按上游左上角坐标语义校验边缘与箭头位置 |

额外发现并复现一处定制兼容问题：上游账号排除功能会在选号后执行延迟审核，HTTP 和 WS 故障重放可能重新审核已命中本地用户白名单的请求。新增组合测试先确认豁免用户被错误拦截，再让延迟审核和 WS 重放复用协调器的同一用户豁免判断。普通用户选中非排除账号时仍须审核，不能借账号切换绕过风控。

保留 APSAT 审计采集与用户白名单、WorkBuddy 配置、智用力路由和依赖注入。智用力业务目录、Worker、评分规则、日历、菜单权限均未改动。本轮无新增或修改数据库迁移，前端依赖声明与锁文件未变；上游 Go 依赖 `golang.org/x/image` 从 `0.41.0` 更新至 `0.45.0`。

## 验证范围

最终验证覆盖全部发生 Go 改动的包，另纳入智用力与本地审计中间件。结果如下：

| 检查 | 实际结果 |
| --- | --- |
| 原报错新旧对照 | 升级前 3 种 agent 上下文均复现原文 400；升级后专项及上游上下文测试通过，非 agent 无调用标识的真实工具结果仍返回 400 |
| 用户白名单与账号排除组合 | 直接合并时 HTTP/WS 两项豁免测试失败；适配后豁免用户放行、普通用户拦截均通过 |
| Go 单测 | `-tags=unit` 下 20 个包全部通过；顶层测试通过 13,135 项，按现有条件跳过 40 项；含子测试通过 30,216 项，零失败 |
| 前端 | 类型检查通过；49 个相关测试文件、581 项测试通过，包含智用力、WorkBuddy、Tooltip 和本次上游改动测试 |
| 版本与迁移 | 本地 VERSION 为 `0.2.27`；319 个 SQL 迁移与升级前逐文件比较及 SHA256 核验一致 |
| 发布工具 | 使用独立 Python 3.12 环境通过 10 项测试；2 项需要 Bash 4+ 的 Linux 发布命令测试在系统 Bash 3.2 上未验证 |
| 源码完整性 | 无未解决合并冲突；`git diff --cached --check` 通过；智用力业务及 Worker 路径差异为零 |

40 项 Go 跳过项含需要真实 PostgreSQL、Redis、外部服务和专用数据包等环境的测试，不算作通过。发布工具初次使用 macOS Python 3.9/Bash 3.2 时出现环境不兼容；Python 部分改用独立环境复核，没有为适配本机而改写上游 Linux 发布脚本。

本机脱敏验证汇总与原始结果在 `.dev/sub2api-upgrade-20261203/validation.json`、`backend-unit-tests.jsonl`、`backend-changed-packages.jsonl`、`frontend-tests.log`、`tooltip-tests.log`、`upstream-frontend-tests.log`、`release-tools-python312.log`，保留范围及迁移摘要在 `preservation.json`。初次前端回归中 Tooltip 测试有一处合并时的括号语法错误，修正后该文件 12 项测试通过，以上 581 项按最终通过结果去重统计。

测试数据使用本地合成请求，不调用员工评审模型，不修改评分或生产数据。Go 缓存及临时编译文件位于已核验卷 UUID 的外置 SSD：`/Volumes/Gary SSD 1T/CodexWork/scratch/sub2api-upgrade-20261203/`。默认 Go 代理超时后，仅对当前测试进程设置 `GOPROXY=https://goproxy.cn,direct`，依赖仍按 `go.sum` 校验。

本轮不执行完整前端构建。当前本地没有运行中的应用前后端服务，未进行真实桌面页面视觉验收、生产请求回放或线上用户复测；组件测试不替代这些验收。

## 晚间发布前后的核验事项

- 先复核本地最终合并提交与当时远端状态，再按授权推送；由 `feature-zhiyongli` 干净源码使用项目 `build_app.py` 构建自有制品，不使用页面内置上游二进制更新。
- 发布前完成前端正式构建、实际前端资源摘要与二进制版本/提交核验，沿用完整生产 Compose、日历和方案登记层；本轮仅主应用源码升级，保留唯一 Worker、PostgreSQL、Redis、评审状态和检查点。
- 0.2.26/0.2.27 的实际行为变化须纳入发布核对：Chat→Responses 长度截断改为 `response.incomplete`；Gemini 4 Argon/Carbon 内置价格翻倍，Kimi `k3.1-pro` 开始按参考价计费；OpenAI 出字前连接重置会同账号重试一次，首请求已被接收时存在重复上游计费可能；配置任一审核排除账号后，审核推迟至选号后，占用额度和并发等不回滚。本轮没有修改生产配置以启用这些新增开关。
- 发布后核对版本接口、二进制及实际桌面页面均为 `0.2.27`，确认审计/白名单、WorkBuddy、智用力个人/管理入口和正式报告正常；用用户原始场景验证 `browser_tabs`/终端上下文请求与后续工具调用。
- 单实例主应用更新存在短暂不可用与在途请求中断风险，使用发布前保存的实际完整配置和旧应用镜像回退；不通过整库恢复覆盖升级后的新请求。
