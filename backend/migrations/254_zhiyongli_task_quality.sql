-- 新质量规则可登记周/月复评；旧版记录及唯一公开修订机制保持兼容。
ALTER TABLE zhiyongli_jobs DROP CONSTRAINT IF EXISTS zhiyongli_jobs_recheck_scope;
ALTER TABLE zhiyongli_jobs ADD CONSTRAINT zhiyongli_jobs_recheck_scope CHECK (
    (recheck_report_id IS NOT NULL OR recheck_run_id IS NULL)
    AND (recheck_report_id IS NULL OR period_type='day' OR
        (period_type IN ('week','month') AND rules_version IN (
            'pmje8-quality-aspects-20261129.1', 'pmje24-task-quality-20261130.1'
        )))
);
