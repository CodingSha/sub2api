-- 新周/月流程沿用复评Run绑定；旧日评数据和引用不变。
ALTER TABLE zhiyongli_jobs DROP CONSTRAINT IF EXISTS zhiyongli_jobs_recheck_scope;
ALTER TABLE zhiyongli_jobs ADD CONSTRAINT zhiyongli_jobs_recheck_scope CHECK (
    (recheck_report_id IS NOT NULL OR recheck_run_id IS NULL)
    AND (recheck_report_id IS NULL OR period_type='day' OR
        (period_type IN ('week','month') AND rules_version='pmje8-quality-aspects-20261129.1'))
);
DROP INDEX IF EXISTS zhiyongli_jobs_active_day_recheck;
CREATE UNIQUE INDEX zhiyongli_jobs_active_period_recheck
    ON zhiyongli_jobs(user_id,period_type,period_start,rules_version)
    WHERE recheck_report_id IS NOT NULL AND state IN ('queued','running');
