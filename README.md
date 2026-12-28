# Handrail（扶手）

> 给电脑操作 agent 的安全扶手：把 **NVIDIA NOCA 的五项控制**、**Freefall 的命令级安全门**、**DeepSeek 的视觉规划**合成一条默认拒绝、可审计的 computer-use 管线。

[![status](https://img.shields.io/badge/status-alpha-orange)](#) [![license](https://img.shields.io/badge/license-MIT-green)](LICENSE) [![python](https://img.shields.io/badge/python-3.10%2B-blue)](#)

**范围声明**：Handrail 只为**已授权、获得同意的自动化**设计（自己的站点、自己的账号、官方 API/开放数据、已获授权的系统）。它**不提供、也不接受**任何规避平台风控、反机器人检测、验证码或登录绕过的功能。

**状态（v0.1.0 alpha）**：控制平面完整且有测试覆盖；Freefall 执行器已对本机 Freefall MCP 实测；NOCA controller 适配与 DeepSeek 原生 CUA 协议在路线图上。

---

## 它解决什么

模型只提案（propose）；**控制平面在模型之外**决定哪些提案生效、怎么记账、何时算完成。

```
┌────────────────────────────────────────────────────────────┐
│ 控制平面  handrail.control  ── NOCA 五项控制的独立实现        │
│   观测 id@version · 精确调用批准 · 先记账后派发 · 证据门控     │
└───────────────┬────────────────────────────────────────────┘
                │ 只派发已批准、已绑定的单行命令
┌───────────────▼────────────────────────────────────────────┐
│ 执行平面  handrail.executors                               │
│   FreefallMCPExecutor（freefall mcp stdio，已实测）           │
│   MockExecutor（测试 / demo）                               │
└───────────────▲────────────────────────────────────────────┘
                │ 观察帧 / 动作源
┌───────────────┴────────────────────────────────────────────┐
│ 模型平面  handrail.planners                                │
│   ScriptedSource（确定性） · DeepSeekPlanner（实验性）          │
└────────────────────────────────────────────────────────────┘
```

### 五项控制 × 代码落点

| 控制（NOCA） | Handrail 里的落点 |
|---|---|
| **Separation of authority** | 控制平面独立进程；执行器子进程环境去掉模型 key / token（`sanitized_env`）；executor 只拿到命令行 |
| **Observation-bound actions** | `Observation` 带 `id@version`；`Action.observation_ref` 必须等于当前 observation，否则 `action.refused` + 重观察，绝不派发 |
| **Reconciliation instead of replay** | 派发前先写 `action.intent`；`uncertain` 结果 → `AWAITING_INPUT(reconcile_required)`，从不自动重放；`Journal.unresolved()` 阻断完成 |
| **Exact-call approvals** | `ApprovalStore`：批准绑定 action digest + observation ref，**一次性**使用；动作或观测变了就拒绝 |
| **Evidence-gated completion** | `check_completion()`：每个 requirement 必须引用本次 run 内的 observation；有未决结果不算成功 |

### 三层门

1. **应用级**（DeepSeek / DSH 的 `DSH_CUA_CONSENT=elicit`）——能不能碰这个 app
2. **任务级**（Handrail `TaskRuntime`）——该不该做、做完没有、有没有证据
3. **命令级**（`SafetyGate`，Freefall gate 语义的移植）——`hard deny → always-confirm → fast path → risky target floor → decider → allow`

`SafetyGate` 在控制平面跑一层，Freefall 自己的 gate 在 brain 里还会再过一遍同一行命令（defence in depth）。

---

## 快速开始

```bash
cd handrail
python3 -m venv .venv && . .venv/bin/activate
pip install -e .

handrail demo      # 端到端 mock 任务：五项控制 + 哈希链日志
handrail probe     # 只读：连 Freefall MCP，tools/list + observe 一帧
handrail verify path/to/journal.jsonl
```

不安装也可以：`PYTHONPATH=src python3 -m handrail demo`

运行测试（无第三方依赖，纯 stdlib）：

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

### 结果（本机实测，2026-12-28）

- **75 个单元测试**全部通过（ResourceWarning 当错误也通过）；
- `handrail demo`：`state=succeeded`，7 次观测、3 个动作、1 次人工批准（高危目标名 `Send`），25 条日志哈希链完整；
- `handrail probe`：连上本机 Freefall MCP，9 个工具齐全，`freefall_observe` 返回 1280×831 帧（128–194 KB JPEG，三次 1.25–2.72 s，含启动）；
- 打包：全新 venv 里 `pip install -e .` 后 `handrail demo` 正常；
- 对比（详见 [docs/evaluation.md](docs/evaluation.md)）：Freefall 原生 gate 对照 **15/15 一致**；「裸代理 vs Handrail」六场景 **0/6 vs 6/6**；
- 已知未验证：NOCA 未跑（需 Docker/OpenShell/VM）、DeepSeek 未调真实 API、Freefall `freefall_act` 未在测试中实发。

---

## 与三方的接法

| 方案 | 在 Handrail 里的角色 | 状态 |
|---|---|---|
| **NVIDIA NOCA** | 五项控制的思想来源（仅思想借鉴，无代码共享） | 控制平面已独立实现；controller 适配在路线图 |
| **Freefall** | 执行平面：`FreefallMCPExecutor` 说它的 stdio MCP 协议 | 已实现并实测（`tools/list` + `freefall_observe`） |
| **DeepSeek** | 模型平面：`DeepSeekPlanner`（OpenAI 兼容 chat + 图像 + 0-1000 网格，thinking 关闭） | 实验性；原生 CUA 协议未公开 |

详细接法见 [docs/integration.md](docs/integration.md)。

---

## 安全模型（摘要）

- **默认拒绝**：CONFIRM 且无 approver → `AWAITING_INPUT`，不派发；gate DENY → 任务失败；decider 报错 → fail closed（转人工确认）；低风险分永不覆盖 deny / confirm / floor；**批准后复核屏幕摘要，变了就拒**（`observation_changed_after_approval`）。
- **不做什么**：不提供反检测、隐蔽自动化、绕过验证码或登录；不接平台不允许的自动化。
- **已知局限**：`DeepSeekPlanner` 未做真实网络验证；`freefall_act` 只有用户确认后才用（probe 只读）；NOCA controller 适配未实现。

完整威胁模型与 fail-closed 清单见 [docs/security-model.md](docs/security-model.md)，架构见 [docs/architecture.md](docs/architecture.md)。

---

## 路线图

- [ ] NOCA controller（HTTPS 8000/8001/8002）目标适配器
- [ ] DeepSeek 原生 computer-use 工具协议适配（等官方公开）
- [ ] 交互式 `handrail run --plan plan.json`（人工审批卡 + 恢复）
- [ ] `handrail reconcile <journal>` 对账工作流 CLI
- [ ] Freefall brain 侧联合回放（handrail journal × six clocks）
- [ ] Win10/11、Linux 执行器文档化（Freefall preview + NOCA Windows/Linux 控制器）

## 致谢与参考

- NVIDIA NOCA: <https://github.com/NVIDIA/NOCA>（arXiv:2612.29645）；博客 “Five Controls That Help Keep Computer-Use Agents Within Scope”
- Freefall: <https://github.com/walidboulanouar/freefall>（MIT）
- DeepSeek 自动电脑操作文档：<https://api-docs.deepseek.com/zh-cn/guides/computer_use/>

## 许可证

[MIT](LICENSE)
