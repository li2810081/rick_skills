# 串行兼容流程与命令校验

本页保留 V2 串行命令和已有档案的行为。新团队、多人开发或增加同角色成员请用[并行派单](parallel.md)。

## 从一句话开始

在每个要参与的 Agent 的目标项目中加载本技能。项目使用一套角色表，每个 Agent 使用各自的本地档案和宿主计划。

> 使用 rick-mission-command 的 V2 串行流程。当前 Agent 是 ZCode，每 2 分钟检查当前项目。四个角色共用我当前 GitHub 账号，只有这个账号可发首令。授权接单回执和流程内自动交接，不授权合并和发布。先预览配置。

只有明确要求启用才登记宿主计划。若多账号，改为提供各角色账号及首令发起人。依次核对四个宿主能否定时运行、GitHub 登录身份和参与项目。单机安装一次不代表其他 Agent 已加载、配置或启动。首次配置后再给 Issue 新发首令。

## 串行工作流

[串行配置](serial-v2.json)同时规定谁接令、首行口令、目标和可用结果。口令可读，脚本自动带上命令编号和机器记录。管理员只需在目标 Issue 下新发一条评论，完整首行为 `Codex 处理这个`，其余行写范围和验收要求。

| 当前步骤 | 执行者 | 口令 | 允许的结果和去向 |
| --- | --- | --- | --- |
| plan | Codex | Codex 处理这个 | research 交调研，ready 直接交开发 |
| research | WorkBuddy | WorkBuddy 调研这个 | done 返回 Codex |
| design | Codex | Codex 调研已完成，请继续 | ready 交开发 |
| develop | ZCode | ZCode 处理这个 | done 交测试 |
| test | Hermes | Hermes 测试这个 | passed 去验收，failed 去修复 |
| fix | ZCode | ZCode 修复这个 | done 交复测 |
| retest | Hermes | Hermes 复测这个 | passed 去验收，failed 去修复 |
| accept | Codex | Codex 验收这个 | accepted 结束，rejected 去修复 |
| escalate | Codex | Codex 接管这个 | blocked 汇总问题，交人决策 |

任何阶段都可用 `blocked` 说明缺口并停止接力。测试失败与验收退回共用两次修复额度。达到上限再失败，只派一次 Codex 接管。验收通过只发结论，不自动关 Issue、合并或发布。任务内容及证据质量由 Agent 实际检查，程序只校验流转和记录。

## 初始化

需要 Python 3.10+ 与已登录的 GitHub CLI，详见[宿主与部署](inbox.md)。在技能目录运行，实际定时任务使用绝对路径。以下 ID 与仓库均为演示。不要套用演示授权。

```text
python -X utf8 scripts/mission.py -p /local/demo-zcode.db init --repo sample/demo --agent ZCode --allow 77 --every 2 --workflow default --member Codex=9 --member WorkBuddy=10 --member ZCode=11 --member Hermes=12 --auto-dispatch
```

- 每人重复初始化一次，改 `-p`、`--agent`、`--every`。授权表、仓库和流程模板必须一致，`show` 的 `config.flow_id` 可以相互核对。各自的 `gh api user --jq .id` 应匹配本人绑定。首令和取消指令只认 `--allow` 中的用户。下游还要核对前一步执行账号与领取记录。
- 若明确共用账号，把所有 `--member` 替换为 `--shared-account 77`。账号相同时可查角色分工，无法证明是哪个人或哪一个模型发言。要独立核验发言身份，请绑定不同账号。
- `--auto-dispatch` 仅在已获得流程内代发授权时使用，让生成的宿主指令在核对后发送。省略时宿主应只预览下一令。手动使用 `--send` 也会真实发评论，需另有该次授权。脚本没有常驻进程，任务成果仍由宿主 Agent 提供。
- 自定义时把模板复制到本地可信配置目录，改角色名、口令、目标或修复上限（0–5）。使用 `--workflow 本地文件路径`。步骤名及结果路由固定，口令全表唯一，停令保留。加载时把模板快照存入本地档案，后续不执行来自 Issue 的配置。
- 旧单人档案保留原语义。迁移先暂停旧宿主计划，核对在途任务并交接，用新档案初始化团队。每个口令只保留一个监听者。更换模板、发令人或成员时先结清旧链，保留旧档案供追溯，再同步创建新档案。只改间隔可暂停后用 `update --every 5`。

## 运行与恢复

每条命令均接在 `python -X utf8 scripts/mission.py -p 档案路径` 后面。先 `preview`，用 `schedule` 生成计划指令，按[启用步骤](inbox.md)核对宿主计划后 `start`。所有参与者启用后再下首令。

1. `poll` 只领一单，自动发布带编号的领取回执。只有本次 `current` 可开工。查阅 `root_url`、`url` 和 `handoffs`，先核对原令和历史，再按 `goal` 执行。在关键动作前 `check`，发现指令变化立即停写。
2. 读取当前步骤的 `allowed`。用 `advance --id MC-4-101-01 --result ready --evidence-file 交付.md` 预览。也可用 `--evidence "简短结果和交付链接"`。证据会进评论，限 10000 字，先脱敏。如为开发交接，附可供其他电脑取回的确切版本。若未获共享成果的权限，选择 blocked。
3. 发送前确保已完成本步并停止写入。经授权后同命令加 `--send`。脚本重新核对在途编号、账号、最新指令及结果，写一条评论，确认回读后才释放本地占位。仅 `sent` 表示交接成功。下游由对应 Agent 下一次轮询领取。
4. 如果交接请求断网或结果不明，使用 `reconcile` 回查，成功时登记 sent，未证实时保留 hold，不自动补发。领取回执异常用 `check`。确认原进程已停止前，不要在同一工作区重启、转派或覆盖旧成果。
5. 整链停令必须是授权账号新发的 `暂停处理` 或 `取消派单`。本地 `pause` 只暂停该档案。在途任务未交接就重复首令会触发 hold。确认原执行者停止后先发取消，旧档案用 `finish --id 数字派单评论ID --result stopped` 释放，再新发首令。普通补充说明不触发自动调度。

## 查令与追踪

编号 `MC-4-101-04` 表示本仓库 Issue 4、首令评论 101、实际第 04 步。返工产生新号。每一步都有父命令、实际评论链接、接令账号、交付结果和下一步关联。第一步的管理员评论不需手填编号。跨仓库引用时同时保留仓库名。

```text
trace --issue 4
trace --id MC-4-101-04
trace --id MC-4-101-04 --expect "ZCode 处理这个" --agent ZCode
```

`--issue` 追踪最近一条链，`--id` 定位指定历史链。最后一条核验执行者及口令，错号、错口令、错执行者会报错。看 `verified`、`status` 和 `open`；`matched` 只表示历史匹配，不能代替当前接单。异常看 `reason` 和 `at_comment`。用[模拟示例](protocol.md)核对完整操作。

校验使用 GitHub 数字账号、仓库与 Issue、合法步骤、原评论时间、精确首行、接令记录和 SHA-256 内容摘要。摘要只检测内容或关联不一致，不能替代身份认证或数字签名。依赖 GitHub 上可读的评论，删除记录可能使历史不完整。两台机器不要以同一身份监听同一个口令。流程不自动替离线 Agent 做决定，先查回执再安排接管。

离线验证可运行 `python -B -X utf8 -m unittest discover -s scripts -p "test_*.py"`，不会向真实仓库发送评论。
