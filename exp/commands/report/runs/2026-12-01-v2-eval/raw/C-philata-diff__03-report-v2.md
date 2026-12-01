提交区间 `2262e57..e3a3b6f` 包含 4 个提交（`ac55632`、`55050ad`、`c085fcd`、`e3a3b6f`），共涉及 26 个文件：4 个公开头文件、1 个构建清单、3 个领域层源码、6 个仓储层文件、3 个服务端文件、6 个内置模板与样式（含 2 个新增）、3 个单元测试。

### 变更面

```text
include/philata/
├── render.h
│   ├── philata_render_admin_collection_edit_form    签名 + const GPtrArray *stamps
│   ├── philata_render_admin_share_list              新增
│   └── philata_render_admin_stamp_edit_form         新增
├── share.h
│   ├── PhilataShareLink                             新增结构体（share_token / expires_at / has_password）
│   ├── philata_share_link_free                      新增
│   ├── philata_share_list_for_collection            新增
│   └── philata_share_revoke                         新增
├── stamp.h
│   ├── philata_stamp_update                         新增
│   └── philata_stamp_delete                         新增
└── tag.h
    └── philata_tag_detach_from_stamp                新增

src/
├── Makefile.am
│   └── BUILTIN_TEMPLATE_FILES                       新增 admin/share_list.html.tpl、admin/stamp_edit.html.tpl
├── domain/
│   ├── share.c
│   │   ├── philata_share_link_free                  新增
│   │   ├── philata_share_list_for_collection        新增（打开 ORM 查集合分享列表）
│   │   └── philata_share_revoke                     新增（validate_token_format 校验后删除）
│   ├── stamp.c
│   │   ├── philata_stamp_update                     新增（标题必填 <=255，描述可选 <=4096；仅改标题/描述）
│   │   └── philata_stamp_delete                     新增（查图路径 -> 事务删关联与记录 -> 提交后尽力删文件）
│   └── tag.c
│       └── philata_tag_detach_from_stamp            新增（归一化输入；标签不存在时幂等返回 TRUE）
├── repo/
│   ├── share_repo.h / share_repo.c
│   │   ├── dup_string_or_null                       新增（SQL NULL 转 C NULL）
│   │   ├── share_link_from_model_row                新增（password_hash IS NOT NULL 映射 has_password）
│   │   ├── philata_share_repo_list_for_collection   新增（按 created_at ASC, id ASC 查询）
│   │   └── philata_share_repo_revoke                新增（按 share_token 删除）
│   ├── stamp_repo.h / stamp_repo.c
│   │   ├── philata_stamp_repo_update                新增（UPDATE stamps SET title, description）
│   │   └── philata_stamp_repo_delete                新增（先删 stamp_tags 再删 stamps）
│   └── tag_repo.h / tag_repo.c
│       └── philata_tag_repo_detach_from_stamp       新增（DELETE FROM stamp_tags WHERE stamp_id AND tag_id）
└── server/
    ├── handler_admin.c
    │   ├── philata_handler_admin_collection_edit    改为先查邮票列表传入编辑页渲染
    │   ├── philata_handler_admin_update_post        失败重绘适配新签名（stamps 传 NULL）
    │   ├── philata_handler_admin_stamp_edit_get     新增（200 渲染邮票编辑页 / 404）
    │   ├── philata_handler_admin_stamp_update_post  新增（303 回编辑页 / 400 "标题不能为空"）
    │   ├── philata_handler_admin_stamp_delete_post  新增（删除后 303 回所属收藏编辑页或 /admin）
    │   ├── philata_handler_admin_stamp_exif_get     新增（200 渲染 EXIF 编辑页 / 404）
    │   ├── philata_handler_admin_tag_remove_post    新增（解除标签后 303 回邮票编辑页）
    │   ├── philata_handler_admin_share_list_get     新增（200 渲染分享列表 / 404）
    │   └── philata_handler_admin_share_revoke_post  新增（撤销后 303 回分享列表）
    ├── http.c (dispatch_request_inner)
    │   ├── GET  /admin/collections/<slug>/shares                  新增（会话鉴权）
    │   ├── GET  /admin/stamps/<id>/edit                           新增（会话鉴权 + uint64 解析）
    │   ├── GET  /admin/stamps/<id>/exif                           新增（会话鉴权 + uint64 解析）
    │   ├── POST /admin/collections/<slug>/shares/<token>/revoke   新增（鉴权 + CSRF；缺 /shares/ 返回 404）
    │   ├── POST /admin/collections/<slug>/shares                  旧: expires_at 固定 NULL，默认失败提示英文
    │   │                                                          新: 解析 valid_days(UTC+N天)，失败提示改为中文
    │   ├── POST /admin/stamps/<id>/update                         新增（鉴权 + CSRF + uint64 解析）
    │   ├── POST /admin/stamps/<id>/delete                         新增（鉴权 + CSRF + uint64 解析）
    │   ├── POST /admin/stamps/<id>/tags/remove                    新增（鉴权 + CSRF + uint64 解析）
    │   └── 收藏更新失败重绘调用                                    适配新签名（stamps 传 NULL）
    └── render.c
        ├── philata_render_admin_collection_edit_form 签名 + stamps；上下文新增 page.slug、page.is_edit、stamps
        ├── philata_render_admin_share_list          新增（输出 page.slug/csrf_token、links[].share_token/expires_at）
        └── philata_render_admin_stamp_edit_form     新增（输出 page.csrf_token、stamp、tags[].category/value）

templates/builtin/
├── admin/
│   ├── collection_form.html.tpl                     编辑模式新增操作栏、邮票网格列表、删除收藏表单
│   ├── dashboard.html.tpl                           操作栏新增「评论审核」(/admin/comments)
│   ├── share_form.html.tpl                          密码标签改为「分享密码（必填）」，input 增加 required
│   ├── share_list.html.tpl                          新增（创建入口、令牌与过期时间列表、行内撤销表单）
│   └── stamp_edit.html.tpl                          新增（图片预览、标题/描述表单、标签移除、加标签/EXIF/删除入口）
└── partials/
    └── theme.css.tpl                                新增 .inline-form{display:inline}

tests/
├── test_share.c                                     新增 /share/list-and-revoke-collection-link
├── test_stamp.c                                     新增 /stamp/update-changes-title-and-description、
│                                                    /stamp/delete-removes-record-and-tag-links
└── test_tag.c                                       新增 /tag/detach-from-stamp
```

### 不改的边界

```text
不改
├── 数据库 Schema 与迁移文件（migrations/ 无改动，表结构、外键与索引均不变）
├── stamps 表的 image_path 与 EXIF 列（stamp_update 仅写 title 与 description）
├── tags 表本体记录（tag_detach_from_stamp 仅删 stamp_tags 关联，保留 tags 行供其他邮票引用）
├── 前台公开展示路由、公开模板及分享访问/鉴权函数（create / authenticate / lookup 未改）
├── 管理端会话鉴权与 CSRF 校验机制（新路由直接复用既有校验函数）
├── 评论审核、站点设置、备份、收藏修订历史、EXIF POST 提交与添加标签的既有后端逻辑
└── HTTP 路由、handler_admin、render 层的测试文件（未新增或修改）
```

### 行为与交互差异

| 场景 | 旧行为 | 新行为 |
|---|---|---|
| 管理首页 (`/admin`) | 仅显示新建收藏、站点设置、备份入口 | 新增「评论审核」入口 (`/admin/comments`) |
| 收藏编辑页 (`/admin/collections/<slug>/edit`) | 仅能修改收藏元信息；无下属邮票列表及子功能入口 | 新增新建邮票/分享链接/修订历史按钮、邮票网格（图链前台详情、标题链邮票编辑页）及删除收藏 POST 按钮 |
| 收藏编辑保存失败重绘 | 重绘编辑表单与错误提示 | 传入 `stamps = NULL`，错误重绘时下方邮票列表不显示 |
| 邮票编辑 (`/admin/stamps/<id>/edit`) | 无管理编辑入口；无法改标题描述、移除标签或删邮票 | 支持修改标题/描述（303 回编辑页；空标题或失败返 400 `"标题不能为空"`）、逐条移除标签、跳转添加标签/编辑 EXIF、删除邮票（303 回所属收藏编辑页，查不到收藏回 `/admin`） |
| 邮票 EXIF 编辑页 (`/admin/stamps/<id>/exif`) | 仅有 POST 接口，无 GET 页面入口 | 新增 GET 页面渲染既有 EXIF 编辑表单，邮票不存在返回 404 |
| 分享链接管理 (`/admin/collections/<slug>/shares`) | 无列表与撤销能力 | 新增列表页展示令牌与过期时间，支持按条 POST 撤销（303 回列表）；撤销后令牌不可再解析 |
| 创建分享链接 (`POST /admin/collections/<slug>/shares`) | `valid_days` 被忽略，数据库写入 `expires_at = NULL`；空密码可提交，失败默认提示英文 `"invalid share request"` | 前端密码框加 `required` 与「（必填）」标注；`valid_days` 为正整数时写入 UTC 当前时间 + N 天（`%Y-%m-%d %H:%M:%S`），留空或非法仍写 `NULL`；默认失败提示改为中文 `"分享请求无效，请填写访问密码后重试"` |

`philata_stamp_delete` 事务与文件删除边界：

```text
查询 stamps.image_path
  ├── 记录不存在 ──► 幂等返回 TRUE
  └── 记录存在 ──► [事务内] DELETE stamp_tags ──► DELETE stamps ──► COMMIT
                      │                                              │
                      └─ 任一步失败 ──► ROLLBACK ──► 返回 FALSE       ▼
                                                            [事务外] image_path 非空时 g_remove(磁盘文件)
                                                                     └─ 失败仅 g_warning，不回滚 DB，返回 TRUE
```

评审需关注的实现边界：

| 位置 | 当前行为 |
|---|---|
| `handler_admin.c`: `philata_handler_admin_share_revoke_post` | 仅按 `token` 删除 `collection_share_links`，未校验 `token` 是否属于路径中的 `<slug>` 收藏；忽略 `philata_share_revoke` 返回值直接 303 |
| `handler_admin.c`: `philata_handler_admin_stamp_update_post` | 忽略 `GError` 具体原因，所有失败分支均返回 400 `"标题不能为空"`（包含描述超长或底层错误） |
| `handler_admin.c`: `stamp_delete_post` / `tag_remove_post` | 忽略领域层返回错误，均直接 303 重定向 |
| `render.c`: `philata_render_admin_share_list` | `PhilataShareLink.has_password` 已查出但未写入模板上下文 |
| `collection_form` / `stamp_edit` / `share_list` 模板 | 删除收藏、删除邮票、撤销分享均为直接 POST 提交，无二次确认交互 |

### 验证边界

- **本次审阅范围**：仅静态通读 `philata-2262e57-e3a3b6f.diff` 全文（1709 行），未在本环境执行编译或测试命令。
- **diff 内已包含的自动化测试（仅 domain/repo 层，SQLite 临时库）**：
  - `tests/test_share.c`：创建分享链接 -> 列表查询（校验 `share_token`、`expires_at == NULL`、`has_password == TRUE`）-> 撤销 -> 列表清空且 `lookup` 返回 0。
  - `tests/test_stamp.c`：更新标题/描述且 `image_path` 不变、空白标题报 `PHILATA_STAMP_ERROR_INVALID_TITLE`；删除邮票级联清理 `stamp_tags`、重复删除幂等（用例中 `image_path` 为空字符串，跳过了磁盘文件删除路径）。
  - `tests/test_tag.c`：邮票双标签解除其一、重复解除幂等、解除不存在标签幂等。
- **未覆盖范围**：
  - 7 条新增 HTTP 路由的鉴权、CSRF 校验、非法 ID/路径 404 分支与重定向目标。
  - `POST /admin/collections/<slug>/shares` 的 `valid_days` 解析、非正数回退逻辑与中文错误提示。
  - 新增/修改模板的渲染结果与浏览器端 `required` / 行内表单交互。
  - `philata_stamp_delete` 的磁盘图片删除与删除失败告警分支、带 `expires_at` 分享链接的列表查询与非法 token 撤销。

如需继续核查，可展开 `src/server/http.c` 中相邻路由匹配顺序或本地运行完整 `make check`。
