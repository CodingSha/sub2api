package zhiyongli

import (
	"context"
	"database/sql"
	"errors"
	"strings"
	"time"
)

const FormalProcessScope = "process-period-20261129.1"

// 首次上线可从本周开始周评、从下月开始月评，避免隐式补评上线前的整月。
func firstProcessMonth(c ScheduleConfig, firstWeek time.Time) (time.Time, error) {
	base := time.Date(firstWeek.Year(), firstWeek.Month(), 1, 0, 0, 0, 0, firstWeek.Location())
	if c.FirstMonth == "" {
		return base, nil
	}
	month, err := time.ParseInLocation("2006-01-02", c.FirstMonth, firstWeek.Location())
	if err != nil || month.Format("2006-01-02") != c.FirstMonth || month.Day() != 1 || month.Before(base) {
		return time.Time{}, invalid("月评起点须为启用周所在月或后续月份的1日")
	}
	return month, nil
}

func (s *Store) StartLastWeekProcessJobs(ctx context.Context, actor int64) ([]Job, error) {
	return s.StartLastWeekProcessJobsForRule(ctx, actor, QualityProcessRule)
}

func (s *Store) StartLastWeekProcessJobsForRule(ctx context.Context, actor int64, rule string) ([]Job, error) {
	if !IsProcessRule(rule) {
		return nil, invalid("评审规则版本未登记")
	}
	users, err := s.personalUsers(ctx)
	if err != nil {
		return nil, err
	}
	now := time.Now().In(time.FixedZone("CST", 8*3600))
	start := now.AddDate(0, 0, -(int(now.Weekday())+6)%7-7).Format("2006-01-02")
	result := []Job{}
	for i := 0; i < len(users); i += 20 {
		last := i + 20
		if last > len(users) {
			last = len(users)
		}
		ids := []int64{}
		for _, u := range users[i:last] {
			ids = append(ids, u.UserID)
		}
		jobs, e := s.startFormalJobsAt(ctx, StartJobs{UserIDs: ids, PeriodType: "week", PeriodStart: start, RulesVersion: rule}, actor, now)
		if e != nil {
			return nil, e
		}
		result = append(result, jobs...)
	}
	return result, nil
}

func (s *Store) StartReportRecheck(ctx context.Context, id, actor int64) (Job, error) {
	var kind string
	err := s.db.QueryRowContext(ctx, `SELECT period_type FROM zhiyongli_reports WHERE id=$1`, id).Scan(&kind)
	if errors.Is(err, sql.ErrNoRows) {
		return Job{}, ErrNotFound
	}
	if err != nil {
		return Job{}, err
	}
	if kind == "day" {
		return s.StartDayRecheck(ctx, id, actor)
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Job{}, err
	}
	defer tx.Rollback()
	var userID int64
	var start, end, status, originalRule string
	if err = tx.QueryRowContext(ctx, `SELECT user_id,period_start::text,period_end::text,publication_status,COALESCE(body->'policy_versions'->>'rules','') FROM zhiyongli_reports WHERE id=$1`, id).Scan(&userID, &start, &end, &status, &originalRule); err != nil {
		return Job{}, err
	}
	if status != "draft" && status != "published" {
		return Job{}, invalid("只能复评当前待发布或已发布报告")
	}
	closed, err := formalPeriod(kind, start, time.Now())
	if start >= "2026-11-30" {
		tz := time.FixedZone("CST", 8*3600)
		a, e := time.ParseInLocation("2006-01-02", start, tz)
		b, be := time.ParseInLocation("2006-01-02", end, tz)
		if e != nil || be != nil {
			return Job{}, invalid("复评周期日期无效")
		}
		ready, e := processReady(a, b)
		if e != nil {
			return Job{}, e
		}
		if !ready.IsZero() && !time.Now().Before(ready) {
			closed = end
			err = nil
		}
	}
	if err != nil {
		return Job{}, err
	}
	if closed != end {
		return Job{}, invalid("原报告周期范围无效")
	}
	if err = personalUserAllowed(userID); err != nil {
		return Job{}, err
	}
	if err = lockRecheckUser(ctx, tx, userID); err != nil {
		return Job{}, err
	}
	var allowed bool
	if err = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM users u WHERE u.id=$1 AND u.deleted_at IS NULL AND NOT EXISTS(SELECT 1 FROM audit_whitelist_users w WHERE w.user_id=u.id))`, userID).Scan(&allowed); err != nil {
		return Job{}, err
	}
	if !allowed {
		return Job{}, invalid("账户不在当前个人评审范围")
	}
	rule := QualityProcessRule
	if strings.HasPrefix(originalRule, "plan:") || strings.HasPrefix(originalRule, "reviewed:") {
		if !IsProcessRule(originalRule) {
			return Job{}, invalid("原方案或复核规则不再登记，不能切换规则复评")
		}
		rule = originalRule
	}
	query := `SELECT ` + jobFields + ` FROM zhiyongli_jobs j JOIN users u ON u.id=j.user_id WHERE `
	j, err := scanJob(tx.QueryRowContext(ctx, query+`j.user_id=$1 AND j.period_type=$2 AND j.period_start=$3::date AND j.rules_version=$4 AND j.recheck_report_id IS NOT NULL AND j.state IN ('queued','running')`, userID, kind, start, rule))
	if err == nil {
		return j, tx.Commit()
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return Job{}, err
	}
	var jobID int64
	scope := FormalProcessScope
	if start >= "2026-11-30" {
		scope = ProcessWorktimeVersion
	}
	err = tx.QueryRowContext(ctx, `WITH next_job AS (SELECT nextval(pg_get_serial_sequence('zhiyongli_jobs','id')) AS id)
        INSERT INTO zhiyongli_jobs(id,user_id,period_type,period_start,period_end,rules_version,created_by,scope_key,recheck_report_id,message)
        SELECT id,$1,$2,$3::date,$4::date,$5,$6,$7 || ':recheck:' || id::text,$8,'等待重新采集完整周期来源'
        FROM next_job RETURNING id`, userID, kind, start, end, rule, actor, scope, id).Scan(&jobID)
	if err != nil {
		return Job{}, err
	}
	j, err = scanJob(tx.QueryRowContext(ctx, query+`j.id=$1`, jobID))
	if err != nil {
		return Job{}, err
	}
	return j, tx.Commit()
}

// formalPeriod 使用北京时间完整自然周期；周日24点与周一0点是同一个封口时刻。
func formalPeriod(kind, start string, now time.Time) (string, error) {
	tz := time.FixedZone("CST", 8*3600)
	a, err := time.ParseInLocation("2006-01-02", start, tz)
	if err != nil || a.Format("2006-01-02") != start {
		return "", invalid("周期开始日期无效")
	}
	var end time.Time
	if kind == "week" && a.Weekday() == time.Monday {
		end = a.AddDate(0, 0, 7)
	} else if kind == "month" && a.Day() == 1 {
		end = a.AddDate(0, 1, 0)
	} else {
		return "", invalid("正式评审仅支持完整自然周或自然月")
	}
	if end.After(now) {
		return "", invalid("完整周期尚未封口")
	}
	return end.Format("2006-01-02"), nil
}

func (s *Store) startFormalJobsAt(ctx context.Context, input StartJobs, actor int64, now time.Time) ([]Job, error) {
	scope := FormalProcessScope
	if input.PeriodStart >= "2026-11-30" {
		scope = ProcessWorktimeVersion
	}
	return s.startProcessJobsWithScope(ctx, input, actor, now, scope)
}

func (s *Store) startProcessJobsWithScope(ctx context.Context, input StartJobs, actor int64, now time.Time, scope string) ([]Job, error) {
	rule := input.RulesVersion
	if rule == "" {
		rule = QualityProcessRule
	}
	if !IsProcessRule(rule) {
		return nil, invalid("评审规则版本未登记")
	}
	end, err := formalPeriod(input.PeriodType, input.PeriodStart, now)
	if scope == ProcessWorktimeVersion {
		tz := time.FixedZone("CST", 8*3600)
		a, e := time.ParseInLocation("2006-01-02", input.PeriodStart, tz)
		if e != nil || a.Format("2006-01-02") != input.PeriodStart {
			return nil, invalid("周期日期无效")
		}
		b := a.AddDate(0, 0, 7)
		if input.PeriodType == "month" && a.Day() == 1 {
			b = a.AddDate(0, 1, 0)
		} else if input.PeriodType != "week" || a.Weekday() != time.Monday {
			return nil, invalid("周期范围无效")
		}
		ready, e := processReady(a, b)
		if e != nil {
			return nil, e
		}
		if ready.IsZero() || now.Before(ready) {
			return nil, invalid("法定工作时段尚未封口或该周期无工作日")
		}
		end = b.Format("2006-01-02")
		err = nil
	}
	if err != nil {
		return nil, err
	}
	if len(input.UserIDs) < 1 || len(input.UserIDs) > 20 || actor <= 0 {
		return nil, invalid("请选择1至20个账户及有效管理身份")
	}
	seen := map[int64]bool{}
	for _, id := range input.UserIDs {
		if id <= 0 || seen[id] {
			return nil, invalid("账户ID无效或重复")
		}
		seen[id] = true
		if err = personalUserAllowed(id); err != nil {
			return nil, err
		}
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	result := []Job{}
	scopeKey := scope + ":" + rule
	for _, id := range input.UserIDs {
		var allowed bool
		if err = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM users u WHERE u.id=$1 AND u.deleted_at IS NULL AND NOT EXISTS(SELECT 1 FROM audit_whitelist_users w WHERE w.user_id=u.id))`, id).Scan(&allowed); err != nil {
			return nil, err
		}
		if !allowed {
			return nil, invalid("所选账户不存在或已排除审计")
		}
		_, err = tx.ExecContext(ctx, `INSERT INTO zhiyongli_jobs(user_id,period_type,period_start,period_end,rules_version,created_by,scope_key) VALUES($1,$2,$3::date,$4::date,$5,$6,$7) ON CONFLICT(user_id,period_type,period_start,rules_version,scope_key) DO NOTHING`, id, input.PeriodType, input.PeriodStart, end, rule, actor, scopeKey)
		if err != nil {
			return nil, err
		}
		j, e := scanJob(tx.QueryRowContext(ctx, `SELECT `+jobFields+` FROM zhiyongli_jobs j JOIN users u ON u.id=j.user_id WHERE j.user_id=$1 AND j.period_type=$2 AND j.period_start=$3::date AND j.rules_version=$4 AND j.scope_key=$5`, id, input.PeriodType, input.PeriodStart, rule, scopeKey))
		if e != nil {
			return nil, e
		}
		result = append(result, j)
	}
	return result, tx.Commit()
}

func (s *Store) scheduleFormal(ctx context.Context, c ScheduleConfig, now time.Time, users []PreparationTarget) (ScheduleResult, error) {
	result := ScheduleResult{Enabled: true, Jobs: []Job{}, NonEvaluationWeeks: []string{}}
	tz := time.FixedZone("CST", 8*3600)
	now = now.In(tz)
	first, _ := time.ParseInLocation("2006-01-02", c.FirstWeek, tz)
	queue := func(kind string, start time.Time) error {
		rule, err := planRuleForPeriod(start.Format("2006-01-02"))
		if err != nil {
			return err
		}
		for i := 0; i < len(users); i += 20 {
			last := i + 20
			if last > len(users) {
				last = len(users)
			}
			ids := []int64{}
			for _, u := range users[i:last] {
				ids = append(ids, u.UserID)
			}
			jobs, err := s.startProcessJobsWithScope(ctx, StartJobs{UserIDs: ids, PeriodType: kind, PeriodStart: start.Format("2006-01-02"), RulesVersion: rule}, c.ActorID, now, FormalProcessScope)
			if err != nil {
				return err
			}
			result.Jobs = append(result.Jobs, jobs...)
		}
		return nil
	}
	for day := first; !day.AddDate(0, 0, 7).After(now); day = day.AddDate(0, 0, 7) {
		if err := queue("week", day); err != nil {
			return result, err
		}
	}
	month, err := firstProcessMonth(c, first)
	if err != nil {
		return result, err
	}
	for day := month; !day.AddDate(0, 1, 0).After(now); day = day.AddDate(0, 1, 0) {
		if err := queue("month", day); err != nil {
			return result, err
		}
	}
	prepareMonth := now.Format("2006-01") + "-01"
	if prepareMonth < month.Format("2006-01-02") {
		prepareMonth = ""
	}
	result.ProcessPreparation = &ProcessPreparation{WeekStart: now.AddDate(0, 0, -(int(now.Weekday())+6)%7).Format("2006-01-02"), MonthStart: prepareMonth, ThroughAt: now.Format(time.RFC3339), Users: users}
	weekRule, err := planRuleForPeriod(result.ProcessPreparation.WeekStart)
	if err != nil {
		return result, err
	}
	monthRule, err := planRuleForPeriod(result.ProcessPreparation.MonthStart)
	if err != nil {
		return result, err
	}
	result.ProcessPreparation.RulesVersions = map[string]string{"week": weekRule, "month": monthRule}

	return result, nil
}
