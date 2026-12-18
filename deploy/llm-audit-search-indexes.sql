-- 发布前在现有数据库单独执行，不放进应用启动迁移，避免大表建索引延长停机。
-- 前置条件：已核实 pg_trgm 安装、磁盘余量和写入负载；必须关闭事务包裹。
-- 只索引搜索元数据，不索引请求/响应正文；保留原有 ILIKE 子串搜索语义。
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_llm_audit_logs_search_trgm
    ON llm_audit_logs USING gin (
        request_id gin_trgm_ops,
        session_id gin_trgm_ops,
        user_email gin_trgm_ops,
        api_key_name gin_trgm_ops,
        group_name gin_trgm_ops,
        model gin_trgm_ops,
        endpoint gin_trgm_ops
    );
