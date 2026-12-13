-- 显式登记的复核规则可保留自身身份发起周/月复评；既有记录及默认规则不变。
ALTER TABLE zhiyongli_jobs DROP CONSTRAINT IF EXISTS zhiyongli_jobs_recheck_scope;
ALTER TABLE zhiyongli_jobs ADD CONSTRAINT zhiyongli_jobs_recheck_scope CHECK (
    (recheck_report_id IS NOT NULL OR recheck_run_id IS NULL)
    AND (recheck_report_id IS NULL OR period_type='day' OR
        (period_type IN ('week','month') AND (
            rules_version IN ('pmje8-quality-aspects-20261129.1', 'pmje24-task-quality-20261130.1')
            OR rules_version ~ '^reviewed:[a-z0-9][a-z0-9.-]{0,95}$'
        )))
);
