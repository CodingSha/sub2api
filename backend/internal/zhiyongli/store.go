package zhiyongli

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strconv"
	"strings"
)

type Store struct{ db *sql.DB }

func NewStore(db *sql.DB) *Store { return &Store{db: db} }

func (s *Store) Import(ctx context.Context, b Bundle, actor int64) (Run, error) {
	return s.importBundle(ctx, b, actor, 0)
}

func (s *Store) importBundle(ctx context.Context, b Bundle, actor, recheckJobID int64) (Run, error) {
	if err := validateJSONBText(b.SourceName); err != nil {
		return Run{}, err
	}
	if b.SchemaVersion != 1 || strings.TrimSpace(b.SourceName) == "" || len(b.SourceName) > 120 || len(b.Reports) == 0 || len(b.Reports) > 100 {
		return Run{}, invalid("结果包须为v1，包含来源名称和1至100份报告")
	}
	seen := map[string]bool{}
	for i := range b.Reports {
		if e := b.Reports[i].Validate(); e != nil {
			return Run{}, invalid(fmt.Sprintf("第%d份报告：%s", i+1, e))
		}
		r := b.Reports[i]
		key := fmt.Sprintf("%s/%s/%s", r.UserEmail, r.PeriodType, r.PeriodStart)
		if seen[key] {
			return Run{}, invalid("同一结果包不能包含同人同周期多份报告")
		}
		seen[key] = true
	}
	raw, e := json.Marshal(b)
	if e != nil {
		return Run{}, e
	}
	// Python检查点会排序JSON键。正式包按内容规范化摘要，重启后的键顺序变化不产生新Run。
	for _, report := range b.Reports {
		if report.PolicyVersions.Scale == FormalProcessReportVersion {
			decoder := json.NewDecoder(bytes.NewReader(raw))
			decoder.UseNumber()
			var value any
			if e = decoder.Decode(&value); e != nil {
				return Run{}, e
			}
			if raw, e = canonicalProcessJSON(value); e != nil {
				return Run{}, e
			}
			break
		}
	}
	if recheckJobID != 0 {
		raw = fmt.Appendf(raw, "\nrecheck:%d", recheckJobID)
	}
	hash := sha256.Sum256(raw)
	digest := hex.EncodeToString(hash[:])
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return Run{}, e
	}
	defer tx.Rollback()
	// 导入与发布均为小事务；全模块事务锁避免同周期修订分配/发布交错。
	if _, e = tx.ExecContext(ctx, "SELECT pg_advisory_xact_lock(241241)"); e != nil {
		return Run{}, e
	}
	var run Run
	e = tx.QueryRowContext(ctx, `SELECT id,digest,source_name,report_count,created_at FROM zhiyongli_runs WHERE digest=$1`, digest).Scan(&run.ID, &run.Digest, &run.SourceName, &run.ReportCount, &run.CreatedAt)
	if e == nil {
		return run, tx.Commit()
	}
	if !errors.Is(e, sql.ErrNoRows) {
		return Run{}, e
	}
	if recheckJobID != 0 {
		var linked sql.NullInt64
		e = tx.QueryRowContext(ctx, `SELECT recheck_run_id FROM zhiyongli_jobs WHERE id=$1 AND recheck_report_id IS NOT NULL FOR UPDATE`, recheckJobID).Scan(&linked)
		if e != nil {
			return Run{}, e
		}
		if linked.Valid {
			return Run{}, ErrConflict
		}
	}
	e = tx.QueryRowContext(ctx, `INSERT INTO zhiyongli_runs(digest,source_name,report_count,created_by) VALUES($1,$2,$3,$4) RETURNING id,digest,source_name,report_count,created_at`, digest, b.SourceName, len(b.Reports), actor).Scan(&run.ID, &run.Digest, &run.SourceName, &run.ReportCount, &run.CreatedAt)
	if e != nil {
		return Run{}, e
	}
	for _, r := range b.Reports {
		var uid int64
		e = tx.QueryRowContext(ctx, `SELECT id FROM users WHERE email=$1 AND deleted_at IS NULL`, r.UserEmail).Scan(&uid)
		if errors.Is(e, sql.ErrNoRows) {
			return Run{}, invalid("结果账户不存在：" + r.UserEmail)
		}
		if e != nil {
			return Run{}, e
		}
		if len(r.ProcessReport) > 0 {
			var source struct {
				Version string `json:"version"`
				Source  struct {
					UserID string `json:"user_id"`
				} `json:"source"`
			}
			if e = json.Unmarshal(r.ProcessReport, &source); e != nil {
				return Run{}, e
			}
			if source.Version == FormalProcessReportVersion && source.Source.UserID != strconv.FormatInt(uid, 10) {
				return Run{}, invalid("正式报告的来源人员与账户映射不一致")
			}
		}
		if e = personalUserAllowed(uid); e != nil {
			return Run{}, e
		}
		if e = r.validatePublishedDays(ctx, tx, uid); e != nil {
			return Run{}, e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE zhiyongli_reports SET publication_status='superseded' WHERE user_id=$1 AND period_type=$2 AND period_start=$3::date AND publication_status='draft'`, uid, r.PeriodType, r.PeriodStart); e != nil {
			return Run{}, e
		}
		// 证据只在专表保存，摘要/列表不返回原文。
		items := r.Items
		r.Items = append([]Item(nil), items...)
		for i := range r.Items {
			r.Items[i].Evidence = nil
		}
		var cases []TaskCase
		if r.TaskReview != nil {
			cases = r.TaskReview.Cases
			summary := *r.TaskReview
			summary.Cases = append([]TaskCase(nil), cases...)
			for i := range summary.Cases {
				summary.Cases[i].Records = nil
			}
			r.TaskReview = &summary
		}
		body, e := json.Marshal(r)
		if e != nil {
			return Run{}, e
		}
		var id int64
		e = tx.QueryRowContext(ctx, `INSERT INTO zhiyongli_reports(run_id,user_id,period_type,period_start,period_end,revision,body)
            SELECT $1,$2,$3,$4::date,$5::date,COALESCE(MAX(revision),0)+1,$6::jsonb FROM zhiyongli_reports WHERE user_id=$2 AND period_type=$3 AND period_start=$4::date RETURNING id`, run.ID, uid, r.PeriodType, r.PeriodStart, r.PeriodEnd, string(body)).Scan(&id)
		if e != nil {
			return Run{}, e
		}
		for _, c := range cases {
			body, err := json.Marshal(c)
			if err != nil {
				return Run{}, err
			}
			if _, err = tx.ExecContext(ctx, `INSERT INTO zhiyongli_task_cases(report_id,case_key,body) VALUES($1,$2,$3::jsonb)`, id, c.ID, string(body)); err != nil {
				return Run{}, err
			}
		}
		for _, it := range items {
			for _, ev := range it.Evidence {
				body, e := json.Marshal(ev)
				if e != nil {
					return Run{}, e
				}
				if _, e = tx.ExecContext(ctx, `INSERT INTO zhiyongli_evidence(report_id,item_code,evidence_key,body) VALUES($1,$2,$3,$4::jsonb)`, id, it.Code, ev.ID, string(body)); e != nil {
					return Run{}, e
				}
			}
		}
	}
	if recheckJobID != 0 {
		if _, e = tx.ExecContext(ctx, `UPDATE zhiyongli_jobs SET recheck_run_id=$1 WHERE id=$2`, run.ID, recheckJobID); e != nil {
			return Run{}, e
		}
	}
	if e = tx.Commit(); e != nil {
		return Run{}, e
	}
	return run, nil
}

type scanner interface{ Scan(...any) error }

func scanReport(row scanner) (Report, error) {
	var r Report
	var body []byte
	e := row.Scan(&r.ID, &r.UserID, &r.Revision, &r.PublicationStatus, &r.PublishedAt, &r.CreatedAt, &body)
	if errors.Is(e, sql.ErrNoRows) {
		return r, ErrNotFound
	}
	if e != nil {
		return r, e
	}
	e = json.Unmarshal(body, &r.Result)
	if e == nil {
		r.ScoreExplanation = scoreExplanation(r.Result)
	}
	return r, e
}

const reportColumns = "r.id,r.user_id,r.revision,r.publication_status,r.published_at,r.created_at,r.body"

func filterSQL(f Filter) (string, []any) {
	where := " WHERE true"
	args := []any{}
	add := func(expr string, v any) { args = append(args, v); where += fmt.Sprintf(expr, len(args)) }
	if f.UserID > 0 {
		add(" AND r.user_id=$%d", f.UserID)
		where += " AND r.publication_status='published'"
	}
	if f.PeriodType != "" {
		add(" AND r.period_type=$%d", f.PeriodType)
	}
	if f.PeriodStart != "" {
		add(" AND r.period_start=$%d::date", f.PeriodStart)
	}
	if f.Status != "" {
		add(" AND r.publication_status=$%d", f.Status)
	} else {
		where += " AND r.publication_status <> 'superseded'"
	}
	if f.Search != "" {
		add(" AND r.body->>'user_email' ILIKE $%d", "%"+f.Search+"%")
	}
	return where, args
}
func (s *Store) List(ctx context.Context, f Filter) ([]Report, int64, error) {
	order, err := reportOrder(f)
	if err != nil {
		return nil, 0, err
	}
	where, args := filterSQL(f)
	var total int64
	if e := s.db.QueryRowContext(ctx, "SELECT count(*) FROM zhiyongli_reports r"+where, args...).Scan(&total); e != nil {
		return nil, 0, e
	}
	args = append(args, f.PageSize, (f.Page-1)*f.PageSize)
	query := "SELECT " + reportColumns + " FROM zhiyongli_reports r" + where + " ORDER BY " + order + fmt.Sprintf(" LIMIT $%d OFFSET $%d", len(args)-1, len(args))
	rows, e := s.db.QueryContext(ctx, query, args...)
	if e != nil {
		return nil, 0, e
	}
	defer rows.Close()
	items := []Report{}
	for rows.Next() {
		r, e := scanReport(rows)
		if e != nil {
			return nil, 0, e
		}
		r.Items = nil
		r.WeeklyReports = nil
		r.TaskReview = nil
		r.DailyReview = nil
		r.WeeklyReview = nil
		r.ProcessReport = nil
		items = append(items, r)
	}
	return items, total, rows.Err()
}
func (s *Store) Get(ctx context.Context, id, owner int64) (Report, error) {
	where := " WHERE r.id=$1"
	args := []any{id}
	if owner > 0 {
		where += " AND r.user_id=$2 AND r.publication_status='published'"
		args = append(args, owner)
	}
	r, e := scanReport(s.db.QueryRowContext(ctx, "SELECT "+reportColumns+" FROM zhiyongli_reports r"+where, args...))
	if e != nil {
		return r, e
	}
	// 同一次查询复查权限：发布切换后旧修订不得继续从个人接口读取证据。
	query := `SELECT e.item_code,e.body FROM zhiyongli_evidence e JOIN zhiyongli_reports r ON r.id=e.report_id` + where + " ORDER BY e.item_code,e.evidence_key"
	rows, e := s.db.QueryContext(ctx, query, args...)
	if e != nil {
		return r, e
	}
	defer rows.Close()
	for i := range r.Items {
		r.Items[i].Evidence = []Evidence{}
	}
	for rows.Next() {
		var code string
		var raw []byte
		var ev Evidence
		if e = rows.Scan(&code, &raw); e != nil {
			return r, e
		}
		if e = json.Unmarshal(raw, &ev); e != nil {
			return r, e
		}
		for i := range r.Items {
			if r.Items[i].Code == code {
				r.Items[i].Evidence = append(r.Items[i].Evidence, ev)
			}
		}
	}
	if e = rows.Err(); e != nil {
		return r, e
	}
	// 周快照只用于后台重算月资格，不通过报告详情重复公开证据。
	r.WeeklyReports = nil
	if owner > 0 && r.PeriodType == "week" && r.Score != nil {
		r.CompanyRank, e = s.companyRank(ctx, r.ID, owner)
		if e != nil {
			return Report{}, e
		}
	}
	return r, nil
}
func (s *Store) Publish(ctx context.Context, id int64, revision int, actor int64) (Report, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return Report{}, e
	}
	defer tx.Rollback()
	if _, e = tx.ExecContext(ctx, "SELECT pg_advisory_xact_lock(241241)"); e != nil {
		return Report{}, e
	}
	if e = publishReportTx(ctx, tx, id, revision, actor); e != nil {
		return Report{}, e
	}
	if e = tx.Commit(); e != nil {
		return Report{}, e
	}
	return s.Get(ctx, id, 0)
}

// 单份与整批发布复用相同的权限、修订及工作日范围检查。
func publishReportTx(ctx context.Context, tx *sql.Tx, id int64, revision int, actor int64) error {
	r, e := scanReport(tx.QueryRowContext(ctx, "SELECT "+reportColumns+" FROM zhiyongli_reports r WHERE r.id=$1 FOR UPDATE", id))
	if e != nil {
		return e
	}
	if revision != r.Revision || r.PublicationStatus == "superseded" {
		return ErrConflict
	}
	if e = personalUserAllowed(r.UserID); e != nil {
		return e
	}
	if e = r.validatePublishedDays(ctx, tx, r.UserID); e != nil {
		return e
	}
	if r.PublicationStatus == "published" {
		return nil
	}
	if r.PeriodType == "day" {
		var unfinished bool
		e = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM zhiyongli_jobs j JOIN zhiyongli_reports r ON r.run_id=j.recheck_run_id WHERE r.id=$1 AND j.state<>'completed')`, id).Scan(&unfinished)
		if e != nil {
			return e
		}
		if unfinished {
			return fmt.Errorf("复评任务尚未完成，请先查看评审进度：%w", ErrConflict)
		}
	}
	if r.SampleInitial != nil {
		return invalid("抽样初评仅供管理员查看，不能作为正式周期评分发布")
	}
	if len(r.ProcessReport) > 0 {
		var envelope struct {
			Version string `json:"version"`
			Status  string `json:"status"`
		}
		if json.Unmarshal(r.ProcessReport, &envelope) != nil || envelope.Version != FormalProcessReportVersion || envelope.Status != "validated" {
			return invalid("新流程报告仍是研究候选，完成规则与页面验收后才能发布")
		}
		if e = r.Validate(); e != nil {
			return e
		}
	}
	if r.PeriodType != "day" && r.PolicyVersions.Rules == RulesVersion && r.WorkdayScope == nil {
		return invalid("该候选为历史自然周范围，请按当前工作日范围重评后发布")
	}
	var latest int
	if e = tx.QueryRowContext(ctx, `SELECT MAX(revision) FROM zhiyongli_reports WHERE user_id=$1 AND period_type=$2 AND period_start=$3::date`, r.UserID, r.PeriodType, r.PeriodStart).Scan(&latest); e != nil {
		return e
	}
	if latest != revision {
		return ErrConflict
	}
	if _, e = tx.ExecContext(ctx, `UPDATE zhiyongli_reports SET publication_status='superseded' WHERE user_id=$1 AND period_type=$2 AND period_start=$3::date AND publication_status='published'`, r.UserID, r.PeriodType, r.PeriodStart); e != nil {
		return e
	}
	if _, e = tx.ExecContext(ctx, `UPDATE zhiyongli_reports SET publication_status='published',published_by=$2,published_at=now() WHERE id=$1`, id, actor); e != nil {
		return e
	}
	return nil
}
func (s *Store) Runs(ctx context.Context, page, size int) ([]Run, int64, error) {
	var total int64
	if e := s.db.QueryRowContext(ctx, `SELECT count(*) FROM zhiyongli_runs`).Scan(&total); e != nil {
		return nil, 0, e
	}
	rows, e := s.db.QueryContext(ctx, `SELECT id,digest,source_name,report_count,created_at FROM zhiyongli_runs ORDER BY id DESC LIMIT $1 OFFSET $2`, size, (page-1)*size)
	if e != nil {
		return nil, 0, e
	}
	defer rows.Close()
	items := []Run{}
	for rows.Next() {
		var r Run
		if e = rows.Scan(&r.ID, &r.Digest, &r.SourceName, &r.ReportCount, &r.CreatedAt); e != nil {
			return nil, 0, e
		}
		items = append(items, r)
	}
	return items, total, rows.Err()
}
