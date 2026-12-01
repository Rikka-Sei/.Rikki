PYTHON ?= python3
TYPE ?=
NAME ?=
TARGET ?=
EXP ?=
RUN ?=
MODEL ?=
THINKING ?=
MAX_TIME ?= 180
MAX_COST ?= 1.0
DRY_RUN ?= 0
.DEFAULT_GOAL := help

.PHONY: help new list check test run score

help:
	@printf '%s\n' \
		'make -C exp new TYPE=<skills|commands|topics> NAME=<slug> [TARGET=<path>]  新建标准子实验' \
		'make -C exp list                                                           列出所有子实验状态' \
		'make -C exp check                                                          校验目录结构与 JSON 合法性' \
		'make -C exp test                                                           运行 sys 单测与全部评分器自检' \
		'make -C exp run EXP=<cat/name> RUN=<run-id> [DRY_RUN=1] [MODEL=...]        用 omp 跑候选×题面矩阵' \
		'make -C exp score EXP=<cat/name> RUN=<run-id>                              运行独立评分器生成 scores.json'

new:
	@test -n "$(TYPE)" && test -n "$(NAME)" || { printf '%s\n' '用法: make -C exp new TYPE=<skills|commands|topics> NAME=<slug> [TARGET=<path>]' >&2; exit 1; }
	$(PYTHON) sys/exp.py new "$(TYPE)" "$(NAME)" $(if $(TARGET),--target "$(TARGET)",)

list:
	$(PYTHON) sys/exp.py list

check:
	$(PYTHON) sys/exp.py check

test:
	$(PYTHON) -m unittest discover -s sys/tests -v
	$(PYTHON) sys/exp.py test-scorers

run:
	@test -n "$(EXP)" && test -n "$(RUN)" || { printf '%s\n' '用法: make -C exp run EXP=<cat/name> RUN=<run-id> [DRY_RUN=1]' >&2; exit 1; }
	$(PYTHON) sys/runner_omp.py --exp "$(EXP)" --run-id "$(RUN)" \
		$(if $(MODEL),--model "$(MODEL)",) \
		$(if $(THINKING),--thinking "$(THINKING)",) \
		--max-time "$(MAX_TIME)" --max-cost "$(MAX_COST)" \
		$(if $(filter 1 true yes,$(DRY_RUN)),--dry-run,)

score:
	@test -n "$(EXP)" && test -n "$(RUN)" || { printf '%s\n' '用法: make -C exp score EXP=<cat/name> RUN=<run-id>' >&2; exit 1; }
	$(PYTHON) "$(EXP)/bench/scorer.py" --run-dir "$(EXP)/runs/$(RUN)"
