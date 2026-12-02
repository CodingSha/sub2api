package zhiyongli

import (
	"context"
	_ "embed"
	"encoding/json"
	"os"
	"reflect"
	"time"
)

const ProcessWorktimeVersion = "process-worktime-20261201.1"

//go:embed process-calendar.json
var processCalendar []byte

type processCalendarFile struct {
	Version   string `json:"version"`
	Documents []struct {
		Year   int         `json:"year"`
		Rest   [][2]string `json:"rest_ranges"`
		Makeup []string    `json:"makeup_workdays"`
	} `json:"documents"`
}
type ProcessWorktime struct {
	Version     string   `json:"version"`
	CalendarSHA string   `json:"calendar_sha256"`
	Timezone    string   `json:"timezone"`
	Start       string   `json:"start_time"`
	End         string   `json:"end_time"`
	Boundary    string   `json:"boundary"`
	Dates       []string `json:"working_dates"`
	History     string   `json:"history_policy"`
}

func processCalendarRaw() ([]byte, error) {
	if p := os.Getenv("ZHIYONGLI_PROCESS_CALENDAR"); p != "" {
		return os.ReadFile(p)
	}
	return processCalendar, nil
}
func processWorking(day time.Time) (bool, error) {
	raw, err := processCalendarRaw()
	if err != nil {
		return false, err
	}
	var c processCalendarFile
	if json.Unmarshal(raw, &c) != nil || c.Version != "process-calendar-20261201.1" {
		return false, invalid("工作时段日历版本无效")
	}
	d := day.Format("2006-01-02")
	for _, doc := range c.Documents {
		if doc.Year != day.Year() {
			continue
		}
		for _, m := range doc.Makeup {
			if m == d {
				return true, nil
			}
		}
		for _, r := range doc.Rest {
			if d >= r[0] && d <= r[1] {
				return false, nil
			}
		}
		return day.Weekday() != time.Saturday && day.Weekday() != time.Sunday, nil
	}
	return false, invalid("缺少该年份的已核法定日历，禁止猜测工作日")
}
func processWorktime(start, end time.Time) (*ProcessWorktime, error) {
	raw, err := processCalendarRaw()
	if err != nil {
		return nil, err
	}
	scope := &ProcessWorktime{Version: ProcessWorktimeVersion, CalendarSHA: bytesSHA(raw), Timezone: "Asia/Shanghai", Start: "08:00:00", End: "18:00:00", Boundary: "[start,end)", History: "latest_input_first_observed_v1", Dates: []string{}}
	for d := start; d.Before(end); d = d.AddDate(0, 0, 1) {
		work, e := processWorking(d)
		if e != nil {
			return nil, e
		}
		if work {
			scope.Dates = append(scope.Dates, d.Format("2006-01-02"))
		}
	}
	return scope, nil
}
func processReady(start, end time.Time) (time.Time, error) {
	scope, err := processWorktime(start, end)
	if err != nil {
		return time.Time{}, err
	}
	if len(scope.Dates) == 0 {
		return time.Time{}, nil
	}
	last, _ := time.ParseInLocation("2006-01-02", scope.Dates[len(scope.Dates)-1], start.Location())
	ready := last.Add(23 * time.Hour)
	if start.Day() == 1 && end.Equal(start.AddDate(0, 1, 0)) && end.After(ready) {
		ready = end
	}
	return ready, nil
}
func processDeadline(end time.Time) (time.Time, error) {
	for {
		work, err := processWorking(end)
		if err != nil {
			return time.Time{}, err
		}
		if work {
			return end.Add(8 * time.Hour), nil
		}
		end = end.AddDate(0, 0, 1)
	}
}
func validateProcessWorktime(raw json.RawMessage, start, end string) error {
	var p struct {
		Scope *ProcessWorktime `json:"worktime_scope"`
	}
	if json.Unmarshal(raw, &p) != nil {
		return invalid("报告工作时段结构无效")
	}
	// 历史报告继续保留；新范围报告必须与当前已核日历逐字段一致。
	if p.Scope == nil {
		return nil
	}
	tz := time.FixedZone("CST", 8*3600)
	a, ea := time.ParseInLocation("2006-01-02", start, tz)
	b, eb := time.ParseInLocation("2006-01-02", end, tz)
	if ea != nil || eb != nil {
		return invalid("报告工作时段日期无效")
	}
	expected, err := processWorktime(a, b)
	if err != nil {
		return err
	}
	if !reflect.DeepEqual(expected, p.Scope) {
		return invalid("报告工作时段与已核法定日历不一致")
	}
	return nil
}

// 完成最后工作日增量后即可封口，不把全部正式评审留到交付日凌晨。
func (s *Store) scheduleWorktime(ctx context.Context, c ScheduleConfig, now time.Time, users []PreparationTarget) (ScheduleResult, error) {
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
			n := i + 20
			if n > len(users) {
				n = len(users)
			}
			ids := []int64{}
			for _, u := range users[i:n] {
				ids = append(ids, u.UserID)
			}
			jobs, err := s.startProcessJobsWithScope(ctx, StartJobs{UserIDs: ids, PeriodType: kind, PeriodStart: start.Format("2006-01-02"), RulesVersion: rule}, c.ActorID, now, ProcessWorktimeVersion)
			if err != nil {
				return err
			}
			result.Jobs = append(result.Jobs, jobs...)
		}
		return nil
	}
	for d := first; !d.After(now); d = d.AddDate(0, 0, 7) {
		ready, err := processReady(d, d.AddDate(0, 0, 7))
		if err != nil {
			return result, err
		}
		if ready.IsZero() {
			result.NonEvaluationWeeks = append(result.NonEvaluationWeeks, d.Format("2006-01-02"))
			continue
		}
		if !now.Before(ready) {
			if err = queue("week", d); err != nil {
				return result, err
			}
		}
	}
	month, err := firstProcessMonth(c, first)
	if err != nil {
		return result, err
	}
	for d := month; !d.After(now); d = d.AddDate(0, 1, 0) {
		ready, e := processReady(d, d.AddDate(0, 1, 0))
		if e != nil {
			return result, e
		}
		if !ready.IsZero() && !now.Before(ready) {
			if e = queue("month", d); e != nil {
				return result, e
			}
		}
	}
	prepMonth := now.Format("2006-01") + "-01"
	if prepMonth < month.Format("2006-01-02") {
		prepMonth = ""
	}
	week := now.AddDate(0, 0, -(int(now.Weekday())+6)%7).Format("2006-01-02")
	result.ProcessPreparation = &ProcessPreparation{WeekStart: week, MonthStart: prepMonth, ThroughAt: now.Format(time.RFC3339), Users: users, ScopeVersion: ProcessWorktimeVersion}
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
