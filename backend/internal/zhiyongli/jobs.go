package zhiyongli

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"reflect"
	"strings"
	"time"
)

// Job 不返回缓存路径、凭证、原始请求或模型响应。
type Job struct {
	ID                      int64         `json:"id"`
	UserID                  int64         `json:"user_id"`
	UserEmail               string        `json:"user_email"`
	PeriodType              string        `json:"period_type"`
	PeriodStart             string        `json:"period_start"`
	PeriodEnd               string        `json:"period_end"`
	RulesVersion            string        `json:"rules_version"`
	ScopeKey                string        `json:"scope_key"`
	RecheckReportID         *int64        `json:"recheck_report_id"`
	ResultReportID          *int64        `json:"result_report_id"`
	WorkdayScope            *WorkdayScope `json:"workday_scope,omitempty"`
	State                   string        `json:"state"`
	Active                  bool          `json:"active"`
	LatestJobID             int64         `json:"latest_job_id"`
	ResultPublicationStatus string        `json:"result_publication_status"`
	Phase                   string        `json:"phase"`
	CompletedUnits          int           `json:"completed_units"`
	TotalUnits              int           `json:"total_units"`
	Message                 string        `json:"message"`
	CreatedAt               time.Time     `json:"created_at"`
	UpdatedAt               time.Time     `json:"updated_at"`
}

type StartJobs struct {
	UserIDs      []int64 `json:"user_ids"`
	PeriodType   string  `json:"period_type"`
	PeriodStart  string  `json:"period_start"`
	RulesVersion string  `json:"rules_version,omitempty"`
}

func jobWindow(kind, start string, now time.Time) (string, error) {
	scope, err := readyWorkdayWindow(kind, start, now)
	if err != nil {
		return "", err
	}
	return scope.PeriodEnd, nil
}

func readyWorkdayWindow(kind, start string, now time.Time) (*WorkdayScope, error) {
	a, err := time.ParseInLocation("2006-01-02", start, time.FixedZone("CST", 8*3600))
	if err != nil || a.Format("2006-01-02") != start {
		return nil, invalid("周期开始日期无效")
	}
	var b time.Time
	switch kind {
	case "day":
		scope, err := dailyWindow(start)
		if err != nil {
			return nil, err
		}
		freeze, _ := time.Parse(time.RFC3339, scope.FreezeAt)
		if freeze.After(now) {
			return nil, invalid("当日23点前不启动日评分")
		}
		return scope, nil
	case "week":
		if a.Weekday() != time.Monday {
			return nil, invalid("周评分必须从周一开始")
		}
		b = a.AddDate(0, 0, 7)
	case "month":
		if a.Day() != 1 {
			return nil, invalid("月评分必须从每月1日开始")
		}
		b = a.AddDate(0, 1, 0)
	default:
		return nil, invalid("周期类型必须为day、week或month")
	}
	scope, err := workdayWindow(start, b.Format("2006-01-02"), "")
	if err != nil {
		return nil, err
	}
	if len(scope.WorkingDates) == 0 {
		return nil, invalid("该期间没有工作日，无需生成员工评分")
	}
	freeze, _ := time.Parse(time.RFC3339, scope.FreezeAt)
	if freeze.After(now) {
		return nil, invalid("工作日期间来源尚未封口")
	}
	return scope, nil
}

// Worker在执行任务期间持有(245,任务ID)会话锁；历史running标记不能代表实际活动。
const jobActive = `(j.state='running' AND EXISTS(SELECT 1 FROM pg_locks l WHERE l.locktype='advisory' AND l.database=(SELECT oid FROM pg_database WHERE datname=current_database()) AND l.classid=245 AND l.objid=j.id::oid AND l.objsubid=2 AND l.mode='ExclusiveLock' AND l.granted))`
const jobLatest = `(SELECT max(n.id) FROM zhiyongli_jobs n WHERE n.user_id=j.user_id AND n.period_type=j.period_type AND n.period_start=j.period_start)`

// 复评有独立Run绑定；普通任务仅关联最新已完成任务执行期间生成的同周期同规则报告。
// 排除任务开始前的旧报告，避免把旧发布结果误当成本次执行成功。
const jobResultMatch = `r.user_id=j.user_id AND r.period_type=j.period_type AND r.period_start=j.period_start AND r.period_end=j.period_end AND (
 r.run_id=j.recheck_run_id OR (j.recheck_report_id IS NULL AND j.state='completed' AND j.id=` + jobLatest + `
 AND r.created_at BETWEEN j.created_at AND j.updated_at AND r.body->'policy_versions'->>'rules'=j.rules_version))`
const jobResultOrder = ` ORDER BY r.revision DESC LIMIT 1`
const jobFields = `j.id,j.user_id,u.email,j.period_type,j.period_start::text,j.period_end::text,j.rules_version,j.state,j.phase,j.completed_units,j.total_units,j.message,j.created_at,j.updated_at,j.scope_key,j.workday_scope,j.recheck_report_id,` +
	`(SELECT r.id FROM zhiyongli_reports r WHERE ` + jobResultMatch + jobResultOrder + `),` + jobActive + `,` + jobLatest + `,COALESCE((SELECT r.publication_status FROM zhiyongli_reports r WHERE ` + jobResultMatch + jobResultOrder + `),'')`

func scanJob(row interface{ Scan(...any) error }) (Job, error) {
	var j Job
	var raw []byte
	err := row.Scan(&j.ID, &j.UserID, &j.UserEmail, &j.PeriodType, &j.PeriodStart, &j.PeriodEnd, &j.RulesVersion, &j.State, &j.Phase, &j.CompletedUnits, &j.TotalUnits, &j.Message, &j.CreatedAt, &j.UpdatedAt, &j.ScopeKey, &raw, &j.RecheckReportID, &j.ResultReportID, &j.Active, &j.LatestJobID, &j.ResultPublicationStatus)
	if err == nil && len(raw) > 0 {
		err = json.Unmarshal(raw, &j.WorkdayScope)
	}
	return j, err
}

func (s *Store) StartJobs(ctx context.Context, input StartJobs, actor int64) ([]Job, error) {
	return s.startJobsAt(ctx, input, actor, time.Now())
}

func (s *Store) startJobsAt(ctx context.Context, input StartJobs, actor int64, now time.Time) ([]Job, error) {
	if IsProcessRule(input.RulesVersion) {
		return s.startFormalJobsAt(ctx, input, actor, now)
	}
	if input.RulesVersion != "" && input.RulesVersion != RulesVersion {
		return nil, invalid("评审规则版本未登记")
	}
	scope, err := readyWorkdayWindow(input.PeriodType, input.PeriodStart, now)
	if err != nil {
		return nil, err
	}
	if len(input.UserIDs) < 1 || len(input.UserIDs) > 20 {
		return nil, invalid("请选择1至20个账户")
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
	scopeKey := scope.Version + ":" + scope.RegistrySHA
	raw, _ := json.Marshal(scope)
	result := make([]Job, 0, len(input.UserIDs))
	for _, id := range input.UserIDs {
		var allowed bool
		err = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM users u WHERE u.id=$1 AND u.deleted_at IS NULL AND NOT EXISTS(SELECT 1 FROM audit_whitelist_users w WHERE w.user_id=u.id))`, id).Scan(&allowed)
		if err != nil {
			return nil, err
		}
		if !allowed {
			return nil, invalid("所选账户不存在或已排除审计")
		}
		_, err = tx.ExecContext(ctx, `INSERT INTO zhiyongli_jobs(user_id,period_type,period_start,period_end,rules_version,created_by,scope_key,workday_scope) VALUES($1,$2,$3::date,$4::date,$5,$6,$7,$8::jsonb) ON CONFLICT(user_id,period_type,period_start,rules_version,scope_key) DO NOTHING`, id, input.PeriodType, input.PeriodStart, scope.PeriodEnd, RulesVersion, actor, scopeKey, string(raw))
		if err != nil {
			return nil, err
		}
		j, e := scanJob(tx.QueryRowContext(ctx, `SELECT `+jobFields+` FROM zhiyongli_jobs j JOIN users u ON u.id=j.user_id WHERE j.user_id=$1 AND j.period_type=$2 AND j.period_start=$3::date AND j.rules_version=$4 AND j.scope_key=$5`, id, input.PeriodType, input.PeriodStart, RulesVersion, scopeKey))
		if e != nil {
			return nil, e
		}
		result = append(result, j)
	}
	return result, tx.Commit()
}

// personalUsers 列出参与个人评分的账户：未删除、不在审计白名单、未被公共/自动化排除配置排除。
func (s *Store) personalUsers(ctx context.Context) ([]PreparationTarget, error) {
	excluded, err := excludedPersonalUsers()
	if err != nil {
		return nil, err
	}
	skip := map[int64]bool{}
	for _, id := range excluded {
		skip[id] = true
	}
	rows, err := s.db.QueryContext(ctx, `SELECT u.id,u.email FROM users u WHERE u.deleted_at IS NULL AND NOT EXISTS(SELECT 1 FROM audit_whitelist_users w WHERE w.user_id=u.id) ORDER BY u.id`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	users := []PreparationTarget{}
	for rows.Next() {
		var u PreparationTarget
		if err = rows.Scan(&u.UserID, &u.UserEmail); err != nil {
			return nil, err
		}
		if !skip[u.UserID] {
			users = append(users, u)
		}
	}
	return users, rows.Err()
}

// startJobsForUsers 按单次20人上限分批登记；同范围任务复用，重复触发不新建。
func (s *Store) startJobsForUsers(ctx context.Context, users []PreparationTarget, kind, start string, actor int64, now time.Time) ([]Job, error) {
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
		jobs, err := s.startJobsAt(ctx, StartJobs{UserIDs: ids, PeriodType: kind, PeriodStart: start}, actor, now)
		if err != nil {
			return nil, err
		}
		result = append(result, jobs...)
	}
	return result, nil
}

// lastClosedWorkweek 返回最近一个已封口工作周的周一：本周工作日已封口（通常为周六02:00后）取本周，否则取上一自然周。
func lastClosedWorkweek(now time.Time) string {
	tz := time.FixedZone("CST", 8*3600)
	now = now.In(tz)
	monday := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, tz).AddDate(0, 0, -(int(now.Weekday())+6)%7)
	scope, err := workdayWindow(monday.Format("2006-01-02"), monday.AddDate(0, 0, 7).Format("2006-01-02"), "")
	if err == nil && len(scope.WorkingDates) > 0 {
		if freeze, e := time.Parse(time.RFC3339, scope.FreezeAt); e == nil && !freeze.After(now) {
			return monday.Format("2006-01-02")
		}
	}
	return monday.AddDate(0, 0, -7).Format("2006-01-02")
}

// StartLastWeekJobs 为全部参评账户登记最近一个已封口工作周的评审；周期和人员均由服务端确定。
func (s *Store) StartLastWeekJobs(ctx context.Context, actor int64) ([]Job, error) {
	return s.startLastWeekJobsAt(ctx, actor, time.Now())
}

func (s *Store) startLastWeekJobsAt(ctx context.Context, actor int64, now time.Time) ([]Job, error) {
	users, err := s.personalUsers(ctx)
	if err != nil {
		return nil, err
	}
	if len(users) == 0 {
		return nil, invalid("没有可参与个人评分的账户")
	}
	return s.startJobsForUsers(ctx, users, "week", lastClosedWorkweek(now), actor, now)
}

type JobFilter struct {
	State  string
	Search string
	Sort   string
	View   string
}

func (f JobFilter) Validate() error {
	if f.View != "" && f.View != "current" && f.View != "history" && f.View != "all" {
		return invalid("评审记录范围无效")
	}
	if _, err := jobOrder(f.Sort); err != nil {
		return err
	}
	if len(f.Search) > 200 {
		return invalid("账户搜索不能超过200个字符")
	}
	switch f.State {
	case "", "queued", "running", "needs_review", "unknown", "failed", "completed", "no_activity":
		return nil
	default:
		return invalid("评审状态无效")
	}
}

func (s *Store) Jobs(ctx context.Context, page, size int, filters ...JobFilter) ([]Job, int64, error) {
	f := JobFilter{}
	if len(filters) > 0 {
		f = filters[0]
	}
	if err := f.Validate(); err != nil {
		return nil, 0, err
	}
	where, args := " WHERE true", []any{}
	if f.View == "current" {
		where += " AND j.id=" + jobLatest
	} else if f.View == "history" {
		where += " AND j.id<>" + jobLatest
	}
	if f.State != "" {
		args = append(args, f.State)
		where += fmt.Sprintf(" AND j.state=$%d", len(args))
	}
	if f.Search != "" {
		args = append(args, "%"+f.Search+"%")
		where += fmt.Sprintf(" AND u.email ILIKE $%d", len(args))
	}
	from := ` FROM zhiyongli_jobs j JOIN users u ON u.id=j.user_id`
	var total int64
	if err := s.db.QueryRowContext(ctx, `SELECT count(*)`+from+where, args...).Scan(&total); err != nil {
		return nil, 0, err
	}
	args = append(args, size, (page-1)*size)
	ordering, _ := jobOrder(f.Sort)
	order := " ORDER BY " + ordering
	rows, err := s.db.QueryContext(ctx, `SELECT `+jobFields+from+where+order+fmt.Sprintf(" LIMIT $%d OFFSET $%d", len(args)-1, len(args)), args...)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()
	items := []Job{}
	for rows.Next() {
		j, e := scanJob(rows)
		if e != nil {
			return nil, 0, e
		}
		items = append(items, j)
	}
	return items, total, rows.Err()
}

func (s *Store) ResumeJob(ctx context.Context, id int64) (Job, error) {
	// 与Worker使用同一会话锁空间；执行中不覆盖状态或重置回执。
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Job{}, err
	}
	defer tx.Rollback()
	var locked bool
	if err = tx.QueryRowContext(ctx, `SELECT pg_try_advisory_xact_lock(245,$1::int)`, id).Scan(&locked); err != nil {
		return Job{}, err
	}
	if !locked {
		return Job{}, ErrConflict
	}
	j, err := scanJob(tx.QueryRowContext(ctx, `SELECT `+jobFields+` FROM zhiyongli_jobs j JOIN users u ON u.id=j.user_id WHERE j.id=$1 FOR UPDATE OF j`, id))
	if errors.Is(err, sql.ErrNoRows) {
		return Job{}, ErrNotFound
	}
	if err != nil {
		return Job{}, err
	}
	if err = personalUserAllowed(j.UserID); err != nil {
		return Job{}, err
	}
	if (j.RulesVersion != RulesVersion && !IsProcessRule(j.RulesVersion)) || (j.State != "failed" && j.State != "needs_review") {
		return Job{}, ErrConflict
	}
	if j.RecheckReportID != nil {
		if err = lockRecheckUser(ctx, tx, j.UserID); err != nil {
			return Job{}, err
		}
		var newer bool
		err = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM zhiyongli_jobs WHERE user_id=$1 AND period_start=$2::date AND recheck_report_id IS NOT NULL AND id>$3 AND period_type=$4)`, j.UserID, j.PeriodStart, j.ID, j.PeriodType).Scan(&newer)
		if err != nil {
			return Job{}, err
		}
		if newer {
			return Job{}, fmt.Errorf("该人员同周期已有更新的复评，请查看新任务：%w", ErrConflict)
		}
	}
	phase, message := j.Phase, "等待从已有回执继续校验；不重新发送已发请求"
	if IsProcessRule(j.RulesVersion) {
		phase, message = "resume_requested", "等待从检查点恢复未完成评审；已采用结果和累计预算保留"
	}
	_, err = tx.ExecContext(ctx, `UPDATE zhiyongli_jobs SET state='queued',phase=$2,message=$3,updated_at=now() WHERE id=$1`, id, phase, message)
	if err != nil {
		return Job{}, err
	}
	j.State = "queued"
	j.Phase, j.Message = phase, message
	j.UpdatedAt = time.Now()
	return j, tx.Commit()
}

// ImportJob 限定任务人员和周期；新日评校验通过后直接发布，旧周月候选仍保留原发布操作。
func (s *Store) ImportJob(ctx context.Context, id int64, bundle Bundle) (Run, error) {
	return s.importJob(ctx, id, bundle, false)
}

func (s *Store) ImportDayJobDraft(ctx context.Context, id int64, bundle Bundle) (Run, error) {
	return s.importJob(ctx, id, bundle, true)
}

func (s *Store) importJob(ctx context.Context, id int64, bundle Bundle, draftOnly bool) (Run, error) {
	j, err := scanJob(s.db.QueryRowContext(ctx, `SELECT `+jobFields+` FROM zhiyongli_jobs j JOIN users u ON u.id=j.user_id WHERE j.id=$1`, id))
	if errors.Is(err, sql.ErrNoRows) {
		return Run{}, ErrNotFound
	}
	if err != nil {
		return Run{}, err
	}
	if j.State != "running" || (j.RulesVersion != RulesVersion && !IsProcessRule(j.RulesVersion)) || len(bundle.Reports) != 1 || (draftOnly && j.PeriodType != "day" && !IsProcessRule(j.RulesVersion)) || (j.RecheckReportID != nil && !draftOnly && !IsProcessRule(j.RulesVersion)) {
		return Run{}, ErrConflict
	}
	r := bundle.Reports[0]
	if strings.HasPrefix(j.ScopeKey, ProcessWorktimeVersion+":") {
		var report struct {
			Period struct {
				Scope *ProcessWorktime `json:"worktime_scope"`
			} `json:"period"`
		}
		if json.Unmarshal(r.ProcessReport, &report) != nil || report.Period.Scope == nil {
			return Run{}, invalid("新工作时段任务不能接入旧自然周期报告")
		}
	}
	if r.UserEmail != j.UserEmail || r.PeriodType != j.PeriodType || r.PeriodStart != j.PeriodStart || r.PeriodEnd != j.PeriodEnd || r.PolicyVersions.Rules != j.RulesVersion || !reflect.DeepEqual(r.WorkdayScope, j.WorkdayScope) {
		return Run{}, invalid("候选报告与评审任务人员、周期或规则不一致")
	}
	// Import本身按包摘要幂等；回执写入前崩溃时仍可续用同一报告，不创建重复修订。
	var actor int64
	if err = s.db.QueryRowContext(ctx, `SELECT created_by FROM zhiyongli_jobs WHERE id=$1`, j.ID).Scan(&actor); err != nil {
		return Run{}, err
	}
	var recheckJobID int64
	if j.RecheckReportID != nil {
		recheckJobID = j.ID
	}
	run, err := s.importBundle(ctx, bundle, actor, recheckJobID)
	if err != nil || (j.PeriodType != "day" && r.WeeklyReview == nil && !IsProcessRule(j.RulesVersion)) {
		return run, err
	}
	var reportID int64
	var revision int
	var status string
	if err = s.db.QueryRowContext(ctx, `SELECT id,revision,publication_status FROM zhiyongli_reports WHERE run_id=$1`, run.ID).Scan(&reportID, &revision, &status); err != nil {
		return Run{}, err
	}
	if draftOnly {
		if status != "draft" {
			return Run{}, ErrConflict
		}
		return run, nil
	}
	if status != "published" {
		if _, err = s.Publish(ctx, reportID, revision, actor); err != nil {
			return Run{}, err
		}
	}
	return run, nil
}
