下面结合 `src/domain/collection.c`、`src/repo/collection_repo.c` 和 `src/server/handler_public.c` 的实际实现，把这三个问题讲清楚。

先补一点背景：Philata 是一个 C 语言 Web 服务，使用 GLib（`GError` 传错）和 libgda（封装为 `PhilataOrm`）访问 SQLite/MySQL；代码分层大致是 **HTTP Handler → Domain（业务层）→ Repo（SQL 持久层）**。每个邮集（`collections` 表）通过 `slug` 标识，用 `is_public` 控制是否公开，每次变更会在 `collection_revisions` 表里记一条历史快照。

---

### 一、调用恢复收藏历史版本时，代码怎么一步步执行？

入口函数是 `src/domain/collection.c` 中的 `philata_collection_restore_revision(config, revision_id, &restored, &error)`（后台路由 `POST /admin/collection-revisions/<id>/restore` 在通过管理员登录与 CSRF 校验后调用它）。

执行步骤如下：

1. **参数检查与初始化**
   - 断言出参 `restored != NULL`，先将 `*restored` 置为 `FALSE`。
   - 调用 `philata_orm_open(config, error)` 获取主数据库连接 `orm`；失败则直接返回 `FALSE`。

2. **按 `revision_id` 查出目标历史快照**
   - 调用 `philata_collection_repo_get_revision_by_id(orm, revision_id, &revision, error)`，执行 `SELECT ... FROM collection_revisions WHERE id = :id LIMIT 1`。
   - 如果查询出错，返回 `FALSE`；如果**只是查无此记录**（`revision == NULL` 且无 `GError`），关闭 `orm` 后会返回 `TRUE`（但 `*restored` 保持为 `FALSE`，表示“执行无错误，但没有可恢复的记录”）。

3. **按历史快照中的 `collection_id` 查当前邮集**
   - 调用 `philata_collection_get_by_id(config, revision->collection_id, &current, error)`（注意：这会独立开/关一次数据库连接），判断原来的邮集目前是否还存在。
   - 查询出错则返回 `FALSE`；若原邮集曾被删除，则 `current == NULL`。

4. **检查 `slug` 唯一性冲突（仅在原邮集仍存在且改回不同 `slug` 时）**
   - 如果 `current != NULL` 且 `current->slug != revision->slug`：
     - 调用 `philata_collection_get_by_slug(config, revision->slug, &slug_conflict, error)`（不限公开/私有）检查目标 `slug` 是否已被别的邮集占用。
     - 若已被占用，设置 `PHILATA_COLLECTION_ERROR_ALREADY_EXISTS` 错误并返回 `FALSE`。
   - *注*：如果 `current == NULL`（原邮集已被删，后面走新建分支），应用层没有做这一步预检，而是直接交给后续 `INSERT`（靠数据库唯一约束兜底）。

5. **开启事务，将 `collections` 表恢复为历史快照并立即提交**
   - 调用 `philata_orm_begin(orm, error)` 开启数据库事务。
   - 根据 `current` 是否存在分两条路写入 `collections` 表：
     - **原邮集仍在（`current != NULL`）**：执行 `UPDATE collections SET slug=..., title=..., description=..., is_public=... WHERE id = current->id`。
     - **原邮集已不存在（`current == NULL`）**：执行 `INSERT INTO collections(slug, title, description, is_public) VALUES (...)` 重新建一条记录（会生成新的自增 `id`，且不会恢复之前级联删除的邮票和标签）。
   - 如果写成功，调用 `philata_orm_commit(orm, error)` **立即提交事务**；如果写失败，调用 `philata_orm_rollback(orm)` 回滚。
   - 随后释放 `current` 并**关闭主连接 `orm`**。如果提交/写入失败，释放 `revision` 并返回 `FALSE`。

6. **在事务外重新读取邮集，并补写一条 `"restore"` 修订历史**
   - 开启一个独立的后续块（此时主事务已经提交、主连接已经关闭）：
     1. 调用 `philata_collection_get_by_slug(config, revision->slug, &reloaded, error)` 重新查出刚恢复好的邮集对象 `reloaded`（如果是 `INSERT` 重建的，这一步顺便拿到了新生成的 `id`）。查失败或为空则直接返回 `FALSE`。
     2. 再调用 `philata_orm_open(config, error)` 打开一个**新的连接** `record_orm`。
     3. 调用 `philata_collection_repo_record_revision(record_orm, reloaded, "restore", error)`，向 `collection_revisions` 表插入一条 `revision_action = 'restore'` 的新历史记录。
     4. 关闭 `record_orm`，释放 `reloaded`。

7. **标记成功并返回**
   - 释放 `revision`，把 `*restored = TRUE`，返回 `TRUE`。

---

### 二、如果“写修订历史”那一步失败，会发生什么？

关键在于：**写入 `collections` 表的事务在写修订历史之前就已经 `COMMIT` 并关闭连接了**（写修订历史是用新连接 `record_orm` 在事务外单独执行的，和同一文件里把写历史放进事务的 `philata_collection_delete` 不同）。

因此，如果第 6 步（重新加载 `reloaded`、打开 `record_orm`，或执行 `philata_collection_repo_record_revision`）失败，会发生以下后果：

1. **邮集本体已经永久恢复，不会回滚**
   - `collections` 表里的标题、描述、`slug`、公开状态已经变成了目标历史版本（或已经 `INSERT` 了一条新记录），并且对外立即可见。

2. **函数却向调用方返回失败**
   - 代码在清理内存并关闭 `record_orm` 后直接 `return FALSE`，且 `*restored` 仍停留在初始值 `FALSE`，同时把底层的 `GError` 传给调用方。

3. **产生数据状态与审计日志、上层反馈的三重不一致**
   - **审计历史缺失**：邮集内容确实变回旧版了，但 `collection_revisions` 表里没有对应的 `"restore"` 记录，历史时间线断了一环。
   - **上层误报失败**：HTTP 层（`src/server/http.c`）看到 `philata_collection_restore_revision` 返回 `FALSE`，会直接清掉具体错误并给管理员返回 **HTTP 400（“请求参数无效”）**。管理员会以为恢复没生效，而实际上数据已经被改了。
   - **重试可能踩坑**：如果管理员看到 400 后再次点击恢复，在原邮集原本是“已删除、走 `INSERT` 重建”的场景下，由于历史快照里的 `collection_id` 仍指向旧 ID，第二次查 `current` 依然为 `NULL`，会再次尝试 `INSERT` 同一个 `slug` 并撞上唯一约束报错。

---

### 三、公开页读取邮集时，怎么决定返回 200 还是 404？

入口是 `src/server/handler_public.c` 中的 `philata_handler_collection_detail`，所有 `GET /collections/<...>` 请求都会路由到这里。

它的判定逻辑非常直接——核心就是一条 `if` 判断：

```c
const gchar *slug = request->path + strlen("/collections/");
if (config &&
    philata_collection_get_public_by_slug(config, slug, &collection, &error) &&
    collection) {
  stamps = philata_stamp_list_for_collection(config, collection->id, &error);
  set_html_response(response, 200,
    philata_render_collection_detail_with_stamps(collection, stamps));
  ...
} else {
  g_clear_error(&error);
  set_html_response(response, 404,
    philata_render_error_page(404, "未找到", "页面不存在"));
}
```

具体拆分一下 **200** 与 **404** 的边界条件：

#### 什么时候返回 `200`？
必须**同时满足**三个条件：
1. `config != NULL`；
2. `philata_collection_get_public_by_slug` 返回 `TRUE`，其内部依次执行：
   - **输入规范化（`philata_input_normalize(slug, 128, ...)`）**：要求 `/collections/` 后面的子串是合法 UTF-8、去掉首尾空白后**非空**、长度不超过 **128 字节**；
   - **打开数据库连接并查询**：调用 `philata_collection_repo_get_by_slug(..., require_public = TRUE, ...)`，执行：
     ```sql
     SELECT id, slug, title, description, is_public
     FROM collections
     WHERE slug = :slug AND is_public = 1
     LIMIT 1
     ```
   - 整个查询过程未产生 `GError`；
3. **查到了记录（`collection != NULL`）**，即该 `slug` 对应的邮集**存在且 `is_public = 1`**。

**两个值得注意的细节**：
- **不看登录态**：即使访问者已登录后台管理员，公开页依然只查 `is_public = 1`，私有邮集不会在公开页放行。
- **邮票列表查询失败也不影响 200**：一旦公开邮集本身查到了，接下来会调用 `philata_stamp_list_for_collection` 查它包含的邮票；就算这一步出错返回 `stamps == NULL`，代码只是 `g_clear_error(&error)`，仍然照常渲染页面并返回 **200**（不会变成 404 或 500）。

#### 什么时候返回 `404`？
只要上述任一条件不满足，代码都会统一清掉 `error` 并返回 **404（“未找到 / 页面不存在”）**，对外不做区分：
- **邮集不存在**（包括路径写成 `/collections/foo/bar`，因为 handler 直接把 `/collections/` 后面整段当作 `slug` 去查）；
- **邮集存在，但是私有的（`is_public = 0`）**——故意和“不存在”一样返回 404，避免暴露私有邮集的 `slug` 是否存在；
- **`slug` 非法**：例如 `/collections/`（为空）、只含空白、非法 UTF-8 或超过 128 字节；
- **内部错误 / 配置缺失**：`config == NULL`，或者打开数据库/执行 SQL 报错——这些异常也被归进同一个 `else` 分支直接吞掉并返回 **404**，而不是 500。
