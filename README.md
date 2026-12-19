# rick_skills

Rick 的个人 Agent Skills 公共仓库（personal, public agent skills）。

## 安全门禁（硬性）

本仓库禁止一切 API 密钥、令牌、私钥、凭证入库：

- 已开启 GitHub Secret Scanning + Push Protection，命中即被 GitHub 拒收。
- 发布前必须通过 `rick-skill-pub` 技能的本地三道扫描：文件名黑名单、已知令牌正则、硬编码赋值扫描。
- 任何疑似命中：只允许报告「文件 + 行号 + 风险类型」，禁止展示内容本身；必须先脱敏，重扫通过后才能发布。
- 禁止 force push、禁止改写历史。

## 技能索引

| 技能 | 用途 | 路径 |
| --- | --- | --- |
| rick-skill-pub | 把任意技能通过安全门禁发布到本仓库的发布器 | [skills/rick-skill-pub](skills/rick-skill-pub/) |
| rick-dev | 2.0 开发与交付。小改按目标实测，按需接入 BD 专项验收、协作、部署与复盘 | [skills/rick-dev](skills/rick-dev/) |
| rick-visual | Rick Visual Studio 个人与电商视觉套装。创作、改图、商品核对、素材索引、短片剪辑与混音、多版对比、审片 | [skills/rick-visual](skills/rick-visual/) |
| gm030-agent-dev | 多 Agent 开发编排：Codex 设计、ZCode 实现、Hermes 调度验收；七步循环、防重复派发、超时与恢复核对、可选 worktree 并行 | [skills/gm030-agent-dev](skills/gm030-agent-dev/) |
| rick-mission-command | Issue 任务式指挥，支持自定义团队、多人并行调研和开发、按依赖汇总、改派、定向返工与编号查验 | [skills/rick-mission-command](skills/rick-mission-command/) |
| nsis-pack | NSIS 封包能力：把任意 Windows 应用构建产物（来源不限）封装成专业安装包——安装/升级覆盖/卸载/快捷方式/静默安装/版本元数据，模板真机验证全链路通过，附发布仪式与 13 条实战踩坑 | [skills/nsis-pack](skills/nsis-pack/) |
| mashup-pipeline | 混剪成片流水线：剪辑单 → 切段/拼接/字幕/混音一站式出片，支持自动避废段、模糊去水印、原声开关与确定性输出 | [skills/mashup-pipeline](skills/mashup-pipeline/) |
| video-mashup-tagger | 视频素材打标索引：增量扫描出 video_meta.csv、批量抽帧拼图、产出 index.csv（可用区间/景别/动作/废段），操作自动留痕 | [skills/video-mashup-tagger](skills/video-mashup-tagger/) |
| video-bgm-local | BGM 与配音：ComfyUI 生成配乐、IndexTTS2 零样本克隆配音并按目标语速校正、混入视频（HTTP 取件，无需共享盘） | [skills/video-bgm-local](skills/video-bgm-local/) |

> 索引由 `rick-skill-pub` 在每次发布时自动维护。
