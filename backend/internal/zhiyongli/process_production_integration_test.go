//go:build integration

package zhiyongli

import (
	"bytes"
	"context"
	"encoding/json"
	"github.com/Wei-Shaw/sub2api/migrations"
	"testing"
	"time"
)

func TestProcessScheduleFullPeriodAndRoster(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	tz := time.FixedZone("CST", 8*3600)
	if _, err := s.db.Exec("ALTER TABLE users ADD COLUMN role text DEFAULT 'user';UPDATE users SET role='admin' WHERE id=1;INSERT INTO audit_whitelist_users VALUES(1)"); err != nil {
		t.Fatal(err)
	}
	config := ScheduleConfig{Version: 3, Enabled: true, FirstWeek: "2026-11-23", ActorID: 1}
	before, err := s.ScheduleDue(ctx, config, time.Date(2026, 11, 29, 23, 59, 59, 0, tz))
	if err != nil || len(before.Jobs) != 0 {
		t.Fatal("周日封口前不能出整周报告", err)
	}
	monday, err := s.ScheduleDue(ctx, config, time.Date(2026, 11, 30, 0, 0, 0, 0, tz))
	if err != nil || len(monday.Jobs) != 2 {
		t.Fatal("周一零点应包含全部人员", len(monday.Jobs), err)
	}
	closed, err := s.ScheduleDue(ctx, config, time.Date(2026, 12, 1, 0, 0, 0, 0, tz))
	if err != nil || len(closed.Jobs) != 4 {
		t.Fatal("周/月应各包含全部人员", len(closed.Jobs), err)
	}
	again, err := s.ScheduleDue(ctx, config, time.Date(2026, 12, 1, 1, 0, 0, 0, tz))
	if err != nil || len(again.Jobs) != 4 {
		t.Fatal(err)
	}
	for i, j := range closed.Jobs {
		if j.RulesVersion != QualityProcessRule || j.WorkdayScope != nil || j.ID != again.Jobs[i].ID {
			t.Fatal("任务规则或幂等不符")
		}
	}
}

func TestProcessRecheckPublishesNewRevisionOnce(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	raw, err := migrations.FS.ReadFile("253_zhiyongli_process_rechecks.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec(string(raw)); err != nil {
		t.Fatal(err)
	}
	raw, err = migrations.FS.ReadFile("254_zhiyongli_task_quality.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec(string(raw)); err != nil {
		t.Fatal(err)
	}
	r, _ := formalResult(t, 80, false)
	jobs, err := s.StartJobs(ctx, StartJobs{UserIDs: []int64{2}, PeriodType: r.PeriodType, PeriodStart: r.PeriodStart, RulesVersion: FormalProcessRule}, 1)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", jobs[0].ID); err != nil {
		t.Fatal(err)
	}
	bundle := Bundle{SchemaVersion: 1, SourceName: "formal-transaction-fixture", Reports: []Result{r}}
	initial, err := s.ImportJob(ctx, jobs[0].ID, bundle)
	if err != nil {
		t.Fatal(err)
	}
	var firstID int64
	if err = s.db.QueryRow("SELECT id FROM zhiyongli_reports WHERE run_id=$1", initial.ID).Scan(&firstID); err != nil {
		t.Fatal(err)
	}
	s.db.Exec("UPDATE zhiyongli_jobs SET state='completed' WHERE id=$1", jobs[0].ID)
	recheck, err := s.StartReportRecheck(ctx, firstID, 1)
	if err != nil {
		t.Fatal(err)
	}
	same, err := s.StartReportRecheck(ctx, firstID, 1)
	if err != nil || same.ID != recheck.ID {
		t.Fatal("重复触发复评产生了不同任务", err)
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", recheck.ID); err != nil {
		t.Fatal(err)
	}
	current, _ := qualityResult(t)
	current.UserEmail = r.UserEmail
	// 复评采用当前规则，原报告继续按自己的历史规则保存。
	current.PeriodStart = r.PeriodStart
	current.PeriodEnd = r.PeriodEnd
	var b map[string]any
	decoder := json.NewDecoder(bytes.NewReader(current.ProcessReport))
	decoder.UseNumber()
	decoder.Decode(&b)
	b["period"].(map[string]any)["start"] = r.PeriodStart + "T00:00:00+08:00"
	b["period"].(map[string]any)["end"] = r.PeriodEnd + "T00:00:00+08:00"
	sealFormal(t, &current, b)
	bundle.Reports = []Result{current}
	revised, err := s.ImportJob(ctx, recheck.ID, bundle)
	if err != nil {
		t.Fatal(err)
	}
	repeated, err := s.ImportJob(ctx, recheck.ID, bundle)
	if err != nil || revised.ID != repeated.ID || revised.ID == initial.ID {
		t.Fatal("复评Run绑定或响应恢复不符", err)
	}
	var published, old, latest int
	if err = s.db.QueryRow(`SELECT count(*) FILTER(WHERE publication_status='published'),count(*) FILTER(WHERE publication_status='superseded'),max(revision) FROM zhiyongli_reports WHERE user_id=2`).Scan(&published, &old, &latest); err != nil || published != 1 || old != 1 || latest != 2 {
		t.Fatal("新修订发布未保留唯一当前版和历史", published, old, latest, err)
	}
	if _, err = s.StartReportRecheck(ctx, firstID, 1); err == nil {
		t.Fatal("过期报告仍可发起复评")
	}
}
