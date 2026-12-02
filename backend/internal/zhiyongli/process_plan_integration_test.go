//go:build integration

package zhiyongli

import (
	"context"
	"github.com/Wei-Shaw/sub2api/migrations"
	"testing"
)

func TestPlanScheduleImportPublicationAndIdempotency(t *testing.T) {
	registerPlanFixture(t)
	s := testStore(t)
	ctx := context.Background()
	preparePlanStore(t, s)
	rule := "plan:variable-5-fixture@1.0.0"
	t.Setenv("ZHIYONGLI_REVIEW_PLAN", rule)
	t.Setenv("ZHIYONGLI_PLAN_EFFECTIVE_WEEK", "2026-11-30")
	config := ScheduleConfig{Version: 4, Enabled: true, FirstWeek: "2026-11-30", FirstMonth: "2026-12-01", ActorID: 1}
	now := localWorktime(t, "2026-12-04T23:00:00+08:00")
	scheduled, err := s.ScheduleDue(ctx, config, now)
	if err != nil || len(scheduled.Jobs) != 2 || scheduled.Jobs[0].RulesVersion != rule || scheduled.ProcessPreparation.RulesVersions["week"] != rule {
		t.Fatal(scheduled, err)
	}
	repeated, err := s.ScheduleDue(ctx, config, now)
	if err != nil || repeated.Jobs[0].ID != scheduled.Jobs[0].ID {
		t.Fatal("方案调度不幂等", err)
	}
	job := scheduled.Jobs[0]
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", job.ID); err != nil {
		t.Fatal(err)
	}
	result, body := qualityResultFile(t, "testdata/plan-live-process.json")
	result.UserEmail = job.UserEmail
	bundle := Bundle{SchemaVersion: 1, SourceName: "synthetic-plan-local-integration", Reports: []Result{result}}
	if _, err = s.ImportJob(ctx, job.ID, bundle); err == nil {
		t.Fatal("错误来源账户不能导入")
	}
	body["source"].(map[string]any)["user_id"] = "2"
	sealFormal(t, &result, body)
	bundle.Reports = []Result{result}
	run, err := s.ImportJob(ctx, job.ID, bundle)
	if err != nil {
		t.Fatal("新方案自动导入发布失败", err)
	}
	second, err := s.ImportJob(ctx, job.ID, bundle)
	if err != nil || second.ID != run.ID {
		t.Fatal("方案导入不幂等", err)
	}
	var publication string
	if err = s.db.QueryRow("SELECT publication_status FROM zhiyongli_reports WHERE run_id=$1", run.ID).Scan(&publication); err != nil || publication != "published" {
		t.Fatal(publication, err)
	}
}

func preparePlanStore(t *testing.T, s *Store) {
	t.Helper()
	if _, err := s.db.Exec("ALTER TABLE users ADD COLUMN role text DEFAULT 'user';UPDATE users SET role='admin' WHERE id=1;INSERT INTO audit_whitelist_users VALUES(1)"); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"248_zhiyongli_daily_reports.sql", "253_zhiyongli_process_rechecks.sql", "254_zhiyongli_task_quality.sql"} {
		raw, err := migrations.FS.ReadFile(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = s.db.Exec(string(raw)); err != nil {
			t.Fatal(err)
		}
	}
}
