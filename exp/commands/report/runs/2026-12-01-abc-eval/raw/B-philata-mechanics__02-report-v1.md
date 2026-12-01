恢复邮集历史版本分两段写库：先在事务里把邮集改回旧内容并提交，再另开连接补写修订记录；公开页读邮集则只认“能查到的公开邮集”，查不到或查询出错都统一回 404。

**参与方与入口**
- 恢复历史：`philata_collection_restore_revision`（`src/domain/collection.c`）接收 `revision_id`，通过数据库封装 `PhilataOrm` 与仓储层 `collection_repo` 读写邮集和修订历史。
- 公开详情：`philata_handler_collection_detail`（`src/server/handler_public.c`）截取 `/collections/` 后的 `slug`（邮集 URL 标识），经 `philata_collection_get_public_by_slug` 查库后渲染 HTML。

**调用流向**
```text
调用方 -> restore_revision(revision_id) -> 查修订(无记录: 返回TRUE,*restored=FALSE) -> 查现存邮集(在且改slug: 查重)
  ├── 事务内 -> collection_repo update(现存)/create(已删) -> commit(失败rollback返回FALSE)
  └── 事务外 -> 按slug重读 -> 新开连接写"restore"修订 -> 成功*restored=TRUE(失败返回FALSE且不回滚)
请求(/collections/<slug>) -> handler_collection_detail -> get_public_by_slug(规范化, 公开=TRUE)
  ├── config非空 && 查询TRUE && 邮集非空 -> 查邮票(失败也继续) -> 200 详情页
  └── 其余任一失败(无config / slug非法 / 不存在或未公开 / 数据库出错) -> 清除错误 -> 404
```

**核心细节与失败后果**
- **写修订历史失败**：邮集的 `update/create` 事务已提交并关闭，后续重读邮集、新开连接或写 `"restore"` 历史任一步失败都不会回滚，函数返回 `FALSE` 且 `*restored` 保持 `FALSE`——结果是邮集已恢复、缺这条恢复历史、调用方却收到失败。
- **恢复已删邮集与查重**：现存邮集 `current == NULL` 时跳过 `slug` 查重直接 `create`；若现存且目标 `slug` 已被占用，报 `PHILATA_COLLECTION_ERROR_ALREADY_EXISTS` 返回 `FALSE`。
- **200 与 404 规则**：`get_public_by_slug` 先做 `slug` 规范化（上限 128）再传公开标记 `TRUE` 查库；拿到公开邮集就回 200（后续 `philata_stamp_list_for_collection` 失败也清除错误并传空列表回 200），数据库出错则与不存在或未公开一样清除错误回 404（不回 500）。

**边界说明**：仅静态读取 `collection.c` 与 `handler_public.c`，未运行测试；未读 `collection_repo` 具体 SQL、`philata_stamp_list_for_collection` 实现及上层管理端对恢复失败的处理。

需要时可展开：恢复函数逐行错误分支 / `collection_repo` SQL 实现 / 管理端调用入口。
