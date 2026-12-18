-- 内容审计列表只读取摘要并按更新时间排序；并发建索引避免大表升级时阻塞写入。
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_llm_audit_logs_updated_at_id
    ON llm_audit_logs (updated_at DESC, id DESC);

-- 平台为等值筛选，复合索引同时满足过滤与稳定分页排序。
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_llm_audit_logs_platform_updated_at
    ON llm_audit_logs (platform, updated_at DESC, id DESC);
