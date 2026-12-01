## 1. 参与对象与调用方向

两条链路共享同一套 HTTP 服务层与数据库访问层，参与对象及单向调用方向如下：

- **客户端（管理员浏览器 / 公开访客浏览器） -> HTTP 服务与路由层（`src/server/http.c`、`src/server/routes.c`）**：客户端发送 HTTP 请求（`POST /admin/collection-revisions/<id>/restore` 或 `GET /collections/<slug>`），libmicrohttpd 回调 `handle_http_request`，路由层校验请求并回写 `PhilataHttpResponse` 给客户端。
- **HTTP 路由层 -> 公开页处理函数（`src/server/handler_public.c`）**：公开邮集详情由 `dispatch_request_inner` 分发到 `philata_handler_collection_detail`；恢复历史版本则直接在 `dispatch_request_inner` 中内联处理（注：`src/server/handler_admin.c` 中存在逻辑一致的 `philata_handler_admin_restore_post`，但当前 `http.c` 未调用它）。
- **HTTP 层 / 领域层 -> 输入校验模块（`src/core/input.c`）**：负责将路径中的 `<id>` 解析为无符号 64 位整数，以及对 `<slug>` 做 UTF-8 校验、去首尾空白、非空和长度上限检查。
- **HTTP 层 -> 领域层（`src/domain/collection.c`、`src/domain/stamp.c`）**：封装业务规则、事务边界、冲突检查与连接生命周期。
- **领域层 -> 仓储层（`src/repo/collection_repo.c`、`src/repo/stamp_repo.c`）**：构造带占位符的 SQL 语句并把 `GdaDataModel` 结果行映射为 `PhilataCollection`、`PhilataCollectionRevision`、`PhilataStamp` 结构体。
- **领域层 / 仓储层 -> ORM 与连接池层（`src/core/orm.c`、`src/core/orm_pool.c`） -> 数据库（SQLite 或 MySQL，表 `collections`、`collection_revisions`、`stamps`）**：统一打开/归还连接、开启/提交/回滚事务、执行 SQL。
- **HTTP 层 -> 模板渲染层（`src/server/render.c`）**：将查询结果或错误信息渲染为 HTML 字符串写入 `PhilataHttpResponse`。

---

## 2. 实际动作与代码依据

### 2.1 恢复收藏历史版本的逐步执行过程

1. **HTTP 接入、鉴权、CSRF 校验与 ID 解析（`src/server/http.c`）**
   - `handle_http_request` 接收 `POST /admin/collection-revisions/<id>/restore`。首次进入时若管理员 session cookie 无效且 `philata_route_requires_admin_session_for_post`（`src/server/routes.c`）返回 `TRUE`，会跳过 POST 表单解析。
   - 收到完整请求体后，进入 `philata_http_dispatch_request` -> `dispatch_request_inner`。在 `POST` 路由分支截取 `<id>` 字符串，依次执行：
     - `request_authenticated_admin`：校验 `philata_session` cookie；失败则写 `303` 重定向到 `/admin/login`。
     - `request_csrf_token_matches_session`：比对表单 `csrf_token` 与 session cookie 中的 CSRF 段；失败则写 `403` 错误页。
     - `philata_input_parse_uint64`（`src/core/input.c`）：要求 `<id>` 为合法 UTF-8、非空、长度不超过 32 且全部为 ASCII 数字，转为 `guint64`；失败则写 `400` 错误页。
     - 调用 `philata_collection_restore_revision(config, (gint64) revision_id, &restored, &error)`。返回 `FALSE` 时清空 `error` 并写 `400` 错误页；返回 `TRUE` 时写 `303` 重定向到 `/admin`（注意：此处未检查出参 `restored`）。

2. **打开连接并读取目标历史版本（`src/domain/collection.c:philata_collection_restore_revision`）**
   - 前置校验 `restored != NULL`，并将 `*restored` 初始化为 `FALSE`。
   - 调用 `philata_orm_open` 获取主连接 `orm`（连接池启用时走 `philata_orm_pool_acquire`，否则 `philata_orm_open_raw`）。打开失败直接返回 `FALSE`。
   - 调用 `philata_collection_repo_get_revision_by_id`（`src/repo/collection_repo.c`），执行：
     `SELECT id, collection_id, slug, title, description, is_public, revision_action, recorded_at FROM collection_revisions WHERE id = ##id::gint64 LIMIT 1`。
   - 若查询出错或 `revision == NULL`，关闭 `orm` 并返回 `error == NULL || *error == NULL`：
     - 数据库报错（`*error != NULL`）时返回 `FALSE`。
     - 仅查无此修订记录（`revision == NULL` 且 `*error == NULL`）时返回 `TRUE`，`*restored` 保持 `FALSE`，不修改任何表。

3. **查询当前邮集并检查 slug 冲突（`src/domain/collection.c`）**
   - 调用 `philata_collection_get_by_id(config, revision->collection_id, &current, error)`（内部重新打开并关闭一个临时 ORM 连接，通过 `philata_collection_repo_get_by_id` 按 `id` 查询 `collections` 表）。查询出错则释放资源并返回 `FALSE`；若记录已被删除则 `current == NULL` 并继续执行。
   - 仅当 `current != NULL` 且 `current->slug` 与 `revision->slug` 不同时，调用 `philata_collection_get_by_slug(config, revision->slug, &slug_conflict, error)`（`require_public = FALSE`，查全表）检查目标 slug 是否已被其他邮集占用。
     - 查询失败返回 `FALSE`。
     - 查到冲突（`slug_conflict != NULL`）时，设置错误码 `PHILATA_COLLECTION_ERROR_ALREADY_EXISTS`（`"collection slug already exists: %s"`）并返回 `FALSE`。
   - 若 `current == NULL`（原邮集已删除），此处跳过应用层冲突检查，交由后续事务中的 `INSERT` 触发数据库约束检测。

4. **在事务内覆盖更新或重建 `collections` 记录（`src/domain/collection.c`、`src/repo/collection_repo.c`）**
   - 在主连接 `orm` 上调用 `philata_orm_begin` 开启数据库事务。失败则释放资源并返回 `FALSE`。
   - 按 `current` 是否存在走两条写路径：
     - `current != NULL`：调用 `philata_collection_repo_update`，执行 `UPDATE collections SET slug = ..., title = ..., description = ..., is_public = ... WHERE id = ##id::gint64`，用 `philata_orm_non_select_succeeded`（返回值 `!= -1`）判断成功。
     - `current == NULL`：调用 `philata_collection_repo_create`，执行 `INSERT INTO collections(slug, title, description, is_public) VALUES (...)`（`collection_id` 传 `NULL`，由数据库分配新自增 `id`），判断受影响行数 `changed == 1`。
   - 写入成功则调用 `philata_orm_commit(orm, error)`；写入失败则调用 `philata_orm_rollback(orm)`。
   - 随后释放 `current` 并调用 `philata_orm_close(orm)` 关闭/归还主连接。若 `ok` 为 `FALSE`，释放 `revision` 并返回 `FALSE`。

5. **事务外重查邮集并追加 `"restore"` 修订记录（`src/domain/collection.c`、`src/repo/collection_repo.c`）**
   - 调用 `philata_collection_get_by_slug(config, revision->slug, &reloaded, error)` 重新查出刚写入后的完整邮集（尤其在重建分支中用来获取新的 `reloaded->id`）。若失败或 `reloaded == NULL`，释放资源并返回 `FALSE`。
   - 调用 `philata_orm_open` 打开新连接 `record_orm`，调用 `philata_collection_repo_record_revision(record_orm, reloaded, "restore", error)`，执行：
     `INSERT INTO collection_revisions(collection_id, slug, title, description, is_public, revision_action, recorded_at) VALUES (..., 'restore', CURRENT_TIMESTAMP)`。
   - 写入成功后关闭 `record_orm`，释放 `reloaded` 和 `revision`，设置 `*restored = TRUE`，返回 `TRUE`。

---

### 2.2 写修订历史这一步失败会发生什么

在 `src/domain/collection.c:philata_collection_restore_revision` 中，`collections` 表的更新或重建事务已经在第 438 行通过 `philata_orm_commit(orm, error)` 提交完成，主连接 `orm` 也已在第 441 行关闭。之后第 444-455 行才在事务外重新查询 `reloaded`、打开新连接 `record_orm` 并调用 `philata_collection_repo_record_revision`。

因此，如果这一阶段失败（包括 `philata_collection_get_by_slug` 失败或返回 `reloaded == NULL`、`philata_orm_open` 返回 `NULL`、或 `philata_collection_repo_record_revision` 返回 `FALSE`），会发生以下结果：

1. **数据库已提交的恢复结果不会回滚，形成状态不一致**：`collections` 表中的数据已经变更为历史版本内容（原邮集被更新，或已删除邮集被重新插入），但 `collection_revisions` 表中缺失对应的 `revision_action = "restore"` 审计记录。函数内没有任何补偿回滚逻辑。
2. **领域函数返回失败且 `*restored` 仍为 `FALSE`**：代码在关闭 `record_orm`、释放 `reloaded` 和 `revision` 后直接 `return FALSE`，不会执行第 458 行的 `*restored = TRUE`。若是数据库连接或 `INSERT` 报错，`*error` 被填充；若因并发导致 `get_by_slug` 正常执行但 `reloaded == NULL`，则会返回 `FALSE` 且 `*error` 为 `NULL`。
3. **HTTP 层吞掉错误细节并返回 400**：`src/server/http.c:dispatch_request_inner` 收到 `FALSE` 后调用 `g_clear_error(&error)`，向管理员返回 HTTP `400` 错误页（标题 `"请求无效"`，内容 `"请求参数无效"`），不重定向到 `/admin`。外部调用方看到的是操作失败，但数据库中的邮集实际上已经恢复完成。

---

### 2.3 公开页读取邮集时如何决定返回 200 还是 404

入口位于 `src/server/http.c:dispatch_request_inner`：当请求为 `GET` 且路径以 `"/collections/"` 开头时（精确路径 `"/collections"` 会先命中列表页），调用 `src/server/handler_public.c:philata_handler_collection_detail`。

函数先通过指针偏移取出 `slug = request->path + strlen("/collections/")`，然后由唯一一条判断决定走 `200` 还是 `404`：

```c
if (config && philata_collection_get_public_by_slug(config, slug, &collection, &error) && collection)
```

三个条件必须同时成立才返回 `200`，任意一个不成立都进入 `else` 分支返回 `404`：

1. **`config != NULL`**：服务配置对象非空。
2. **`philata_collection_get_public_by_slug(config, slug, &collection, &error)` 返回 `TRUE`**（`src/domain/collection.c`）：
   - 先执行 `philata_input_normalize(slug, 128, &normalized_slug, error)`（`src/core/input.c`）：校验 `slug` 非空、有效 UTF-8、去除首尾空白后非空且长度不超过 128 字节。例如请求 `/collections/`（空后缀）或超长/非法 UTF-8 路径，这里直接返回 `FALSE`。
   - 再执行 `philata_orm_open` 打开数据库连接；连接失败或连接池耗尽返回 `FALSE`。
   - 再调用 `philata_collection_repo_get_by_slug(orm, normalized_slug, TRUE, collection, error)`（`src/repo/collection_repo.c`）。因为 `require_public` 为 `TRUE`，执行的 SQL 带公开过滤条件：
     `SELECT id, slug, title, description, is_public FROM collections WHERE slug = ##slug::gchararray AND is_public = 1 LIMIT 1`。
     SQL 解析、绑定、执行或列读取出错时返回 `FALSE`；执行成功且命中记录时填充 `*collection` 并返回 `TRUE`；执行成功但无命中时 `*collection` 保持 `NULL` 并返回 `TRUE`。
3. **`collection != NULL`**：必须确实查到一条 `is_public = 1` 的邮集记录。

据此，两种状态码的精确边界如下：

- **返回 404 的全部情况**：`config == NULL`；`slug` 为空、纯空白、非法 UTF-8 或超过 128 字节；数据库打开或查询出错（错误会被 `g_clear_error(&error)` 清除，不会返回 500）；该 `slug` 不存在；该 `slug` 存在但 `is_public = 0`（私有邮集，与不存在对外表现完全一致）。响应为 `404` HTML 错误页（`"未找到"` / `"页面不存在"`）。
- **返回 200 的情况及后续降级行为**：上述三个条件全部成立后，调用 `philata_stamp_list_for_collection(config, collection->id, &error)`（`src/domain/stamp.c` -> `src/repo/stamp_repo.c` 按 `collection_id` 查 `stamps` 表），再调用 `philata_render_collection_detail_with_stamps(collection, stamps)`（`src/server/render.c`）渲染 `public/collection.html.tpl` 并返回 `200`。即使查询邮票列表失败（`stamps == NULL`），处理函数也不会改为 404 或 500，而是按空列表（`stamp_count = 0`）渲染页面返回 `200`，并在事后调用 `g_clear_error(&error)` 清除该错误。另外，路由层在进入处理函数前对 `request_session_username` 的调用仅用于设置导航栏登录状态，不参与公开邮集的可见性放行判断。

---

## 3. 完整时序调用树

```text
[0] libmicrohttpd -> src/server/http.c:handle_http_request
    执行方: HTTP 服务线程 | 对象: MHD_Connection / HttpConnectionState / PhilataHttpRequest / PhilataHttpResponse
    动作: 接收客户端 HTTP 请求，初始化连接状态，按需解析查询参数与 POST 表单（校验大小限制），组装 PhilataHttpRequest 后调用分发器，最终写入响应头与响应体。
    成功看见: 拿到完整 PhilataHttpResponse，经 MHD_queue_response 发送给客户端并返回 MHD_YES。
    失败看见: 请求体/上传超限时直接返回 413 HTML 错误页；分发返回 FALSE 或创建 MHD_Response 失败时返回 MHD_NO 终止连接。
├── [1] src/server/http.c:philata_http_dispatch_request -> dispatch_request_inner
│   执行方: HTTP 路由分发器 | 对象: PhilataHttpRequest / PhilataHttpResponse
│   动作: 设置线程请求 locale 与导航栏登录态，按 method 和 path 分发到对应路由；返回 TRUE 后由 apply_security_headers 注入 CSP/X-Frame-Options 等安全头。
│   成功看见: 命中目标路由并填充 response 后附带安全响应头返回 TRUE。
│   失败看见: 未匹配任何路由时写入 404 HTML 错误页并返回 TRUE；前置参数为空时断言返回 FALSE。
│   ├── [2] 分支 A（恢复收藏历史版本）: POST /admin/collection-revisions/<id>/restore（src/server/http.c:dispatch_request_inner 内联分支）
│   │   执行方: HTTP 路由分发器 | 对象: path 中的 <id> / cookies / form_fields
│   │   动作: 从路径截取 id_text，依次执行鉴权、CSRF 校验、ID 解析与领域恢复调用。
│   │   成功看见: 恢复返回 TRUE 后写入 303 Location: /admin。
│   │   失败看见: 按拦截阶段分别写入 303 /admin/login、403 或 400 错误页。
│   │   ├── [2.1] src/server/http.c:request_authenticated_admin
│   │   │   执行方: HTTP 路由层 | 对象: philata_session cookie / session 表
│   │   │   动作: 拆分 cookie 并校验管理员会话有效性。
│   │   │   成功看见: 返回 TRUE，输出 session_username 与原始 cookie 字符串 csrf_token。
│   │   │   失败看见: 返回 FALSE；路由层直接写入 303 重定向 /admin/login 并结束。
│   │   ├── [2.2] src/server/http.c:request_csrf_token_matches_session
│   │   │   执行方: HTTP 路由层 | 对象: 表单 csrf_token / cookie CSRF 段
│   │   │   动作: 比对表单提交的 csrf_token 与 cookie 中点号后的 CSRF 值是否一致。
│   │   │   成功看见: 返回 TRUE，继续解析路径 ID。
│   │   │   失败看见: 返回 FALSE；路由层写入 403 HTML 错误页（"禁止访问" / "CSRF 验证失败"）并结束。
│   │   ├── [2.3] src/core/input.c:philata_input_parse_uint64
│   │   │   执行方: 输入校验模块 | 对象: id_text
│   │   │   动作: 经 philata_input_normalize 校验 UTF-8/非空/长度<=32，再校验纯 ASCII 数字并解析为 guint64。
│   │   │   成功看见: 返回 TRUE，输出 revision_id。
│   │   │   失败看见: 返回 FALSE 并设置 PHILATA_INPUT_ERROR；路由层清除 error，写入 400 HTML 错误页（"请求无效" / "请求参数无效"）。
│   │   └── [2.4] src/domain/collection.c:philata_collection_restore_revision
│   │       执行方: Collection 领域层 | 对象: revision_id / collections 表 / collection_revisions 表
│   │       动作: 读取历史版本、检查冲突、事务内写回 collections 表、事务外补写 "restore" 修订记录。
│   │       成功看见: 返回 TRUE（正常恢复时 *restored=TRUE；修订记录不存在且无 DB 错时 *restored=FALSE），路由层均写入 303 Location: /admin。
│   │       失败看见: 返回 FALSE（*restored=FALSE）；路由层清除 error，写入 400 HTML 错误页（"请求无效" / "请求参数无效"）。
│   │       ├── [2.4.1] src/core/orm.c:philata_orm_open
│   │       │   执行方: ORM 层 | 对象: 主数据库连接 orm
│   │       │   动作: 从连接池获取空闲连接或直接打开 SQLite/MySQL 连接。
│   │       │   成功看见: 返回非空 PhilataOrm*。
│   │       │   失败看见: 返回 NULL 并设置 PHILATA_ORM_ERROR；外层直接返回 FALSE。
│   │       ├── [2.4.2] src/repo/collection_repo.c:philata_collection_repo_get_revision_by_id
│   │       │   执行方: Collection 仓储层 | 对象: collection_revisions 表
│   │       │   动作: 执行 SELECT ... FROM collection_revisions WHERE id = ##id LIMIT 1。
│   │       │   成功看见: 查到记录时填充 revision 并返回 TRUE，继续下一步；未查到时 revision=NULL 且 *error=NULL，外层关闭 orm 并返回 TRUE（*restored=FALSE，不改库）。
│   │       │   失败看见: SQL 或读取行出错时设置 *error 并返回 FALSE；外层关闭 orm 并返回 FALSE。
│   │       ├── [2.4.3] src/domain/collection.c:philata_collection_get_by_id -> philata_collection_repo_get_by_id
│   │       │   执行方: Collection 领域层与仓储层 | 对象: 临时连接 / collections 表
│   │       │   动作: 打开临时 ORM 连接，执行 SELECT ... FROM collections WHERE id = ##id LIMIT 1，然后关闭连接。
│   │       │   成功看见: 返回 TRUE；邮集存在时 current 非空，已删除时 current=NULL。
│   │       │   失败看见: 返回 FALSE 并设置 *error；外层释放 revision、关闭 orm 并返回 FALSE。
│   │       ├── [2.4.4] src/domain/collection.c:philata_collection_get_by_slug -> philata_collection_repo_get_by_slug（仅当 current != NULL 且 current->slug != revision->slug）
│   │       │   执行方: Collection 领域层与仓储层 | 对象: 临时连接 / collections 表（require_public=FALSE）
│   │       │   动作: 标准化 revision->slug 后按 slug 查全表，检查目标 slug 是否已被占用。
│   │       │   成功看见: 返回 TRUE 且 slug_conflict=NULL，无冲突继续执行。
│   │       │   失败看见: 查询报错返回 FALSE；或查到 slug_conflict != NULL，外层设置 PHILATA_COLLECTION_ERROR_ALREADY_EXISTS 并返回 FALSE。
│   │       ├── [2.4.5] src/core/orm.c:philata_orm_begin
│   │       │   执行方: ORM 层 | 对象: 主连接 orm
│   │       │   动作: 开启数据库事务。
│   │       │   成功看见: 返回 TRUE，进入事务内写操作。
│   │       │   失败看见: 返回 FALSE 并设置 *error；外层释放资源、关闭 orm 并返回 FALSE。
│   │       ├── [2.4.6] 事务内写入 collections 表（二选一）
│   │       │   执行方: Collection 仓储层 | 对象: 主连接 orm / collections 表
│   │       │   动作: current != NULL 时调用 philata_collection_repo_update 执行 UPDATE collections ... WHERE id=current->id（以 philata_orm_non_select_succeeded 判成功）；current == NULL 时调用 philata_collection_repo_create 执行 INSERT INTO collections ...（以 changed == 1 判成功）。
│   │       │   成功看见: ok=TRUE，准备提交事务。
│   │       │   失败看见: ok=FALSE 并设置 *error（如唯一约束冲突或写库失败），转入回滚分支。
│   │       ├── [2.4.7] src/core/orm.c:philata_orm_commit 或 philata_orm_rollback + philata_orm_close
│   │       │   执行方: ORM 层 | 对象: 主连接 orm
│   │       │   动作: ok=TRUE 时提交事务；ok=FALSE 时回滚事务；随后释放 current 并关闭/归还 orm。
│   │       │   成功看见: 事务提交生效，collections 表已持久化为历史版本，继续执行修订记录补写。
│   │       │   失败看见: 写入失败已回滚，或 commit 本身失败导致 ok=FALSE；释放 revision 并返回 FALSE。
│   │       ├── [2.4.8] src/domain/collection.c:philata_collection_get_by_slug（事务外）
│   │       │   执行方: Collection 领域层与仓储层 | 对象: 新临时连接 / collections 表
│   │       │   动作: 按 revision->slug 重新查出最新邮集记录 reloaded（用于获取当前/新建后的 id 与字段）。
│   │       │   成功看见: 返回 TRUE 且 reloaded != NULL，继续写修订历史。
│   │       │   失败看见: 返回 FALSE 或 reloaded=NULL；外层释放资源并返回 FALSE（*restored=FALSE），但步骤 [2.4.7] 已提交的 collections 表变更不回滚，HTTP 层回 400。
│   │       └── [2.4.9] src/core/orm.c:philata_orm_open + src/repo/collection_repo.c:philata_collection_repo_record_revision（事务外）
│   │           执行方: ORM 层与 Collection 仓储层 | 对象: 新连接 record_orm / collection_revisions 表
│   │           动作: 打开 record_orm，执行 INSERT INTO collection_revisions(..., revision_action='restore', recorded_at=CURRENT_TIMESTAMP)，之后关闭 record_orm。
│   │           成功看见: 返回 TRUE；外层释放资源、置 *restored=TRUE 并返回 TRUE，HTTP 层回 303 /admin。
│   │           失败看见: record_orm 打开失败或 INSERT 返回 FALSE；外层关闭连接并直接返回 FALSE（*restored=FALSE），collections 表已提交的恢复结果保留但缺少 restore 历史记录，HTTP 层回 400。
│   └── [3] 分支 B（公开页读取邮集）: GET /collections/<slug> -> src/server/handler_public.c:philata_handler_collection_detail
│       执行方: 公开页处理器 | 对象: PhilataConfig / PhilataHttpRequest / PhilataHttpResponse
│       动作: 从 request->path 偏移截取 slug，校验 config 非空并查询公开邮集；查到后查询其下属邮票并渲染详情页。
│       成功看见: 写入 HTTP 200 HTML 详情页（text/html; charset=utf-8）。
│       失败看见: 清除 error，写入 HTTP 404 HTML 错误页（"未找到" / "页面不存在"）。
│       ├── [3.1] src/domain/collection.c:philata_collection_get_public_by_slug（前置要求 config != NULL）
│       │   执行方: Collection 领域层 | 对象: slug / collections 表
│       │   动作: 校验并标准化 slug，打开 ORM 连接，按公开条件查询单条邮集，关闭连接。
│       │   成功看见: 返回 TRUE 且 *collection != NULL，满足 200 准入条件，进入邮票查询与渲染。
│       │   失败看见: config == NULL、本函数返回 FALSE 或返回 TRUE 但 *collection == NULL，均直接走 else 分支返回 404。
│       │   ├── [3.1.1] src/core/input.c:philata_input_normalize
│       │   │   执行方: 输入校验模块 | 对象: slug（上限 128 字节）
│       │   │   动作: 校验非 NULL、有效 UTF-8、去首尾空白后非空且长度 <= 128。
│       │   │   成功看见: 输出 normalized_slug 并返回 TRUE。
│       │   │   失败看见: 设置 PHILATA_INPUT_ERROR 并返回 FALSE；处理器走 404。
│       │   ├── [3.1.2] src/core/orm.c:philata_orm_open
│       │   │   执行方: ORM 层 | 对象: 数据库连接 orm
│       │   │   动作: 获取或打开数据库连接。
│       │   │   成功看见: 返回非空 orm。
│       │   │   失败看见: 返回 NULL 并设置 PHILATA_ORM_ERROR；处理器吞错并走 404。
│       │   └── [3.1.3] src/repo/collection_repo.c:philata_collection_repo_get_by_slug（require_public = TRUE）
│       │       执行方: Collection 仓储层 | 对象: collections 表
│       │       动作: 执行 SELECT id, slug, title, description, is_public FROM collections WHERE slug = ##slug AND is_public = 1 LIMIT 1，结束后领域层关闭 orm。
│       │       成功看见: 命中公开邮集时输出 *collection != NULL 并返回 TRUE；slug 不存在或 is_public = 0 时 *collection = NULL 且返回 TRUE（处理器因 collection 为空走 404）。
│       │       失败看见: SQL 解析/绑定/执行/读列报错时设置 *error 并返回 FALSE；处理器吞错并走 404。
│       ├── [3.2] src/domain/stamp.c:philata_stamp_list_for_collection -> src/repo/stamp_repo.c:philata_stamp_repo_list_for_collection（仅在 [3.1] 成功命中公开邮集后执行）
│       │   执行方: Stamp 领域层与仓储层 | 对象: 新连接 / stamps 表
│       │   动作: 打开连接，执行 SELECT ... FROM stamps WHERE collection_id = ##collection_id ORDER BY id ASC，关闭连接。
│       │   成功看见: 返回 GPtrArray* stamps（可为空数组），传入渲染函数。
│       │   失败看见: 返回 NULL 并设置 *error；处理器不改变状态码，仍按空邮票列表继续走 200 渲染，事后 g_clear_error(&error)。
│       └── [3.3] src/server/render.c:philata_render_collection_detail_with_stamps + src/server/http.c:set_html_response
│           执行方: 模板渲染层与 HTTP 响应构建器 | 对象: collection / stamps / public/collection.html.tpl / PhilataHttpResponse
│           动作: 构建模板上下文（stamps 为 NULL 时 stamp_count=0 且列表为空），渲染 HTML 并写入 status_code=200、content_type="text/html; charset=utf-8"。
│           成功看见: 生成完整详情页 HTML 写入 response，释放 stamps 与 collection 后交回 handle_http_request 发送 200 响应。
│           失败看见: 模板渲染失败时由 render_template_with_fallback 降级返回内置兜底 HTML 字符串，仍发送 200 响应。
└── [4] src/server/http.c:handle_http_request 收尾出口
    执行方: HTTP 服务线程 | 对象: PhilataHttpResponse / MHD_Response / MHD_Connection
    动作: 复制 response.body 创建 MHD_Response，写入 Content-Type 与安全头/Location 等自定义头，调用 MHD_queue_response 发送并释放本次请求与连接状态内存。
    成功看见: 客户端收到最终 HTTP 200、303、400、403 或 404 响应。
    失败看见: MHD_create_response_from_buffer 或 MHD_queue_response 失败时清理内存并返回 MHD_NO。
```
