# 候选选手登记表（`exp/skills/core-spec/candidates/`）

每个候选方案独立编号（`<两位序号>-<简短代号>`），在同一套 `exp/skills/core-spec/bench/tasks.md` 与 `exp/skills/core-spec/bench/rubric.json` 上公平对比。

## 已登记选手与预留槽位

| 编号 | 名称 | 来源 / 状态 | 核心思路 | 备注 |
|---|---|---|---|---|
| `00-lean-v2-clauses` | CoreSpec v2 Lean 基线 | 本地分支 `feat/core-spec-v2` 提交 `0d0f2e2`（已冻结作 0 号基线，暂不合入主分支） | `NamedClauses` + 20 行 `CoreSpec.lean` + `lakefile.toml` + `spec_check`/`spec_replay`/`spec_doc_check` | 对标所有后续方案的参照基线 |
| `01-<待定>` | 待登记方向 1 | 空槽位 | 待定（例如：高可读声明式表格/DSL 编译到 Lean 或 SMT 求解器） | 重点突破 0 基础 3 分钟可读性 |
| `02-<待定>` | 待登记方向 2 | 空槽位 | 待定（例如：状态机 + 时序性质检查，强化前端竞态与离线并发同步） | 重点验证 T2 / T3 表达与冲突检测 |
| `03-<待定>` | 待登记方向 3 | 空槽位 | 待定（例如：模型驱动属性测试 / 反向反例合成与局部覆盖指标） | 重点验证大规模局部审核指标 |

## 新增候选规则

1. 在 `exp/skills/core-spec/candidates/<编号>.json` 登记候选元数据（`id`、`label`、`mode` 等，供 `make -C exp check` 校验），如需附带复现说明与工具链依赖，可在 `exp/skills/core-spec/candidates/<编号>/README.md` 补充。
2. 候选只负责提供规格写法与对应校验流程，不得修改 `exp/skills/core-spec/bench/` 下的题目或打分红线。
3. 所有候选必须先在 `bench/dev`（T1–T3）完成记录，再统一按冻结规则进入 `bench/holdout`（T4）盲测。
