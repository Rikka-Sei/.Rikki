请阅读 `trys/philata/src/domain/collection.c`（重点看 `philata_collection_restore_revision` 函数）和 `trys/philata/src/server/handler_public.c`（重点看 `philata_handler_collection_detail` 函数）。

请向懂技术但不熟悉 Philata 仓库的开发者讲清楚：调用恢复收藏历史版本时，代码实际怎么一步步执行；如果写修订历史那一步失败会发生什么；以及公开页读取邮集时怎么决定返回 200 还是 404。

请直接输出最终给用户看的汇报正文（使用中文）。
