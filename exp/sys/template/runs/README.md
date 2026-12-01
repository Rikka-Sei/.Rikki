# 运行记录说明（`{{CATEGORY}}/{{NAME}}`）

每轮实验按 `runs/YYYY-MM-DD-<批次名>/` 建目录，保存：

- `raw/<task_id>__<candidate_id>.md`：各组原始输出文本。
- `scores.json`：由 `bench/scorer.py` 生成的统一格式打分文件。
- `report.md`：本轮命令、退出码、对比结果与诚实边界说明。

重型缓存与原始长轨迹统一存放在 `../.work/`，不提交进 Git。
