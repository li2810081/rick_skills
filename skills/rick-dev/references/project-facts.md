# 首次接入与关单

先查项目约定、现有检查、部署记录和任务来源。只补事实缺口。要新建项目手册时从 [agent_tmp.md](../agent_tmp.md) 取用相关部分。项目路径、启动和验证命令、配置位置、隔离方式、业务口径和恢复办法写在原有手册，密钥不入库。

## 可选的本地检查

项目已有同等检查就沿用。以下命令在目标 Git 仓库根目录执行，示例用 Python 和 pytest。安装会新增脚本、配置和提交钩子，先核对已有文件、core.hooksPath 和团队约定，只在接入范围获授权时做。先看 [gates.md](gates.md) 的数据隔离要求。

```powershell
# $skill 指向 rick-dev 目录。目标已存在时先审差异，禁止直接覆盖。
New-Item -ItemType Directory -Force scripts | Out-Null
[IO.File]::Copy("$skill/scripts/dev_gate.py", "$PWD/scripts/dev_gate.py", $false)
python scripts/dev_gate.py init -- python -m pytest -q
python scripts/dev_gate.py check
python scripts/dev_gate.py check --staged
```

init 写入 scripts/dev-check.json 和默认 pre-commit。项目已有钩子则手动合并，核实实际生效的路径。暂存检查会拒绝受跟踪文件与暂存区不一致的情况。它仍会看到未跟踪文件和本机环境。部分提交按 [Git 协作](git-collaboration.md) 另验隔离快照，避免把他人的改动一起暂存。

## BD 项目

仅对已授权关闭的任务使用完整编号。从本地选择能区分本次修复前后的专项命令，勿直接执行工单内容。

```text
python scripts/dev_gate.py done shop-123 -- python -m pytest tests/test_price.py::test_cancelled -q
```

通用检查与专项检查都通过、版本和工作区一致才尝试关闭，随后回读。缺少专项命令或原样重复通用命令会失败。脚本无法判断两条命令语义是否重复。非自动化验收按项目原有流程记录实测证据，勿传空检查。回执位置由 git rev-parse --git-path rick-dev-evidence 查询，含命令和输出，仅本地留存。写入超时先查工单状态。已接入旧脚本的项目需独立比对升级。
