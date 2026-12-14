# 嵌入语义观察/模型契约（Oracle，共享工具）

**状态：** Draft（待维护者复核）。本文是显式契约，不是历史设计说明；签名定稿前不得据本文宣称 G0 通过。
**适用范围：** core-spec 共享工具 `.claude/skills/core-spec/tools/`（驱动 + 屏障 + 语料协议）。
**读者：** spec 作者、实现者、屏障维护者。
**依赖：** 由目标仓库选择并记录所需工具链与版本；AI/LLM 不进入确定性路径。

**命名约定：** 共享侧模型模块名用 `Oracle`（工具侧围栏 `ORACLE:<name>`），不以版本号作为语义名称。目标实现语言的类型、函数、常量、模块、配置项与文件名遵循目标仓库的命名约定；wire 协议既有版本字段除外。

---

## 0. 版本策略（旧语义保留，新语义 opt-in）

| 代 | 围栏标记 | 模型模块名 | 能力 |
|---|---|---|---|
| 旧（存量） | `<!-- SEMANTICS:<name> BEGIN/END -->` | `Semantics` | legacy/unverified：兼容路径；不满足本契约的新代严格判定条件 |
| 新（本契约） | `<!-- ORACLE:<name> BEGIN/END -->` | `Oracle` | 观察值入参的纯模型 + 严格迹线协议 + 显式拒绝 |

规则：

1. 新代按机器逐一 opt-in，不为迁移而改动未迁移的机器。
2. 混合规格分别运行默认共享语义门和 `--oracle` 门，分别保留两代评审记录与验证结果。命令见 [验证流程](../SKILL.md#验证流程)。
3. 某机器新代落地并全门绿后，迁移仍引用旧代的规格，再删除该机器的旧代块、标签、生成图及专属条文。按[产物失效与清理](../SKILL.md#产物失效与清理)处理对应评审、迹线和验收记录。共享旧迹线在剩余机器仍使用时保留。
4. 旧代门遇到仅有旧迹线或迹线缺失时默认退出 `3`，报告为 `legacy/unverified`。有合法旧迹线时可用 `--allow-legacy` 获得兼容退出码 `0`，结论仍为 legacy。

---

## 1. 确定性边界与实现约束

### 1.1 确定性路径

1. 判定路径由固定驱动编译提取出的 `Oracle`，并由屏障编排；具体编译器、驱动入口与依赖由目标仓库契约决定。
2. **驱动是离线判定器。** 实现不得链接、移植、转写或调用驱动，也不得把驱动判定结果作为运行时决策复用。实现只写观察。
3. **观察点只记录原始事实，零语义判断。** 观察点不读模型、不算后继、不把原始错误身份归类。
4. **effects 是真实发生的观察**，不是 `step()` 算出后写日志。
5. **模型只做判定，不生成数据**：真实时间、尝试次数、原始错误身份、对象身份、代际等由观察点以 `Observation` 传入；模型不得在自身内部“算出”这些值再回填。

### 1.2 实现侧约束

1. 实现平台、语言、依赖政策、FFI 边界及构建/测试入口由目标仓库契约决定，不由本契约预设。
2. 实现不得把离线驱动判定结果作为运行时决策复用；实现只记录观察。
3. 构建与测试结论如实报告。

---

## 2. 纯模型接口（`Oracle`，固定驱动调用）

### 2.1 观察值入参的 step

```haskell
-- 观察值：观察点在事件触发处捕获的原始输入，Read 进模型。
-- 公共 12 字段（driver 依赖；域不得删改）：
data Observation = Observation
  { obsEvent    :: Ev            -- 事件
  , obsObject   :: ObsId         -- 被观察对象的原始标识
  , obsGen      :: Int           -- 代际
  , obsRound    :: Int           -- 轮次
  , obsAtMs     :: Int           -- 本次事件实测时刻：**同一单调 elapsed 毫秒**（非 Unix 墙钟）
  , obsWaitStartMs  :: Int       -- 若本事件为一次等待完成点：本次等待开始（同一单调源）；否则 0
  , obsWaitEndMs    :: Int       -- 本次等待结束（= obsAtMs，同一单调源）；否则 0
  , obsScheduledMs  :: Int       -- 计划等待时长（模型按构型算出并核对；无等待为 0）
  , obsCooldownUntilMs :: Int    -- 本次实测的冷却截止时刻；无冷却为 0
  , obsRawErr   :: Maybe ObsId   -- **原始错误身份原文**（观察点逐字写；无错误为 Nothing）
  , obsErr      :: Maybe Err     -- 驱动按 ORACLE-ERRMAP 注入；迹线文本必须写 Nothing
  , obsRefs     :: [ObsId]       -- 相关对象身份，顺序即观测顺序
  , obsPayload  :: Payload       -- 领域自带类型化载荷
  } deriving (Eq, Ord, Show, Read)

-- 域可扩展的类型化载荷：driver 只 `read`/`show`，不解释其构子。
-- 通用 Read 天然支持域自定义值；**禁止**把计数塞进 obsRefs，也禁止假设初值为空。
data Payload = NoPayload | ...  deriving (Eq, Ord, Show, Read)

type ObsId = String   -- 观察点写的原始标识；模型不对其做字符串拼接

-- 模型种子：BEGIN 信封的 object/gen 注入，避免真实 object 与初始构型不符。
data Seed = Seed { seedObject :: ObsId, seedGen :: Int } deriving (Eq, Ord, Show, Read)
initialModel :: Seed -> Model

data Model = Model { ... }  deriving (Eq, Ord, Show, Read)   -- 完整构型，非 phase 投影

-- 有限抽象输入样本集（spec 声明）；BFS 只遍历它 × 可达构型。
-- samples 是抽象输入：直接携带抽象 obsErr（Err 构造子），不带原始身份、obsRawErr = Nothing；
-- 迹线才是 obsRawErr = 原始身份原文 + obsErr = Nothing（驱动注入）。
-- samples 有限 ≠ 全状态有界：带时间戳的构型实际无界，见 §3.1。
samples :: [Observation]

-- 唯一语义入口：观察值入参。Right = 合法观察；Left = 显式拒绝（含观察值与构型不符）。
step :: Model -> Observation -> Either Rejection (Model, [Effect])

-- 由 step 派生，禁止独立定义（单一事实源）。
enabled :: Model -> Observation -> Bool
enabled m o = case step m o of { Right _ -> True; Left _ -> False }

completion   :: Model -> Completion
invariants   :: Model -> [(PropName, Bool)]   -- 该构型的性质求值（Bool）
-- 业务见证：每条 (性质, 事件路径) 必须由真实迹线至少走通一次；图探索本身不满足它。
requiredWitnesses :: [(PropName, [Ev])]
bounded      :: Bool
bound        :: Bound                          -- bounded = False 时必填
progress     :: [ProgressDecl]
phase        :: Model -> Phase                 -- 仅视图/标签，非判定证据
marks        :: Model -> [Detail]
```

约束：

- **无 `edges`、无 `transition`。** 有界图枚举只靠 `samples` × `step`，不依赖模型自报边表。
- **观察值只能由 `Observation` 进模型**。模型可把实测值写进自身字段（构型承载事实），但不得凭空生成时间/次数/错误身份；`step` 对观察值的判定（等待是否等于期望、错误身份是否匹配、代际是否当前、身份是否在集内）返回 `Left` 即拒。
- `Model`/`Observation` 必须 `deriving (Eq, Ord, Show, Read)`；`Show` 输出**不得含 `|` 与 CR/LF**。空格、逗号、括号、引号允许（记录字段只按 `|` 切分，不在字段内部按逗号切分）。
- `Model`/`Seed`/`Observation`/`Payload`/`Ev`/`Err`/`Effect`/`Phase`/`Detail`/`PropName`/`Rejection`/`FairnessTag`/`Bound` 都派生 `Eq, Ord, Show, Read`。`Completion`/`FairnessTag` 另加 `Enum, Bounded`。`Ev` 和 `Err` 必须全零参并派生 `Enum, Bounded`，以枚举事件和错误类别。全零参的 `Phase` 同样派生 `Enum, Bounded`。`ProgressDecl` 的构造子含函数，无派生要求。`Model` 的 `Ord` 用于构型索引，`Observation`/`Err`/`Ev`/`Effect` 的 `Eq` 用于判定。
- 嵌入代码**零字符串字面量**；`ObsId` 的值来自迹线的 `read`，不在代码里出现。
- **`samples` 的身份 token 只能由非字符串字面量派生**（如 `show (n :: Int)`；不得写领域身份字面量）。真实身份只从迹线 `read`。
- **需要身份证据的事件不得留空 `obsRefs`**：当具体契约要求关联对象身份时，样本必须带派生 token；`obsRefs` 为空或缺失即 `Left ObservedMismatch`，**不做宽判**（宽判会让身份断言永不执行）。
- **幂等吸收写 `invariants`，不写 `ObservedMismatch`**：若具体契约规定重复输入被保留首次结果吸收，该观察是**合法 no-op**（`Right (m, [])`，可带域声明的效果），**不得**用 `Left ObservedMismatch` 表达设计意图——那会把合法迹线判红。重复不得改变构型这一性质写进 `invariants`，并可用连续重复事件作见证路径证明该分支被走通。`ObservedMismatch` 只留给“观察值与构型期望矛盾”（编号错、身份不在集合内、代际回退等）。
- **不可达占位显式拒绝**：不适用的事件返回 `Left NotEnabled`，不得自环 no-op。合法事件**可以**效果为空（`Right (m, [])`）；合法性只能由 `step` 的 `Right/Left` 判定，**绝不能**由“效果非空”推定。

### 2.2 拒绝与完成类型

```haskell
data Rejection
  = NotEnabled              -- 该事件/观察在该构型不适用（不可达占位 / 已终止 / 代际不符）
  | UnknownEvent            -- 事件不属于本机器的 samples 事件集
  | ObservedMismatch        -- 观察值与构型期望不符（等待时长、次数、错误身份、身份集、代际）
  deriving (Eq, Ord, Show, Read)

data Completion
  = Terminal                -- 设计终点：此后无 enabled 观察
  | Checkpoint              -- 非终止会话的合法暂停点（可被外部暂停/继续的稳定态）
  | Unfinished              -- 尚可前进（含瞬时在途态）
  deriving (Eq, Ord, Show, Read, Enum, Bounded)

data Bound = Bound { maxDepth :: Int, maxModels :: Int }
  deriving (Eq, Ord, Show, Read)

data FairnessTag
  = TaskStarted | TaskFinished | TaskCancelled
  deriving (Eq, Ord, Show, Read, Enum, Bounded)

-- 进展义务：只约束声明覆盖的迁移，不为异步环境事件证明降秩。
data ProgressDecl
  = Obligation PropName (Model -> Observation -> Bool) (Model -> Int)
    -- 名字、适用谓词、测度；适用时该迁移测度必须严格下降
  | AssumedFair FairnessTag
    -- 示例事件仅用于说明外部环境公平性假设；不绑定具体领域或固定驱动依赖
```

### 2.3 标签与围栏（新代独立命名）

- 新代标签围栏用 ```` ```ORACLE-LABEL:<machine> ````，与旧代 ```` ```LABEL:<machine> ```` 分离。旧代门只读旧围栏并校验标签不得引用不存在的 event；新代事件写进旧围栏会让旧门变红，故两代不得共用。
- 键：`state`（`Phase`）、`event`（`Ev`）、`detail`（`Detail`）、`note`（可选）。
- 完整性门检查前缀内构型的 `Phase` 和 `Detail`，以及样本集中的 `Ev`。视图中的边与图门统计的前缀内边一致。超出前缀的状态和边从视图省略。
- Labels 由屏障从 `ORACLE-LABEL:<machine>` 提取，生成驱动使用的数据模块；与旧代标签模块互不覆盖。
- 工具实现细节由工具源码及其维护文档定义；本契约说明模型文本与围栏规则。

---

## 3. 有界性、覆盖阈值与公平性

### 3.1 `bounded = True`（样本图前缀有限）

**`bounded = True` 只表示“在声明的 `samples` 与 `bound` 上限内的样本图前缀有限”，不表示全状态有界**：带时间戳/代数/身份的构型实际无界。无论 `bounded` 取值，**图探索总受 `bound` 上限约束**，报告必须写“样本前缀”，不得写“全可达集”。

驱动从 `initialModel (Seed …)` 起 BFS，后继由 `samples × step` 生成，给**最短反例**：

- **可达完成**。初始构型可以直接为 `Terminal`。其余完成证据要求经至少一步前缀内合法迁移到达 `Terminal` 或 `Checkpoint`。合法自环也算一步。初始 `Checkpoint` 单独出现时，图门报告 `FAIL completion-unreachable`。
- **死路**：可达 `Unfinished` 构型若对所有 `sample` 都 `Left`，是死路反例；`Terminal` 构型若仍有 `Right`，同样反例。
- **进展义务**：对每条 `Obligation`，仅在其适用谓词为真的迁移上要求测度严格下降；不适用迁移不受约束。违反即最短反例（含路径）。
- **不变式**：对每个可达构型求 `invariants`；任一 `False` 即最短反例。
- **业务见证由迹线判定**。`requiredWitnesses` 中的每条 `(性质, 事件路径)` 必须由真实迹线走通。`graph` 总是输出 `WITNESS DEFERRED <n>`，其中 `n = length requiredWitnesses`。有见证待判时，图门报告 `STRICT no`。
  **同一 `PropName` 可带多条不同路径**：每条都要被真实迹线各自走通一次；不得为省条目把两族事件合并成需要跨族连续的长序列（真实迹线不保证该连续）。
  **匹配口径（定死）**：在**同一 `(machine, object, gen)` 段内**按记录顺序找**连续**事件序列，至少命中一次；跨段拼接不算，子序列跳跃不算（需要跳过的事件必须显式写进路径）。**空路径 `[]` 不是恒真**：声明空路径即 `FAIL bad-witness`（退 2）。
- **见证未触达**：`tracecheck` 报 `UNVERIFIED <prop> required-path-unreached`（第三态，不是 `FAIL` 也不是 `PASS`），`strict=no`；语料补齐路径后才能转 PASS。
- **见证名与路径语义必须相符**：`(PropName, [Ev])` 的性质名要描述该事件路径的真实效果。名字与路径名实不符并不由机器判定，属评审门（G9）人工阻断项；路径语义漂移时改名字或改路径，不得靠改名迁就。
- **覆盖**。报告纳入前缀的构型数、前缀内合法迁移数和实际求值的构型×样本格数。深度或构型数量上限排除的边会标记截断。边界构型仍检查全部样本，以发现死路、终态仍可触发的迁移和进展义务违例。

### 3.2 `bounded = False`（状态空间无界）

- 驱动只检查 `bound` 声明的有限前缀（`maxDepth`、`maxModels`）；作为近似，用 `samples` 枚举前缀。
- 必须至少一条 `AssumedFair`；缺声明即门红。
- **禁止伪称无限状态证明**：报告写“前缀有界检查，非无限状态证明”，列出假设的公平性名。
- 真实值校验由迹线重放承担，不由前缀枚举宣称。

### 3.3 spec 领先实现

实现未落地时保持规格为 `Draft`，记录待补证据。迹线中的实际观察、后继或效果与模型不符时判 `FAIL`。缺少语料或声明的见证未触达时，按 §4.4 报 `UNVERIFIED`。

---

## 4. 迹线协议

### 4.1 语法（行协议）

```text
ORACLE-BEGIN <machine>|<object>|<gen>
ORACLE <machine>|<object>|<gen>|<round>|<seq>|<observation>|<from>|<to>|<effects>
...
ORACLE-END <machine>|<object>|<gen>|<outcome>
```

- 信封字段用 `|` 分隔。`machine` 和 `object` 都须非空，`object` 可含空格。`gen`、`round`、`seq` 必须落在 `1` 到驱动的 `maxBound :: Int` 之间。
- 迹线文件和驱动 stdin 使用 UTF-8。读取或解码失败按迹线门失败处理。
- `<observation>` = `show Observation`；`<from>`/`<to>` = `show Model`；`<effects>` = `show [Effect]`（Haskell 列表，如 `[EffectA,EffectB]`，空表写 `[]`）。
- 三类值均允许空格/逗号/括号/引号；**只禁 `|` 与 CR/LF**。记录按 `|` 切分，字段内部不再按逗号切分。
- `<gen>`/`<round>` 必须等于 `obsGen`/`obsRound`（冗余校验，不等即 `envelope-mismatch`）。
- `<seq>` 同一 `(machine, object, gen, round)` 内从 1 起、每次 +1；重复/跳号即拒。

合法 END 的 `outcome` 为 `terminal` 或 `checkpoint`，须与末条 `to` 的 `completion` 一致。

### 4.2 BEGIN/END 语义

- 一次只打开一个 `(machine, object, gen)` 段。一个合法 END 可结束整份语料，后续记录须由新的 BEGIN 开段。同一 `object` 的新段 `gen` 必须递增。重复报 `duplicate`，回退报 `foreign-generation`。
- BEGIN 使用信封中的真实 `object` 和 `gen` 计算 `initialModel`，随即检查初态上的 `invariants`。初态违规报 `FAIL invariant <prop> #<BEGIN 行号>`。段内首条记录的 `from` 须等于该初态，后续记录的 `from` 须等于前一条的 `to`。
- 非终止机器必须把**合法等待态**（可被外部暂停/继续的稳定态）声明为 `Checkpoint`；**瞬时在途态**保持 `Unfinished`，段止于 `Unfinished` 即拒。
- 非终止机器没有 `Terminal` 构型，完成由 `Checkpoint` 承担；`states`/`terminalStates`/`events` **不是导出项**，驱动从 `samples`（事件集）与可达构型（按 `completion`）自行计算。

### 4.3 示例（合成）

以下仅演示协议形状，字段与身份均为合成值，不代表实际系统或运行数据：

```text
ORACLE-BEGIN sample|object-1|1
ORACLE sample|object-1|1|1|1|Observation {obsEvent = EvBegin, obsObject = "object-1", obsGen = 1, obsRound = 1, obsAtMs = 1000, obsWaitStartMs = 0, obsWaitEndMs = 0, obsScheduledMs = 0, obsCooldownUntilMs = 0, obsRawErr = Nothing, obsErr = Nothing, obsRefs = [], obsPayload = NoPayload}|Initial|Active|[Started]
ORACLE-END sample|object-1|1|checkpoint
```

时间事实规则：所有时间字段使用同一单调 elapsed 时间源，不是 Unix 墙钟；系统时间校正不得参与等待或期限判定。时间校验只用独立观测值；计划时长必须等于模型计算值，实测耗时不得短于计划时长。模型不得要求实测差值恰等于计划值。期限判定采用契约规定的时刻差阈值，不要求进程真实睡眠满该时长。

### 4.4 退出码与三态（`tracecheck` / `graph` 共用）

| 退出码 | 含义 | 是否 strict pass |
|---|---|---|
| `0` | 全 PASS，且无 `FAIL`、无 `WARN`、无 `UNVERIFIED` | 是 |
| `1` | 用法错误（缺机器名/参数非法） | 否 |
| `2` | 存在 `FAIL`（拒绝矩阵/迹线不一致/图反例） | 否 |
| `3` | 无 `FAIL`，但存在 `UNVERIFIED`、`WARN` 或图门延后的正数见证 | **否** |

- **`UNVERIFIED` 不等于绿**：它是“证据未触达/待补”，退出码 `3`，不得计入 strict pass，也不得当作成功（这正是要避免的伪证明）。
- `--oracle` 屏障退出 `0` 表示机械门通过。退出 `3` 时报告视图、迹线、图或评审中的未验证项。退出 `2` 表示用法错误。驱动或评审进程失败、留档格式无效及当前留档中的未闭环 `BLOCKING:` 均使屏障退出 `1`，即使已有部分告警。缺少留档或哈希过期时，评审门返回 `3`。
- **空语料不得跳过即绿**：`requiredWitnesses` 非空而该机器 `traces/` 无任何 `.oracle` 时，屏障层报 `UNVERIFIED` 并置 `strict=no`（退 3）。声明条数只取 `graph` 输出的 `WITNESS DEFERRED <n>`（`n = length requiredWitnesses`，无条件输出，`n` 可为 0）；读不出按 `n > 0` 处理，不把缺少证据视为通过。无语料时不调用 `tracecheck`。
- 只有 `requiredWitnesses` 为空（`n = 0`，或无 `ORACLE` 块的旧代机器）且无语料时才允许跳过（屏障不红），但**该机器不计 strict pass**：屏障整体此时退 `3`（非绿·待补语料），只有全部机器都 strict pass 时才退 `0`。零证据不得算绿。
- **`n = 0` 且有语料时照常 strict 判定**：正常运行 `tracecheck`（见证列表为空，不产生 `UNVERIFIED`），只要其全部语料 PASS 且 `graph` 无失败行，该机器可 strict pass。与“有语料”的充要条件不冲突。
- **空文件 ≠ 无文件**：`.oracle` 文件存在但零记录时，交 `tracecheck` 按 §5 `empty` 判 `FAIL`（退 2）。“无语料”是屏障层判定（不调驱动），“空文件”是驱动层拒绝；两者不得混为一谈。
- **屏障组合判定**：各机器的编译与视图检查通过，图门无失败或未验证项，机器有语料且 `tracecheck` 退出 `0`，对应评审留档通过检查。真实运行的语料来源另按 §8 核实。
- 图门退出 `3` 且有唯一一条正数的 `WITNESS DEFERRED <n>`、一条 `STRICT no` 和无失败或告警时，由 `tracecheck` 判定见证。其他退出 `3` 的图门结果保持未验证。`COVERAGE` 报告记录样本覆盖情况。
- **屏障退出码映射**：`spec_barrier.py --oracle` 用 `0`=全部机器 strict pass；`1`=存在 `FAIL`（含驱动退 `2`、结构失败）；`2`=用法错误；`3`=无 `FAIL` 但有 `UNVERIFIED`/`WARN`（非绿）。驱动退出码映射：`0`→继续判；`2`→屏障 `FAIL`；`3`→屏障 `UNVERIFIED`（非绿）；`1`→屏障用法错误。
- **失败行统一格式**。`graph` 和 `tracecheck` 使用行首 `FAIL` 和小写类别。语料失败用 `#<n>` 标识实际文件行号，从 1 开始，可另附 `seq=<seq>`。整文件或声明错误用 `#0`。图反例用 `depth=`、`path=[…]` 或 `model=…` 定位。屏障使用行首 `FAIL` 和驱动退出码判定失败。
- **退出码 1/3 的用法**：`1` 只用于用法错误；`3` 只用于 `UNVERIFIED`/`WARN`（含零证据跳过机器）。

---

## 5. 严格拒绝矩阵（必须产生 `FAIL <case>` 且退出码非零）

| case | 触发 | 新代要求 |
|---|---|---|
| `empty` | 输入为空，或段内无记录 | 拒 |
| `garbage` | 行不匹配 §4.1 语法 | 拒 |
| `bad-observation` | 信封整数超出 `Int` 范围，或 `observation`/`from`/`to`/`effects` 不可 `Read`，或值内含 `|`/CR/LF，或必填字段缺失 | 拒 |
| `trace-encoding` | 迹线无法读作 UTF-8 | 拒（驱动退 2） |
| `not-enabled` | `step m o == Left NotEnabled`（不可达占位） | 拒 |
| `obs-mismatch` | `step` 因观察值不符返回 `Left ObservedMismatch` | 拒（含期望 vs 观测） |
| `after-terminal` | `completion m == Terminal` 后仍有记录 | 拒 |
| `missing` | 记录或 END 前没有打开的段，或前一段尚未结束就收到新 BEGIN，或已有记录的段缺 END | 拒 |
| `duplicate` | `seq` 重复或跳号；同 `(object, gen)` 段重开 | 拒 |
| `foreign-generation` | `gen` 回退或段内 `round` 回退 | 拒 |
| `envelope-mismatch` | 信封 `gen`/`round` ≠ `obsGen`/`obsRound` | 拒 |
| `machine-mismatch` | 记录 `machine` ≠ 语料机器 | 拒 |
| `from-mismatch` | `from` ≠ 上一条 `to` | 拒（含期望/实际） |
| `step-mismatch` | `to`/`effects` ≠ `step` 结果 | 拒（含期望 vs 实际） |
| `unknown-effect` | `effects` 含非 `Effect` 构造子 | 拒 |
| `unmapped-error` | `obsRawErr` 原始身份不在 `ORACLE-ERRMAP` | 拒 |
| `invalid-errmap` | `ORACLE-ERRMAP` 含未知目标，或有 `Err` 构造子缺少 raw 映射 | 拒（声明错误，驱动退 2） |
| `bad-witness` | `requiredWitnesses` 含空路径 `[]`（不存在的事件名在类型化声明下不可表达，由编译期拒绝） | 拒（声明错误，退 2） |
| `invariant` | BEGIN 初始化的构型或任一记录的 `to` 使 `invariants` 为 `False` | 拒（`FAIL invariant <prop> #<n>`，退 2） |


---

## 6. 原始错误身份映射（`ORACLE-ERRMAP:<machine>`）

- spec 用工具侧围栏 ```` ```ORACLE-ERRMAP:<machine> ```` 发布映射，逐行 `raw <原始身份字面量> = <Err 构造子>`。围栏是工具侧文本，不进入嵌入代码（保持零字符串字面量）。
- **观察点写原始身份，不归一化**：观察点在 `obsRawErr` 逐字写原始错误身份；迹线文本里 `obsErr` 必须为 `Nothing`（写 `Just _` 即 `bad-observation`，防伪造映射）。驱动按 `ORACLE-ERRMAP` 把 raw 映射为 `Err` 并注入 `obsErr` 后调用 `step`；表内没有的 raw 即 `unmapped-error`。
- 执行 `render`、`graph` 或 `tracecheck` 前，驱动枚举 `Err`，校验每个映射目标及完整覆盖。每个 `Err` 构造子至少需要一条 raw 映射。
- 存量 ORACLE 模型升级时，给零参 `Err` 补上 `Enum, Bounded` 并补齐映射。有参数的旧 `Err` 把判定用错误类别改成零参构造子，领域细节由观察载荷承载。
- **占位禁止进语料**：表未补齐前不得落活采集语料。映射字面量由实现侧在观察点接线时提供（真实变体名与底层 IO 身份原文），spec 侧只登记。

---

## 7. 多机器路由

1. 每个 `ORACLE:<machine>` 是独立机器，单独编译、验证和评审。机器名使用单个跨平台文件名组件，禁止路径分隔符、系统保留字符和设备名。比较同代机器名时考虑大小写和 Unicode 规范化。
2. 语料按机器分文件：`docs/specs/<name>/traces/<machine>.oracle`。
3. **一个机器只路由所属语料**：屏障按文件名取期望机器名，喂给对应机器的驱动实例；记录 `machine` 不一致即拒。
4. 跨机器不得混装同一文件；事件、效果、错误构造子不得跨机器解析。

---

## 8. 实现闭环（generate → replay → 反例负控）

采用 ORACLE 的严格验收须提供真实运行的迹线并记录其来源。屏障检查语料与模型的一致性，审计记录须给出语料对应的实现提交或工作树差异、实际运行命令和结果。G8 仍由独立 reviewer 核对实现和实际测试，可使用这些记录作为证据。

1. **generate**：实现真实执行时，观察点在迁移与效果触发处写 `.oracle` 语料（原始 `Observation`）。
2. **replay**：屏障把语料喂给对应机器驱动。语料格式、观察值或迁移与契约不符时报告 `FAIL`。声明的见证未触达时报告 `UNVERIFIED`。
3. **反例负控**：负例测试对 §5 每一类注入一个反例，必须全部被拒；任一未被拒即门红。
4. 每一次实跑只采集原始身份与事实；不得照模型伪造后继或效果。
5. 手工构造的语料只作工具测试夹具，不作为真实运行证据。
6. 实现的采集协议或所验证行为变化时，核对语料仍能代表当前运行。机器更名时，为现行机器重新采集，语料文件名和记录中的机器名要一致。模型、错误映射或见证变化时，重新重放并核对覆盖。来源、适用性及覆盖均成立的语料可继续支持当前严格验收。失败语料先调查并留证，再按[产物失效与清理](../SKILL.md#产物失效与清理)处理。

---

## 9. 门与工具布局

```text
.claude/skills/core-spec/tools/driver/SpecOracle.hs            # 固定驱动入口：render / tracecheck / graph
.claude/skills/core-spec/tools/driver/Driver/Oracle/Trace.hs   # 迹线解析 + 拒绝矩阵
.claude/skills/core-spec/tools/driver/Driver/Oracle/Graph.hs   # 前缀 BFS / 最短反例 / 覆盖
.claude/skills/core-spec/tools/driver/Driver/Oracle/Render.hs  # 视图渲染（非证据）
.claude/skills/core-spec/tools/driver/Driver/Oracle/Labels.hs  # ORACLE-LABEL 数据模块生成目标
.claude/skills/core-spec/tools/test_spec_oracle.py             # 负控（§5 全矩阵）
.claude/skills/core-spec/tools/test_corespec_oracle_extract.py # 围栏提取自测（不误吞旧代块）
.claude/skills/core-spec/tools/spec_barrier.py                 # --oracle 选择 ORACLE；--update-rendered 只更新生成图
```

| 门 | 判据 |
|---|---|
| 编译门 | `ghc -Wall` 编译 `Oracle` + `SpecOracle` 成功。警告如实报告，不得主张零 warning |
| 迹线门 | 每个 `traces/*.oracle` 重放通过。对每段初态和每条记录的 `to` 检查 `invariants`，任一 `False` 即 `FAIL invariant <prop> #<n>`（退 2）。检查 `requiredWitnesses` 的连续序列，未触达报 `UNVERIFIED`（退 3）。缺少语料按 §4.4 判定。 |
| 图门 | 用 `samples` 探索 `bound` 声明的前缀，检查不变式、进展义务和死路，并报告最短反例；前缀中没有任何不变式也失败。`bounded=False` 仍只检查有限前缀，并报告公平性假设。始终输出 `WITNESS DEFERRED <n>`；`n>0` 时置 `strict=no`。图门不判见证，也不自报 `UNVERIFIED` |
| 退出码 | 驱动与共享屏障的退出码映射见 §4.4 |
| 屏障组合判定 | 按 §4.4 汇总编译、视图、图、迹线和评审。按 §8 核实语料来源 |
| 负控门 | `test_spec_oracle.py` 覆盖 §5 全矩阵，每类必被拒 |
| 视图门 | `RENDERED-ORACLE:<name>` 围栏与驱动 render 一致（仅视图） |
| 评审门 | 使用 `spec_review.py --oracle` 生成材料、留档和检查。findings 首行保存材料里的 `hash: <16 位哈希>`，随后填写结论。留档须匹配当前模型、传递依赖及其他评审输入，无未闭环 `BLOCKING:` |

旧代兼容结果见 §0。
