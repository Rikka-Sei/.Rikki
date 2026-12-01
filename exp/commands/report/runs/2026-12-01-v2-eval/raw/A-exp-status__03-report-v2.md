### 1. 实验场定位与评测流程

`exp/skills/core-spec/` 是面向 `.claude/skills/core-spec/SKILL.md` 的横向对比实验场（建于 `2026-12-01`），用同一套基准题与机器可读评分表比较不同规格写法及验证方案，凭实测数据筛选下一代核心规格形式。

```text
登记候选方案 (candidates/<编号>.json)
  ──► bench/dev 调优题实测 (T1 后端 / T2 前端 / T3 客户端)
        ──► 写入 runs/<批次>/raw/<task>__<candidate>.json
              ──► bench/scorer.py 校验红线与否决项 ──► 生成 scores.json + report.md
                    ──► [0 号基线 T1–T3 完成后] 独立编写并冻结 T4 盲测题
                          ──► 全部候选在 bench/holdout (T4) 一次盲测归档 ──► 决定合入或继续演进
```

实验围绕 4 项硬目标筛选方案：
1. **跨端强表达**：同一规格形式覆盖后端（权限、事务、持久化）、前端（乐观更新、撤销重做、异步乱序、离线草稿）、客户端（离线并发同步、冲突合并、幂等重试）。
2. **精确无歧义且机器查冲突**：每条规则只有唯一语义，由编译器或求解器直接检出条文冲突、不可满足条件与无效分支。
3. **0 基础 3 分钟可审懂、同步改动成本低**：未学过形式化证明工具的读者 3 分钟内读懂核心规则与正反例；改单条产品策略改动行数少，不强迫重写测试适配器。
4. **大规模机械局部审核**：几十万行代码库中，靠机器输出的局部指标（违约条文、悬空符号、过期外部契约、变异体幸存、未覆盖分支）定位漏洞，不靠人工通读全库。

### 2. 方案评判机制

#### 四维评分与通过红线（`bench/rubric.json` v1.0 与 `bench/scorer.py`）

每维度 `0-5` 分；触发任一红线或一票否决项即不得判通过。`bench/scorer.py` 会将未实测项（`null`）及非法数值（`NaN`、`inf`、整数项出现小数）一律判为不通过，输出 `scores.json` 的通过状态与失败红线清单。

| 维度 | 核心测量指标 | 强制通过红线 |
|---|---|---|
| `expressiveness`<br>跨端表达能力 | `supported_domains`、`modeled_rules_ratio`、`unmodeled_critical_behaviors`、`escape_hatches_used` | 覆盖 `backend`/`frontend`/`client`；正式建模率 `= 1.0`；未建模关键行为 `= 0` |
| `precision_and_conflict_detection`<br>精确无歧义与机器检冲突 | `conflict_detection_recall`、`mutant_kill_rate`、`false_green_count`、`deterministic_offline_verdict` | 矛盾条文检出率 `= 1.0`；变异体击杀率 `= 1.0`；假绿次数 `= 0`；去 AI 离线复现 `= true` |
| `human_auditability_and_change_cost`<br>0 基础可读性与同步改动成本 | `novice_comprehension_seconds`、`novice_quiz_accuracy`、`single_policy_change_lines`、`adapter_edits_for_policy_change` | 读懂耗时 `<= 180` 秒；边界判断题正确率 `>= 0.9`；单策略变更修改适配器 `= 0` 次 |
| `large_scale_audit_metrics`<br>大规模机械局部审核指标 | `incremental_check_seconds`、`full_repo_read_required`、`local_metrics_reported`、`localization_precision` | 需通读全库 `= false`；报错精准定位率 `>= 0.95`（期望报告违约条文、过期外部契约、悬空符号、变异体幸存） |

**4 项一票否决条件（`disqualifiers`）**：
- `zero_evidence_reported_as_pass`：无实测证据却报通过
- `silent_accept_on_unknown_input`：对未知输入静默放行
- `spec_weakened_during_implementation_without_baseline_update`：实现期未经基线更新私自放宽规格
- `requires_llm_in_verdict_path`：判定过程依赖大模型

#### 基准测试题集（`bench/tasks.md` 与 `bench/tasks/`）

| 题号 | 分组 | 业务场景 | 关键检验点 |
|---|---|---|---|
| `T1` | `bench/dev` | 后端权限与事务（Philata 邮集恢复、成员归属、分享链接） | 历史修订恢复与原子回滚、404/200 权限边界、单处策略切换、矛盾修订计数报错、负控变异体击杀、关联真实 C 头文件与公开路由触发外部契约复核 |
| `T2` | `bench/dev` | 前端交互状态（自动保存复杂表单） | 乐观更新与撤销栈、异步乱序响应不覆盖新值、离线草稿联网顺序同步、策略切换、乱序与不可达提交态机检、负控变异体击杀、非前端人员 3 分钟读懂 |
| `T3` | `bench/dev` | 客户端离线并发同步（多端笔记/清单） | 双端离线修改确定性合并且不静默丢数据、操作 ID 幂等重试、版本漂移冲突处理、策略切换、矛盾合并规则报错、负控变异体击杀、正反例时序定位条文 |
| `T4` | `bench/holdout` | 跨模块多规则叠加策略与配额（占位） | 权限角色、配额扣减、时间窗口限流、例外豁免叠加；待 0 号基线完成 T1–T3 后独立编写冻结，一次盲测 |

### 3. 已准备内容与不改边界

已建立 13 个文件（1 个仓库忽略配置、12 个实验场文件）：

```text
.gitignore                                              已加规则: exp/**/.work/（隔离临时编译产物、临时库与日志）
exp/skills/core-spec/
├── meta.json                                           已完成: 子实验元数据（status=active，target 指向 core-spec/SKILL.md）
├── README.md                                           已完成: 四项硬目标、实验纪律、目录结构与评分命令
├── bench/
│   ├── rubric.json                                     已完成: 四维评分表、红线、4 项一票否决与运行记录模板（v1.0）
│   ├── scorer.py                                       已完成: 红线校验脚本（evaluate_record/score_run，支持 --run-dir 与 --self-test）
│   ├── tasks.md                                        已完成: T1–T4 基准题汇总清单
│   └── tasks/
│       ├── T1-backend-philata.md                       已完成: T1 独立题面（bench/dev）
│       ├── T2-frontend-form.md                         已完成: T2 独立题面（bench/dev）
│       ├── T3-client-sync.md                           已完成: T3 独立题面（bench/dev）
│       └── T4-holdout-placeholder.md                   仅占位: T4 题材边界、冻结时机与防过拟合纪律（无正式题面）
├── candidates/
│   ├── README.md                                       已完成: 选手登记表（00 已登记，01–03 空槽位）与新增规则
│   └── 00-lean-v2-clauses.json                         已完成: 0 号基线配置（mode=manual，指向 feat/core-spec-v2@0d0f2e2）
└── runs/
    └── README.md                                       已完成: 批次目录命名、raw/scores/report 格式模板与 UNVERIFIED 纪律
```

```text
不改
├── .claude/skills/core-spec/SKILL.md                   实测筛选完成前不直接修改线上规格文件
├── feat/core-spec-v2 (提交 0d0f2e2)                     暂不合入主分支，先作为 0 号基线跑出量化分数
├── exp/skills/core-spec/bench/tasks.md 及 tasks/*      任何候选方案不得修改题面迁就得分
├── exp/skills/core-spec/bench/rubric.json              任何候选方案不得放宽红线或一票否决条件
├── T4 盲测隔离范围                                      T4 冻结前，禁止任何候选针对配额或时间窗口做专属语法特化
└── 版本库提交范围                                       exp/skills/core-spec/.work/ 运行缓存一律不提交
```

### 4. 尚未开始的工作

| 事项 | 当前状态 | 缺失交付物 / 阻塞依赖 |
|---|---|---|
| 0 号基线 `00-lean-v2-clauses` 实跑打分 | 仅完成元数据登记（`manual` 模式） | 尚未在 T1–T3 跑出 `runs/<批次>/raw/*.json`、`scores.json` 与 `report.md` |
| 候选方案 `01`、`02`、`03` 立项与实现 | 均为空槽位（仅在 `candidates/README.md` 写了备选方向） | 尚未确定路线、建立 `<编号>.json` 与对应规格/校验工具 |
| `T4` 留出盲测题编写与冻结 | 仅占位文件 `T4-holdout-placeholder.md` | 依赖 0 号基线完成 T1–T3 打分后，再独立编写完整题面、正反例故事与变异体清单 |
| 评分器与校验命令实跑 | 未运行 | 尚未实跑 `python3 exp/skills/core-spec/bench/scorer.py --self-test` 及 `make -C exp score` / `make -C exp check` |

### 5. 待负责人拍板事项

1. **锁定基准题与评分红线**：确认 T1–T3 题面与 `rubric.json` 红线阈值（特别是 0 基础可读性 `<= 180` 秒、测验正确率 `>= 0.9`、单策略变更改动适配器 `= 0` 次、冲突检出率与变异体击杀率 `= 1.0`、局部定位精度 `>= 0.95`）是否直接生效，还是需要调整某项指标阈值。
2. **启动 0 号基线实跑并确定人工可读性测试办法**：确认是否立即安排 `00-lean-v2-clauses`（`feat/core-spec-v2@0d0f2e2`）执行 T1–T3 实测；明确 `novice_comprehension_seconds` 与 `novice_quiz_accuracy` 的 0 基础受试人选、题量与计时方式。
3. **拍板 `01`–`03` 候选方向与优先级**：从预留的 3 个备选方向（`01` 高可读声明式表格/DSL 编译到 Lean 或 SMT、`02` 状态机与时序性质检查、`03` 模型驱动属性测试与反向反例合成）中决定先做哪几个、是否补充其他方案。
4. **指定 `T4` 盲测题独立出题人与隔离流程**：明确 T4 由谁在 0 号基线跑完后独立编写题面与变异体清单，确保参与 `bench/dev` 调优的方案开发方提前看不到盲测细节。
5. **明确 `feat/core-spec-v2` 的合入条件**：确认必须等 0 号基线与至少一个新候选完成 T1–T3 对比后再决定合入或替代，还是满足特定红线即可先合入主分支。

### 6. 阅读与验证边界

- **已验证**：静态通读上述全部 13 个文件（`.gitignore`、`meta.json`、`README.md`、`bench/rubric.json`、`bench/scorer.py` 全文 207 行、`bench/tasks.md`、`bench/tasks/T1..T4`、`candidates/README.md`、`candidates/00-lean-v2-clauses.json`、`runs/README.md`）。
- **未验证**：受当前运行环境限制，未执行 `scorer.py --self-test` 与 `make -C exp` 命令，未列举 `runs/` 下是否已建有按日期命名的批次目录，也未读取 `feat/core-spec-v2@0d0f2e2` 分支源码。

如需进一步核查，可展开读取 `feat/core-spec-v2` 分支内的 `CoreSpec.lean` 与校验脚本，或实跑 `scorer.py --self-test` 与 `make -C exp check`。
