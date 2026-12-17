# 同一张 Issue 分给多人

用[默认名单](default-workflow.json)约定谁能做什么，用[任务计划](parallel-plan.json)约定本单谁先做、谁可以并行。名单、仓库、账号 ID、命令编号和证据都是虚构示例。实际使用前核对每个成员登录的 GitHub 数字 ID 和管理员身份。示例用本地文件名简写，实际把名单和每个 Agent 的数据库放在仓库和技能目录之外的可信位置。

## 直接用自然语言增人

> 给当前项目增加 dsh 和 DevB。dsh 可以调研或开发，DevB 负责开发。分别用「dsh 接单」和「DevB 接单」，每两分钟检查一次。先核对两人的 GitHub 数字 ID，生成全队共用的新名单，预览后再启用。下一单让 ZCode 改后端、DevB 改前端。ZCode 无法接单时由 Codex 确认能否转给 dsh。

不用写代码。让 Agent 把默认名单复制成 `team.json`，替换示例身份、口令和分工。每个人要有唯一口令、获准角色、独立档案和宿主计划。同一工具的多个实例也要分开命名和配置，例如 ZCode-A、ZCode-B。允许共用 GitHub 数字账号，此时只能核实账号，无法从评论证明是哪一台机器或哪个模型发言。

增加成员不会自动改动旧单。等全队旧单收尾后，原成员全部 `pause`，各自执行 `update --team team.json` 同步同一份新名单，再 `start`。新成员按下节初始化。用 `show` 核对全员的 `config.flow_id` 一致后再发新单。需要改频率可单独暂停后运行 `update --every 5`，同步修改宿主计划。若原先使用串行档案，先停旧计划，保留旧档案，另建新档案。

## 首次启用

在技能目录运行。每位成员用自己的 GitHub 身份，将下例中的 `Codex.db` 和 `--agent Codex` 换成本人的档案及名字。档案只保存在本机。用实际仓库和获准发首令的账号 ID 替换示例。

```text
python -X utf8 scripts/mission.py -p Codex.db init --repo acme/demo --allow 77 --agent Codex --every 1 --team team.json
python -X utf8 scripts/mission.py -p Codex.db show
python -X utf8 scripts/mission.py -p Codex.db schedule
python -X utf8 scripts/mission.py -p Codex.db preview
python -X utf8 scripts/mission.py -p Codex.db start
```

`--every 1` 表示每分钟检查一次。按[宿主说明](inbox.md)另行登记定时唤醒，`start` 只启用本地档案。明确授权宿主自动发送流程内交接时，才在 `init` 加 `--auto-dispatch`。

## 首令与分工

管理员在 Issue #4 新发评论，假设评论 ID 为 101。首行只写口令。

```text
Codex 处理这个
导入预览遇到空编号就中断。请查清行号规则，保留有效行，标出错误行和原因。只用隔离样本，前后端并行，独立复测后验收。
```

Codex 领取后复述目标，核对名单、依赖与可写目录，再预览分工。

```text
python -X utf8 scripts/mission.py -p Codex.db poll
python -X utf8 scripts/mission.py -p Codex.db check
python -X utf8 scripts/mission.py -p Codex.db advance --id MC-4-101-01 --result ready --plan references/parallel-plan.json --evidence "先核对行号和现状，再并行实现。验收覆盖空编号、全部有效和预览无写入。"
python -X utf8 scripts/mission.py -p Codex.db trace --issue 4
```

`poll` 领单会发回执。只有本次返回 `current` 才开工，`PASS` 静默结束。关键操作前用 `check` 复核，遇到 `hold` 停写。**本页的 `advance` 和 `reassign` 示例只做预览**，获准后在原命令末尾加 `--send` 才发布。用 `trace` 查实际编号和交付记录。

| 编号尾数 | 任务 | 执行者 | 等谁完成 | 交付 |
|---|---|---|---|---|
| 02 | r1 | WorkBuddy | 首令拆分 | 行号规则与依据 |
| 03 | r2 | dsh | 首令拆分 | 独立复现记录 |
| 04 | spec | Codex | r1、r2 | 接口约定与样本预期 |
| 05 | api | ZCode | spec | 后端版本及自测，只改 backend |
| 06 | ui | DevB | spec | 前端版本及自测，只改 frontend |
| 07 | integrate | Codex | api、ui | 临时集成分支、两个来源版本与联调记录 |
| 08 | test | Hermes | integrate | 同一集成版本的独立测试记录 |
| 09 | accept | Codex | test 通过 | 逐项验收结论 |

两项调研可并行，两项开发也可并行。各开发者使用独立分支和工作目录。Codex 只在临时集成分支合并两个指定版本，新增集成检查限于 `integration`。

## 按项目改分工

- `commander` 负责首令拆解和获准改派。`root` 是管理员首行口令。`roles` 可以新增名称，分别对应 `read`（只读）、`write`（写代码）、`test`（给出通过或失败结论）和 `accept`（最终验收）。每个成员在 `members` 中声明数字账号、角色列表和唯一口令。同角色可有多名成员，单个成员可兼任角色。
- 由指挥者按本单目标生成 1 到 32 项任务。每项写明唯一的 `key`、具体 `agent`、获准的 `role` 和带验收标准的 `goal`。`needs` 列出直接依赖的任务标识，留空即可先行。按清单顺序编号，按依赖关系开工。全部汇入唯一验收任务。无需每人都派单。
- 写入任务须声明仓库相对路径 `paths` 并有后续测试。并行写入范围不能相同或互相包含。检查实际文件、符号链接和提交差异。目录约定不能代替系统写入权限。脚本给出独立分支名，不创建工作目录、不合并分支，也不检验业务结论。Git 交付须附可取回版本和验证依据。
- 两个开发者要改同一处时，后者的 `needs` 加上前者标识。要增加第三名开发者，给他单独任务、目标和路径，把该任务标识加进集成的 `needs`。两名测试者可分别测试同一集成版本，验收任务同时依赖两份报告。

## 交接、返工和离线改派

每人按领取回执中的实际编号交付。普通任务用 `done`，测试用 `passed` 或 `failed`，验收用 `accepted` 或 `rejected`。遇阻先停写，再用 `blocked` 报告具体缺口。证据写实际版本、操作和可复查结果。以下示例分别对应不同情况，不能连续执行。

```text
python -X utf8 scripts/mission.py -p ZCode.db advance --id MC-4-101-05 --result done --evidence "后端版本 api-v1。空编号样本保留两行，全部有效样本保留三行。"
python -X utf8 scripts/mission.py -p Hermes.db advance --id MC-4-101-08 --result failed --target api --evidence "集成版本 v1。后端将文件第 3 行报成第 2 行，附接口响应。"
python -X utf8 scripts/mission.py -p Codex.db reassign --id MC-4-101-05 --to dsh --evidence "ZCode 离线，已核对 api 尚未领取，dsh 具备开发角色。"
```

- **返工**。只有 `failed` 或 `rejected` 才用 `--target` 指向出错的上游任务。退回 `api` 后重做后端、集成、测试和验收，保留前端成果。跟随新编号，最多两轮修复，仍失败转人工。
- **离线**。只有指挥者可改派给具备同一角色的成员。原单须未领取，或原执行者已停写并明确交付 `blocked`。失联不等于停写。已领取且状态不明时，先核对现场，禁止另开副本。
- **权限**。只按获准范围使用脱敏证据。普通汇报不写口令。验收不授权合并主分支、写入生产数据或发布。

## 查令与中断

用 `trace --id MC-4-101-05 --agent ZCode --expect "ZCode 接单"` 查验编号、接收人和口令。验收时从 `trace --issue 4` 逐项核实交付版本、接令及交付链接。机器记录校验评论内容和依赖关系，身份依据是 GitHub 数字账号。评论和隐藏标记都是公开内容，不能存放敏感数据。校验值没有签名能力。

领取后断网先 `check`，交付或改派后断网先 `reconcile`。只有查到原交接才记为已发送。未能确认时停写，先查记录，不盲目重发。每个本地档案同一时间只接一项。暂停档案不会杀掉已运行的进程。管理员新发首行 `取消派单` 或 `暂停处理` 后，全单停工，确认旧执行已停止再用 `finish --id 原派单评论数字ID --result stopped` 释放在途任务。重新启动要发新首令。没有中央锁，不在两处用同一成员身份抢单。
