原本后台建好收藏和邮票后，编辑页看不到所属邮票，没法改标题描述、删邮票、移除标签或打开 EXIF 编辑页；分享链接建完后查不到也撤不了，填的有效天数会被忽略，空密码提交还会弹英文报错。这次 4 个提交（26 个文件）补上了对应后端接口、7 条管理员路由和模板入口，管理员现在可在后台完成这些操作。

后台新增交互路径：
/admin（仪表盘新增评论审核入口）
└── /admin/collections/<slug>/edit（展示邮票网格及新建邮票/分享链接/修订历史/删除收藏入口）
    ├── /admin/collections/<slug>/shares（列出链接并可 POST .../revoke 撤销；创建时按 valid_days 写 UTC 过期时间，密码必填且失败改中文）
    └── /admin/stamps/<id>/edit（POST .../update 改标题描述、POST .../delete 删邮票、列出标签）
        ├── /admin/stamps/<id>/exif（补上 GET 入口）
        └── /admin/stamps/<id>/tags/remove（POST 解除标签关联）

验证边界、未改动范围与风险：
- 验证边界：diff 仅在 tests/test_{stamp,tag,share}.c 新增 4 个领域层 SQLite 单测；本次只读 diff，未实际编译运行。删邮票的磁盘删图（单测置空 image_path 跳过）、7 条新路由的鉴权/CSRF/重定向、valid_days 解析、模板渲染与前端 required 均无自动化测试。
- 明确未改：数据库表结构与迁移、公开站与 /share 访问鉴权、评论/备份/设置及 EXIF POST 写入未动；更新邮票不改图片路径与 EXIF；移除标签保留 tags 表记录；删图失败仅告警不回滚数据库。
- 已知风险：收藏更新失败重新渲染表单时传了 stamps=NULL（邮票列表会暂时空白）；邮票更新任意失败均报 400“标题不能为空”；删邮票/移标签/撤分享忽略后端错误直接 303 重定向。

按职责归类的改动：
1. 领域与仓储（include/philata、src/domain、src/repo）：新增 philata_stamp_update/delete（事务内先删 stamp_tags 再删 stamps，提交后删磁盘图）、philata_tag_detach_from_stamp、philata_share_list_for_collection/revoke 及 PhilataShareLink（模板未展示 has_password）。
2. 路由与处理器（src/server/http.c、handler_admin.c）：新增 7 条路由（均验登录态，POST 均验 CSRF）；收藏编辑 GET 附带邮票列表；POST .../shares 改为解析 valid_days 写入 expires_at 并中文化失败提示。
3. 渲染与模板（src/server/render.c、src/Makefile.am、templates/）：新增 share_list、stamp_edit 模板与渲染函数；扩展 collection_form、dashboard、share_form 及 theme.css（.inline-form）。

评审需确认：是否接受上述 3 处错误处理简化与缺少路由/删图测试，还是要求补上后再合入。
需要时可展开：26 个改动文件逐项清单 / 7 条新路由参数与跳转细节 / 4 个单测具体断言。
