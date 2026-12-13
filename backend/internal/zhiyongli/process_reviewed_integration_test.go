//go:build integration

package zhiyongli

import (
	"context"
	"encoding/json"
	"os"
	"strconv"
	"strings"
	"testing"

	"github.com/Wei-Shaw/sub2api/migrations"
)

func TestReviewedPythonZeroImportsAndRecoversInIsolatedPostgres(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_REVIEWED_FORMAL_FIXTURE")
	if filename == "" {
		t.Skip("未指定实际零来源封装夹具")
	}
	raw, err := os.ReadFile(filename)
	var bundle Bundle
	if err != nil || json.Unmarshal(raw, &bundle) != nil || len(bundle.Reports) != 1 {
		t.Fatal("实际封装夹具不可读", err)
	}
	r := bundle.Reports[0]
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	var body qualityProcessBody
	if json.Unmarshal(r.ProcessReport, &body) != nil || body.Execution.Runtime != "source_empty" || body.Execution.Requests != 0 {
		t.Fatal("本用例必须使用真实零来源程序结果，不模拟有分模型评审")
	}
	uid, err := strconv.ParseInt(body.Source.UserID, 10, 64)
	if err != nil || uid <= 1 {
		t.Fatal("零来源夹具须为明确普通账户", err)
	}
	s := testStore(t)
	preparePlanStore(t, s)
	migration, err := migrations.FS.ReadFile("255_zhiyongli_reviewed_rechecks.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec(string(migration)); err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec(`INSERT INTO users(id,email,role) VALUES($1,$2,'user')
        ON CONFLICT(id) DO UPDATE SET email=EXCLUDED.email,role='user'`, uid, r.UserEmail); err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	jobs, err := s.StartJobs(ctx, StartJobs{UserIDs: []int64{uid}, PeriodType: r.PeriodType, PeriodStart: r.PeriodStart, RulesVersion: r.PolicyVersions.Rules}, 1)
	if err != nil || len(jobs) != 1 {
		t.Fatal("新规则作业未正确冻结", err)
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", jobs[0].ID); err != nil {
		t.Fatal(err)
	}
	first, err := s.ImportJob(ctx, jobs[0].ID, bundle)
	if err != nil {
		t.Fatal("真实零来源封装未通过正式事务", err)
	}
	var oldID int64
	var oldBody string
	if err = s.db.QueryRow("SELECT id,body::text FROM zhiyongli_reports WHERE run_id=$1 AND publication_status='published'", first.ID).Scan(&oldID, &oldBody); err != nil {
		t.Fatal(err)
	}
	// 调用方重启后仍由同一内容包恢复，不生成新的接入记录。
	if again, err := NewStore(s.db).ImportJob(ctx, jobs[0].ID, bundle); err != nil || again.ID != first.ID {
		t.Fatal("新规则同包接入不幂等", again, err)
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='completed' WHERE id=$1", jobs[0].ID); err != nil {
		t.Fatal(err)
	}
	recheck, err := s.StartReportRecheck(ctx, oldID, 1)
	if err != nil || recheck.RulesVersion != r.PolicyVersions.Rules {
		t.Fatal("复评改绑了已经登记的规则", err)
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", recheck.ID); err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec(`CREATE FUNCTION reject_reviewed_publication() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN IF NEW.publication_status='published' AND OLD.publication_status='draft' THEN
        RAISE EXCEPTION 'reviewed_publication_failure'; END IF; RETURN NEW; END $$;
        CREATE TRIGGER reviewed_publication_failure BEFORE UPDATE ON zhiyongli_reports
        FOR EACH ROW EXECUTE FUNCTION reject_reviewed_publication()`); err != nil {
		t.Fatal(err)
	}
	if _, err = s.ImportJob(ctx, recheck.ID, bundle); err == nil || !strings.Contains(err.Error(), "reviewed_publication_failure") {
		t.Fatal("没有观察到隔离数据库的预设发布故障", err)
	}
	var pendingRun int64
	if err = s.db.QueryRow("SELECT run_id FROM zhiyongli_reports WHERE publication_status='draft'").Scan(&pendingRun); err != nil {
		t.Fatal("事务故障后未保留原待发布修订", err)
	}
	var unchanged string
	if err = s.db.QueryRow("SELECT body::text FROM zhiyongli_reports WHERE id=$1 AND publication_status='published'", oldID).Scan(&unchanged); err != nil || unchanged != oldBody {
		t.Fatal("发布故障改动了原正式报告", err)
	}
	if _, err = s.db.Exec("DROP TRIGGER reviewed_publication_failure ON zhiyongli_reports; DROP FUNCTION reject_reviewed_publication()"); err != nil {
		t.Fatal(err)
	}
	for range 2 {
		if restored, err := NewStore(s.db).ImportJob(ctx, recheck.ID, bundle); err != nil || restored.ID != pendingRun {
			t.Fatal("恢复产生了新的Run或不能发布原修订", restored, err)
		}
	}
	var total, published, superseded int
	if err = s.db.QueryRow(`SELECT count(*),count(*) FILTER(WHERE publication_status='published'),
        count(*) FILTER(WHERE publication_status='superseded') FROM zhiyongli_reports`).Scan(&total, &published, &superseded); err != nil || total != 2 || published != 1 || superseded != 1 {
		t.Fatal("恢复或重入产生了多份正式结果", total, published, superseded, err)
	}
	t.Setenv("ZHIYONGLI_REVIEW_PLAN", "")
	if selected, err := planRuleForPeriod(r.PeriodStart); err != nil || selected != QualityProcessRule {
		t.Fatal("停止选择新规则后不能回退到原默认规则", selected, err)
	}
	if !IsProcessRule(r.PolicyVersions.Rules) {
		t.Fatal("停止选择不应使原规则或已发布报告失效")
	}
}
