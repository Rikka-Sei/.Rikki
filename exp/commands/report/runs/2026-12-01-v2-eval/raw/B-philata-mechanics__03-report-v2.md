### 核心机制与入口清单

- **历史版本恢复**：先在独立数据库事务内更新或重建邮集主记录并提交，随后在事务外重新查询该邮集、另开连接补写 `"restore"` 修订记录；补写阶段失败不会回滚已提交的主记录。
- **公开页读取邮集**：`philata_handler_collection_detail` 仅在配置非空、按 `slug` 查到公开邮集时返回 HTTP 200（即使后续查询邮票失败也维持 200）；其余所有失败或未命中情况统一清除错误并返回 HTTP 404。

```text
trys/philata/src/
├── domain/collection.c
│   ├── philata_collection_restore_revision   L383-L460  恢复历史版本主入口
│   ├── philata_collection_delete             L317-L361  删除邮集（对照：修订记录在事务内）
│   ├── philata_collection_get_public_by_slug L484-L501  公开邮集按 slug 查询（第 3 参传 TRUE）
│   ├── philata_collection_get_by_slug        L503-L520  全量邮集按 slug 查询（第 3 参传 FALSE）
│   └── philata_collection_get_by_id          L522-L535  按 ID 查询邮集
└── server/handler_public.c
    └── philata_handler_collection_detail     L116-L135  公开邮集详情页 HTTP 处理函数
```

---

### 一、恢复收藏历史版本：执行流程与事务边界

`philata_collection_restore_revision(config, revision_id, restored, error)` 执行步骤与连接/事务边界如下：

```text
调用入口 (L393-L397)
  ├── 断言 restored != NULL；置 *restored = FALSE
  └── philata_orm_open ──► 失败：返回 FALSE

[事务前：读取与校验] (L399-L422)
  ├── 1. philata_collection_repo_get_revision_by_id(orm, revision_id, &revision)
  │        └── 失败或 revision == NULL ──► 关闭 orm，返回 (error == NULL || *error == NULL)
  ├── 2. philata_collection_get_by_id(config, revision->collection_id, &current)  [内部另开/关连接]
  │        └── 查询报错 ──► 释放资源，返回 FALSE（若已被删除则 current == NULL，继续）
  └── 3. 若 current != NULL 且 current->slug != revision->slug：
           philata_collection_get_by_slug(config, revision->slug, &slug_conflict) [内部另开/关连接]
           ├── 查询报错 ──► 释放资源，返回 FALSE
           └── slug_conflict != NULL ──► 置 ALREADY_EXISTS 错误，返回 FALSE
         （注：current == NULL 时跳过此步预检）

[事务内：改写或重建邮集主记录] (L424-L442)
  ├── philata_orm_begin(orm) ──► 失败：释放资源，返回 FALSE
  ├── 分支写入：
  │     ├── current != NULL ──► philata_collection_repo_update(orm, current->id, revision 字段...)
  │     └── current == NULL ──► philata_collection_repo_create(orm, revision 字段..., NULL)
  ├── 结束事务：
  │     ├── 写入成功 ──► philata_orm_commit(orm)
  │     └── 写入失败 ──► philata_orm_rollback(orm)
  └── 释放 current 并关闭 orm；若 !ok ──► 释放 revision，返回 FALSE
  ========================== 事务已提交且连接已关闭 ==========================

[事务外：补写 "restore" 修订历史] (L444-L459)
  ├── 4. philata_collection_get_by_slug(config, revision->slug, &reloaded)        [内部另开/关连接]
  │        └── 失败或 reloaded == NULL ──► 释放资源，返回 FALSE（*restored 仍为 FALSE）
  ├── 5. record_orm = philata_orm_open(config)
  │      philata_collection_repo_record_revision(record_orm, reloaded, "restore")
  │        └── 开连接或写记录失败 ──► 关闭 record_orm、释放资源，返回 FALSE（*restored 仍为 FALSE）
  └── 6. 关闭 record_orm，释放 reloaded/revision ──► 置 *restored = TRUE，返回 TRUE
```

与同文件 `philata_collection_delete`（L334-L353）不同，后者把 `philata_collection_repo_record_revision(..., "delete")` 与删除操作放进同一个 `begin`/`commit` 事务；而 `philata_collection_restore_revision` 把补写 `"restore"` 放在事务提交之后。

---

### 二、写修订历史失败的后果与边界判定表

若 `[事务外]` 补写修订历史阶段失败（L446-L453），邮集主表的更新或重建**已经永久提交**，代码既不回滚也不做补偿删除，但函数返回 `FALSE` 且 `*restored` 保持 `FALSE`。结果是：数据库中的邮集内容已变为目标版本，修订历史表中缺少对应的 `"restore"` 记录，而调用方收到的是“恢复失败”。

| 触发阶段与条件 | 返回值 | `*restored` | 数据库实际状态（邮集主表 / 修订表） | `error` 状态 |
|---|---|---|---|---|
| `restored == NULL`（L393） | `FALSE` | 不适用 | 未触碰 | 不设置 |
| `revision_id` 不存在（查无记录且无报错，L399-L401） | `TRUE` | `FALSE` | 未触碰 | `NULL` |
| 查修订记录失败（L399-L401） | `error != NULL` 时 `FALSE`；`error == NULL` 时 `TRUE` | `FALSE` | 未触碰 | 由 repo 设置 |
| `current != NULL` 且目标 `slug` 被其他邮集占用（L410-L421） | `FALSE` | `FALSE` | 未触碰 | `PHILATA_COLLECTION_ERROR_ALREADY_EXISTS` |
| `current == NULL` 且目标 `slug` 被占用（跳过预检，L410/L434） | 取决于 `repo_create` 是否失败 | 失败时 `FALSE` | `repo_create` 失败则回滚 | 由 `repo_create` 设置 |
| `[事务内]` `update`/`create` 或 `commit` 失败（L429-L442） | `FALSE` | `FALSE` | 写入失败会执行 `rollback`；主表无部分提交 | 由 repo / ORM 设置 |
| `[事务外]` `get_by_slug` 重载失败或返回 `reloaded == NULL`（L446-L448） | `FALSE` | `FALSE` | **邮集主表已提交改写/新建**；无 `"restore"` 修订记录 | 查询失败时设置；`reloaded == NULL` 时可能未设置 |
| `[事务外]` 打开 `record_orm` 或 `record_revision(..., "restore")` 失败（L449-L453） | `FALSE` | `FALSE` | **邮集主表已提交改写/新建**；无 `"restore"` 修订记录 | 由 ORM / repo 设置 |
| 全部步骤成功（L458-L459） | `TRUE` | `TRUE` | 邮集主表已改写/新建，且新增一条 `"restore"` 修订记录 | 不设置 |

---

### 三、公开页读取邮集：HTTP 200 与 404 判定机制

`philata_handler_collection_detail`（`handler_public.c` L116-L135）按以下路径决定响应状态码：

```text
request->path ──► 跳过前缀 "/collections/" 取 slug (L121)
  └── 判定：config != NULL
            && philata_collection_get_public_by_slug(config, slug, &collection, &error) == TRUE
                 ├── philata_input_normalize(slug, 128, &normalized_slug)          (collection.c L494)
                 ├── philata_orm_open(config)                                      (collection.c L495)
                 └── philata_collection_repo_get_by_slug(orm, normalized_slug, TRUE, &collection) (L497)
            && collection != NULL                                                  (L125)
        ├── 全部满足 ──► philata_stamp_list_for_collection(config, collection->id, &error) (L126)
        │                ├── stamps != NULL ──► HTTP 200，渲染邮集与邮票列表，释放 stamps
        │                └── stamps == NULL ──► 清除 error，仍返 HTTP 200（以 stamps=NULL 渲染）
        └── 任一不满足 ──► g_clear_error(&error) ──► HTTP 404（标题"未找到"，正文"页面不存在"）
```

| 场景与边界条件 | HTTP 状态码 | 响应内容与错误处理 |
|---|---|---|
| `config == NULL` | `404` | 错误页（`"未找到"` / `"页面不存在"`），清除 `error` |
| `slug` 规范化失败（空串、超 128 字节或非法字符等，`philata_input_normalize` 返回 `FALSE`） | `404` | 同上（不返回 400） |
| 数据库打开失败或查询邮集报错（`philata_orm_open` 或 `repo_get_by_slug` 失败） | `404` | 同上，错误被 `g_clear_error` 清除（不返回 500） |
| `slug` 不存在，或对应邮集存在但非公开（第 3 参传 `TRUE` 过滤后 `collection == NULL`） | `404` | 同上（对外不区分不存在与私有） |
| 命中公开邮集，且邮票列表查询成功 | `200` | `philata_render_collection_detail_with_stamps(collection, stamps)` |
| 命中公开邮集，但 `philata_stamp_list_for_collection` 失败返回 `NULL` | `200` | 清除 `error`，仍以 `stamps == NULL` 渲染详情页 |

---

### 四、阅读与验证边界

```text
验证方式
└── 仅静态阅读上述 2 个源文件，未编译构建，未运行单元测试或集成测试

未展开的上下游模块
├── HTTP 路由层：如何匹配 "/collections/" 前缀并分发至 philata_handler_collection_detail
├── collection_repo 实现：repo_get_by_slug 第 3 布尔参数的 SQL 过滤条件、repo_create 唯一约束及 ID 分配、record_revision 写入 SQL
├── 输入与 ORM 基础层：philata_input_normalize 具体校验规则、philata_orm_begin/commit/rollback 隔离级别与连接行为
└── 邮票与渲染层：philata_stamp_list_for_collection 是否过滤邮票可见性、philata_render_collection_detail_with_stamps 对 stamps == NULL 的处理
```

如需进一步核查，可展开阅读 `collection_repo` 实现（确认 `only_public` SQL 与 `slug` 唯一索引）及对应测试用例。
