//go:build integration

package zhiyongli

import (
	"context"
	"encoding/json"
	"github.com/Wei-Shaw/sub2api/migrations"
	"strings"
	"testing"
)

func TestWorktimeScheduleImportPublishAndIdempotency(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	if _, e := s.db.Exec("ALTER TABLE users ADD COLUMN role text DEFAULT 'user';UPDATE users SET role='admin' WHERE id=1;INSERT INTO audit_whitelist_users VALUES(1)"); e != nil {
		t.Fatal(e)
	}
	for _, name := range []string{"248_zhiyongli_daily_reports.sql", "253_zhiyongli_process_rechecks.sql", "254_zhiyongli_task_quality.sql"} {
		raw, e := migrations.FS.ReadFile(name)
		if e != nil {
			t.Fatal(e)
		}
		if _, e = s.db.Exec(string(raw)); e != nil {
			t.Fatal(e)
		}
	}
	c := ScheduleConfig{Version: 4, Enabled: true, FirstWeek: "2026-11-30", FirstMonth: "2026-12-01", ActorID: 1}
	before, e := s.ScheduleDue(ctx, c, localWorktime(t, "2026-12-04T22:59:59+08:00"))
	if e != nil || len(before.Jobs) != 0 {
		t.Fatal(before, e)
	}
	now := localWorktime(t, "2026-12-04T23:00:00+08:00")
	result, e := s.ScheduleDue(ctx, c, now)
	if e != nil || len(result.Jobs) != 2 {
		t.Fatal(result, e)
	}
	again, e := s.ScheduleDue(ctx, c, now)
	if e != nil || again.Jobs[0].ID != result.Jobs[0].ID {
		t.Fatal("重复调度未幂等", e)
	}
	if result.ProcessPreparation.ScopeVersion != ProcessWorktimeVersion || !strings.HasPrefix(result.Jobs[0].ScopeKey, ProcessWorktimeVersion+":") {
		t.Fatal("范围身份未绑定")
	}
	j := result.Jobs[0]
	if _, e = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", j.ID); e != nil {
		t.Fatal(e)
	}
	r, body := qualityResult(t)
	r.UserEmail = j.UserEmail
	r.PeriodStart = j.PeriodStart
	r.PeriodEnd = j.PeriodEnd
	body["source"].(map[string]any)["user_id"] = "2"
	p := body["period"].(map[string]any)
	p["start"] = j.PeriodStart + "T00:00:00+08:00"
	p["end"] = j.PeriodEnd + "T00:00:00+08:00"
	sealFormal(t, &r, body)
	bundle := Bundle{SchemaVersion: 1, SourceName: "synthetic-worktime-acceptance", Reports: []Result{r}}
	if _, e = s.ImportJob(ctx, j.ID, bundle); e == nil {
		t.Fatal("新范围不能接收旧报告")
	}
	a := localWorktime(t, p["start"].(string))
	b := localWorktime(t, p["end"].(string))
	scope, e := processWorktime(a, b)
	if e != nil {
		t.Fatal(e)
	}
	// 使用JSON往返保留与真实报告一致的对象合同。
	raw, _ := json.Marshal(scope)
	var value any
	if e = json.Unmarshal(raw, &value); e != nil {
		t.Fatal(e)
	}
	p["worktime_scope"] = value
	sealFormal(t, &r, body)
	bundle.Reports = []Result{r}
	if _, e = s.ImportJob(ctx, j.ID, bundle); e != nil {
		t.Fatal("新范围报告须自动接入及发布", e)
	}
	var state, publication string
	if e = s.db.QueryRow("SELECT state FROM zhiyongli_jobs WHERE id=$1", j.ID).Scan(&state); e != nil {
		t.Fatal(e)
	}
	if e = s.db.QueryRow("SELECT publication_status FROM zhiyongli_reports WHERE user_id=$1", j.UserID).Scan(&publication); e != nil {
		t.Fatal(e)
	}
	if state != "running" || publication != "published" {
		t.Fatal(state, publication)
	}
}
