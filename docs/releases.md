# 变更发布

导入采用按记录单调递增的序列号。同序列重放只允许内容完全相同。撤回使用 withdrawn=true。
把一页的 ceiling 和返回的 after 带到下一页，可以稳定遍历一次相同的草稿输入区间。

线上返回 generation、revision 和 snapshot，可复核实际使用的发布、策略和文档快照。
预览在同一事务上读取草稿输入和策略。发布可以比较 expected_high_water、expected_checksum 或 expected_preview_checksum。
同时指定 examples 和 require_match=true 时，发布要求每条业务样例命中预期首条结果。
发生写竞争时，先读当前发布，再由操作人决定是否重新提交。

每次发布都冻结一份“本版净改动”：只比较发布快照与其父发布的真实内容，序号变化、同批原样重传和改走又改回都不计。因此改动单数等于本版实际改变内容的记录数，重传同一批补录不会让它变化。回退按回退批次重新计算，不沿用被替换版本的改动集。迟到补录只在包含它的后续发布中出现。
GET /v1/releases 的每条版本带 changed；GET /v1/release-changes 按 generation 或当前发布游标分页读取该批改动，返回 after、ceiling、changed 与每条的 before_sequence、after_sequence、kind。整页绑定同一发布批次：并发补录与发布不会把一次遍历跨到另一版本。
回滚使用目标历史版本的成员范围，在里面使用现行记录和现行策略。已撤回的数据继续保持撤回。

可观察查询把命中结果挂到当时的 generation。回执只接受实际曝光的条目及同一身份，重复事件计一次。

如果导入草稿或回滚后的在线成员范围与输入不一致，业务操作返回版本冲突。发布员明确发布后，业务操作才会继续。
