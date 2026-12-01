package zhiyongli

import (
	"context"
	"encoding/json"
	"github.com/DATA-DOG/go-sqlmock"
	"testing"
	"time"
)

func localWorktime(t *testing.T, s string) time.Time {
	t.Helper()
	v, e := time.Parse(time.RFC3339, s)
	if e != nil {
		t.Fatal(e)
	}
	return v
}
func TestProcessWorktimeCalendar(t *testing.T) {
	a := localWorktime(t, "2026-10-05T00:00:00+08:00")
	b := a.AddDate(0, 0, 7)
	s, e := processWorktime(a, b)
	if e != nil || len(s.Dates) != 3 || s.Dates[0] != "2026-10-08" || s.Dates[2] != "2026-10-10" {
		t.Fatal(s, e)
	}
	ready, e := processReady(a, b)
	if e != nil || ready.Format(time.RFC3339) != "2026-10-10T23:00:00+08:00" {
		t.Fatal(ready, e)
	}
	due, e := processDeadline(a)
	if e != nil || due.Format(time.RFC3339) != "2026-10-08T08:00:00+08:00" {
		t.Fatal(due, e)
	}
	a = localWorktime(t, "2026-02-16T00:00:00+08:00")
	ready, e = processReady(a, a.AddDate(0, 0, 7))
	if e != nil || !ready.IsZero() {
		t.Fatal(ready, e)
	}
	if _, e = processDeadline(localWorktime(t, "2028-01-01T00:00:00+08:00")); e == nil {
		t.Fatal("不能猜测缺失年份")
	}
}
func TestProcessWorktimeScopeTamper(t *testing.T) {
	a := localWorktime(t, "2026-11-30T00:00:00+08:00")
	s, e := processWorktime(a, a.AddDate(0, 0, 7))
	if e != nil {
		t.Fatal(e)
	}
	for _, bad := range []bool{false, true} {
		if bad {
			s.Start = "00:00:00"
		}
		raw, _ := json.Marshal(map[string]any{"worktime_scope": s})
		e = validateProcessWorktime(raw, "2026-11-30", "2026-12-07")
		if (e != nil) != bad {
			t.Fatal("范围合同核验", e)
		}
	}
}
func TestWorktimeScheduleSkipsEmptyWeekAndKeepsScopeVersion(t *testing.T) {
	db, m, e := sqlmock.New()
	if e != nil {
		t.Fatal(e)
	}
	defer db.Close()
	s := &Store{db: db}
	now := localWorktime(t, "2026-02-20T23:00:00+08:00")
	r, e := s.scheduleWorktime(context.Background(), ScheduleConfig{FirstWeek: "2026-02-16", FirstMonth: "2026-03-01"}, now, nil)
	if e != nil || len(r.Jobs) != 0 || len(r.NonEvaluationWeeks) != 1 || r.ProcessPreparation.ScopeVersion != ProcessWorktimeVersion {
		t.Fatal(r, e)
	}
	if e = m.ExpectationsWereMet(); e != nil {
		t.Fatal(e)
	}
}

func TestProcessWorktimeCrossYear(t *testing.T) {
	a := localWorktime(t, "2026-12-28T00:00:00+08:00")
	scope, e := processWorktime(a, a.AddDate(0, 0, 7))
	if e != nil || len(scope.Dates) != 4 || scope.Dates[3] != "2026-12-31" {
		t.Fatal(scope, e)
	}
	due, e := processDeadline(localWorktime(t, "2027-01-01T00:00:00+08:00"))
	if e != nil || due.Format(time.RFC3339) != "2027-01-04T08:00:00+08:00" {
		t.Fatal(due, e)
	}
	work, e := processWorking(localWorktime(t, "2027-02-14T00:00:00+08:00"))
	if e != nil || !work {
		t.Fatal(work, e)
	}
}
