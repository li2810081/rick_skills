# 按需调用 Spec Kit


小修复不强制走完整规格流程。大功能、跨模块或持续多阶段交付，按以下顺序使用上游能力；命令拼写以所选版本和 Agent 的实际集成为准。

| 步骤 | 可复用能力 | 交付与边界 |
| --- | --- | --- |
| 明确目标 | `speckit-specify` | 按优先级描述可独立验收的用户场景、功能要求、成功条件、假设和范围 |
| 澄清缺口 | `speckit-clarify` | 只询问会改变实现或验收且无法从现有证据查到的问题；把答案写回规格，不为凑提问数反复追问 |
| 技术设计 | `speckit-plan` | 记录真实栈、接口契约、约束和改动位置，先引用既有项目事实 |
| 生成任务 | `speckit-tasks` | 稳定编号、需求/用户场景引用、依赖、具体文件；并行标记须经实际调用链与文件冲突检查 |
| 开发前检查 | `speckit-analyze` | 检查规格、方案、任务的矛盾、覆盖缺口和无需求依据的任务；输出分析，不静默改需求 |
| 实现后补漏 | `speckit-converge` | 对照原意检查 missing / partial / contradicts / unrequested；上游采用追加任务而非重写旧任务的约定 |

将补漏 findings 交主脑登记为可追踪的返工卡；验收者不通过修改产品代码或原规格来批准自己的结果。需求范围确需改变时，走明确的需求变更，而不是伪装成补漏。

### 接入检查

1. 先读所选版本的 README、模板、集成源码和 customization 文档，记录采用版本；不能沿用旧博客的命令、版本或能力判断。
2. 优先使用上游现有 Hermes / ZCode 等适配；安装路径、加载方式和权限行为仍需核对当前版本，不因文档列了 Agent 名就宣布可用。官方集成已核对的行为：Hermes 适配把技能装到 `~/.hermes/skills/speckit-*`，调用必须用连字符名（`/speckit-specify` 有效，`/speckit.specify` 点号形式不被识别），且安装后须重启 Hermes 才刷新技能发现——"装完命令不出现"先查这两点再排查别的；ZCode / Codex 适配装到项目 `.zcode/skills/` / `.agents/skills/`，前缀是 `$speckit-<command>`。
3. 将适配器实际写入目录与目标 profile 的技能发现路径逐项对照；查清安装、升级和卸载是否影响全局或其他项目的技能，再授权执行。不要假定主 profile 能加载就代表 Worker 能加载。本机实测多个技能根并存且均为活根（`~/.hermes/skills/`、`%LOCALAPPDATA%/hermes/skills/`、`~/.agents/skills/`，各有技能从对应根正常加载），Hermes 适配默认落点 `~/.hermes/skills/` 可用；换机或升级后用 ls 各根 + 对照样例技能是否加载复核。
4. 区分 CLI 初始化与 Agent 技能执行。CLI 用于建立项目结构和集成文件；不要编造一个“生成任务 API”或把 Agent 内的技能命令当普通终端命令。
5. 让项目宪法明确引用/映射现有 `AGENTS.md` 和 rick-dev 规则，避免两份互相矛盾的约束。差异优先使用上游 preset 或项目级 override；接外部系统才考虑 extension，不为一次接入造完整 SDK。
6. 显式覆盖上游 tasks 模板中测试可选的默认行为：非平凡逻辑至少一个可运行检查，跨模块及高风险任务补充集成验证；不得为通过测试降低断言。
7. 复用项目已选 BD 或 Kanban 为任务状态依据，执行端沿用既有约定；不为 Spec Kit 再启第二套调度。Spec Kit 的分析和收敛是 Agent 工作流程，不是机器级权限或完成闸门。


## 原始参考


- [Spec Kit](https://github.com/github/spec-kit)
- [集成列表](https://github.github.io/spec-kit/reference/integrations.html)
- [自定义机制](https://github.github.io/spec-kit/guides/customization.html)
- [上游模板](https://github.com/github/spec-kit/tree/main/templates)

上游会演进；实际接入时重新检查命令、默认测试策略、安装范围和所选版本的兼容性。
