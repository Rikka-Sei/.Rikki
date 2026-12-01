# 实验：`skills/core-spec`

- **目标对象**：`.claude/skills/core-spec/SKILL.md`
- **创建时间**：`2026-12-01`
- **目的**：横向比较不同规格表达与验证方案，筛选下一代核心规格形式。所有比较均以同一套基准题与机器可读评分表为准，不做无数据拍板。

## 四项硬目标

1. **跨端强表达能力**：同一套规格形式能覆盖后端（权限、事务、持久化）、前端（乐观更新、撤销重做、异步乱序、离线草稿）与客户端（离线并发同步、冲突合并、幂等重试）。
2. **精确无歧义且机器查冲突**：每条规则只有唯一语义，编译器或求解器可直接发现条文冲突、不可满足条件与无效分支，不依赖人工揣测散文。
3. **0 基础人类 3 分钟可审懂、同步改动成本低**：未学过形式化证明工具的读者可在 3 分钟内读懂核心规则与正反例；修改一条产品策略时改动量小，且不强迫重写测试适配器。
4. **大规模下的机械局部审核指标**：在几十万行代码库中，靠机器输出的局部指标（违约条文、悬空符号、过期外部契约、变异体幸存、未覆盖分支）定位漏洞，不靠人工通读全库。

## 实验纪律

- **区分调优题与盲测题**：`bench/dev`（T1–T3）用于迭代方案与横向对比；`bench/holdout`（T4）在 0 号基线完成打分后再独立冻结题面，开发期不得针对盲测题特化，防止过拟合。
- **隔离运行缓存**：编译产物、临时数据库与中间日志全部放入 `exp/skills/core-spec/.work/`（已被仓库 `.gitignore` 忽略），不得提交到版本库。
- **先保留 0 号基线，暂不合入主分支**：本地分支 `feat/core-spec-v2`（提交 `0d0f2e2`）暂不合并到主分支，先在 `exp/skills/core-spec/candidates/` 中登记为 0 号基线选手 `00-lean-v2-clauses`，跑出量化分数后再决定是否合入或继续演进。
- **不改题迁就选手**：任何候选方案不得为了提高分数修改 `exp/skills/core-spec/bench/tasks.md`、`exp/skills/core-spec/bench/tasks/` 下的单题文件或放宽 `exp/skills/core-spec/bench/rubric.json` 红线。

## 目录说明

```text
exp/skills/core-spec/
├── meta.json                               # 子实验元数据（状态与目标对象）
├── README.md                               # 本实验总纲（本文件）
├── bench/
│   ├── rubric.json                         # 机器可读的四维打分表与通过红线
│   ├── scorer.py                           # 独立红线评分脚本（支持 --run-dir 与 --self-test）
│   ├── tasks.md                            # 跨类型四道基准题汇总清单
│   └── tasks/
│       ├── T1-backend-philata.md           # T1：后端权限与事务（dev）
│       ├── T2-frontend-form.md             # T2：前端交互状态（dev）
│       ├── T3-client-sync.md               # T3：客户端离线并发同步（dev）
│       └── T4-holdout-placeholder.md       # T4：跨模块多规则叠加（holdout 占位）
├── candidates/
│   ├── README.md                           # 候选选手登记表（含 0 号基线与待对比槽位）
│   └── 00-lean-v2-clauses.json             # 0 号基线候选配置（manual 模式）
├── runs/
│   └── README.md                           # 每轮批次记录、raw 实测 JSON 与核验要求
└── .work/                                  # 本地临时运行缓存（被 .gitignore 忽略）
```

## 常用命令

```bash
make -C exp score EXP=skills/core-spec RUN=<YYYY-MM-DD>-<批次>
python3 exp/skills/core-spec/bench/scorer.py --self-test
```
