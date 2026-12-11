# tools/ 说明

本目录是当前 core spec 自带的验证工具，从 `.claude/skills/core-spec/templates/tools/` 复制而来，**随 spec 独立维护，不与其他 spec 共享**。

| 文件 | 作用 | 何时必须 PASS |
|---|---|---|
| `audit_manifest.json` | 唯一事实源：术语、决策、代码契约、测试锚点、屏障命令 | 每次修改 spec 后同步更新 |
| `audit_spec.py` | 结构审计器（G0 标题/非空正文及 G1/G3/G4/G5 的机器可验证部分；不检查图的语义） | 每次修改 spec 后 |
| `spec_markdown.py` | `audit_spec.py` 依赖的标题、围栏和标记扫描器 | 与审计器一同复制和更新 |
| `test_audit_spec.py` | 审计器负例自测，保证审计器自己会失败 | 每次修改审计器规则后 |
| `barriers.py` | 验收屏障运行器 | spec 为 authoritative 时必须全绿 |

`spec_file` 和 `repo_root` 相对 `audit_manifest.json` 所在目录解析。标准布局中，`../spec.md` 指向正文，`../../../..` 指向项目根目录。屏障命令的工作目录是项目根目录。

## 标准验证顺序

以下命令在 `docs/specs/<name>/` 执行。

```bash
python tools/test_audit_spec.py
python tools/audit_spec.py
python tools/barriers.py
```

有嵌入模型时，继续从仓库根运行共享 `spec_barrier.py`。SEMANTICS 使用默认命令，ORACLE 使用 `--oracle`，两代共存时分别执行。完整命令及各代评审留档约定见技能的「验证流程」。

## 状态约定

- 正文状态与 `audit_manifest.json` 的 `spec_status` 一致。Draft 可暂缺代码、测试锚点和屏障命令。
- Authoritative 至少声明一个必需测试锚点和一条屏障命令。所有必需锚点都须命中真实测试声明，现行契约与代码一致，废弃契约零命中。
- 实际运行屏障并记录结果。Authoritative 要求所有屏障命令通过。
- `barriers.py` 与 `audit_spec.py` 共用状态和证据检查。迁移定制工具时同步适配两处入口。

## 变更规则

1. 任何行为变更：先更新 `spec.md` 的 §1.0 设计图景，再同步正文、§9 决策日志及本目录 manifest；`audit_baseline` 只标记已验证的结构审计规则，不证明设计正确。
2. 禁止先改代码再补 spec；spec 与代码必须同批提交。
3. 增加审计规则时必须同时给 `test_audit_spec.py` 增加对应负例。

## 工具更新记录

用 `/core-spec-upgrade` 评估技能模板的新版本。确认升级或保留后在此记录决定，便于后续维护者复核。

| 字段 | 记录内容 |
|---|---|
| 评估日期和负责人 | 此次决定的日期及负责人 |
| 本地基线和目标 | 当前 `audit_baseline`、所评估的目标基线及模板 Git 引用或文件指纹 |
| 决定和依据 | 升级、保留旧版或阻断，附适用规则、等价检查或缺少的条件 |
| 验证证据 | 实际运行的命令、结果及可查阅的位置 |
| 复查触发条件 | 后续行为变更、依赖可用、模板规则变化等与本决定相关的条件 |
