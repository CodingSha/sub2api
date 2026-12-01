package zhiyongli

import (
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"time"
)

const WorkdayScopeVersion = "workday-scope-20261109.1"

//go:embed workday-registry.json
var defaultWorkdayRegistry []byte

type WorkdayScope struct {
	Version         string   `json:"version"`
	RegistrySHA     string   `json:"registry_sha256"`
	CalendarSHA     string   `json:"calendar_sha256"`
	PeriodStart     string   `json:"period_start"`
	PeriodEnd       string   `json:"period_end"`
	WorkingDates    []string `json:"working_dates"`
	EvaluationDates []string `json:"evaluation_dates,omitempty"`
	ObservedUntil   string   `json:"observed_until"`
	FreezeAt        string   `json:"freeze_at"`
	CandidateDueAt  *string  `json:"candidate_due_at"`
}
type workdayPlan struct {
	CalendarSHA     string          `json:"calendar_sha256"`
	WorkingDates    []string        `json:"working_dates"`
	FreezeAt        *string         `json:"freeze_at"`
	CandidateDueAt  *string         `json:"candidate_due_at"`
	EvaluationDates json.RawMessage `json:"evaluation_dates,omitempty"`
}
type workdayRegistry struct {
	Version     string                 `json:"version"`
	CalendarSHA string                 `json:"calendar_sha256"`
	Weeks       map[string]workdayPlan `json:"weeks"`
}

func bytesSHA(b []byte) string { h := sha256.Sum256(b); return hex.EncodeToString(h[:]) }

func loadWorkdayRegistry(expected string) (workdayRegistry, string, error) {
	raw := defaultWorkdayRegistry
	if path := os.Getenv("ZHIYONGLI_WORKDAY_REGISTRY"); path != "" {
		var err error
		raw, err = os.ReadFile(path)
		if err != nil {
			return workdayRegistry{}, "", invalid("无法读取已配置工作日范围登记")
		}
	}
	if expected != "" && bytesSHA(raw) != expected {
		if !hashValid(expected) {
			return workdayRegistry{}, "", invalid("日历范围签名无效")
		}
		if bytesSHA(defaultWorkdayRegistry) == expected {
			raw = defaultWorkdayRegistry
		} else {
			dir := os.Getenv("ZHIYONGLI_WORKDAY_REGISTRY_ARCHIVE")
			if dir == "" {
				return workdayRegistry{}, "", invalid("冻结日历范围未在受信登记或归档中")
			}
			var err error
			raw, err = os.ReadFile(filepath.Join(dir, expected+".json"))
			if err != nil || bytesSHA(raw) != expected {
				return workdayRegistry{}, "", invalid("归档日历范围缺失或签名损坏")
			}
		}
	}
	var r workdayRegistry
	if json.Unmarshal(raw, &r) != nil || r.Version != "workday-registry-20261109.1" || !hashValid(r.CalendarSHA) {
		return r, "", invalid("日历范围登记版本或来源签名无效")
	}
	return r, bytesSHA(raw), nil
}

func workdayWindow(start, end, expected string) (*WorkdayScope, error) {
	r, sha, err := loadWorkdayRegistry(expected)
	if err != nil {
		return nil, err
	}
	tz := time.FixedZone("CST", 8*3600)
	a, err := time.ParseInLocation("2006-01-02", start, tz)
	if err != nil {
		return nil, invalid("工作日范围开始日期无效")
	}
	b, err := time.ParseInLocation("2006-01-02", end, tz)
	if err != nil || !a.Before(b) {
		return nil, invalid("工作日范围起止无效")
	}
	s := &WorkdayScope{Version: WorkdayScopeVersion, RegistrySHA: sha, CalendarSHA: r.CalendarSHA,
		PeriodStart: start, PeriodEnd: end, WorkingDates: []string{}}
	var freeze, due time.Time
	for cursor := a.AddDate(0, 0, -(int(a.Weekday())+6)%7); cursor.Before(b); cursor = cursor.AddDate(0, 0, 7) {
		p, ok := r.Weeks[cursor.Format("2006-01-02")]
		if !ok || p.CalendarSHA != r.CalendarSHA {
			return nil, invalid("评价范围缺少已核年份或跨年日历计划")
		}
		for _, d := range p.WorkingDates {
			if d >= start && d < end {
				s.WorkingDates = append(s.WorkingDates, d)
			}
		}
		if p.EvaluationDates != nil {
			var selected []string
			if json.Unmarshal(p.EvaluationDates, &selected) != nil || len(selected) == 0 ||
				b.Sub(a) != 7*24*time.Hour || !a.Equal(cursor) || len(selected) >= len(p.WorkingDates) {
				return nil, invalid("局部评估须为受信登记的单周工作日真子集，不用于月评")
			}
			for i, d := range selected {
				found := false
				for _, day := range p.WorkingDates {
					if d == day {
						found = true
						break
					}
				}
				if !found || i > 0 && selected[i-1] >= d {
					return nil, invalid("局部评估日期须为有序且不重复的工作日子集")
				}
			}
			s.EvaluationDates = selected
		}
		f := cursor.AddDate(0, 0, 7).Add(2 * time.Hour)
		if p.FreezeAt != nil {
			f, err = time.Parse(time.RFC3339, *p.FreezeAt)
			if err != nil {
				return nil, invalid("日历封口时刻无效")
			}
		}
		if f.After(freeze) {
			freeze = f
		}
		if p.CandidateDueAt != nil {
			d, e := time.Parse(time.RFC3339, *p.CandidateDueAt)
			if e != nil {
				return nil, invalid("日历候选截止时刻无效")
			}
			if d.After(due) {
				due = d
			}
		}
	}
	cutoff := b
	if len(s.WorkingDates) > 0 {
		last, e := time.ParseInLocation("2006-01-02", s.WorkingDates[len(s.WorkingDates)-1], tz)
		if e != nil {
			return nil, invalid("工作日期无效")
		}
		cutoff = last.AddDate(0, 0, 1)
	}
	isMonth := a.Day() == 1 && b.Equal(a.AddDate(0, 1, 0))
	if isMonth {
		// 月范围只封口到自然月结束，不把月末所在周的次月封口带入本月。
		freeze = b.Add(2 * time.Hour)
	}
	// 月评在自然月封口后，交付截止固定为次月第一个工作日08:00。
	if isMonth {
		found := false
		for cursor := b; cursor.Before(b.AddDate(0, 0, 31)); cursor = cursor.AddDate(0, 0, 1) {
			weekStart := cursor.AddDate(0, 0, -(int(cursor.Weekday())+6)%7)
			plan, ok := r.Weeks[weekStart.Format("2006-01-02")]
			if !ok {
				continue
			}
			for _, working := range plan.WorkingDates {
				if working == cursor.Format("2006-01-02") {
					due = time.Date(cursor.Year(), cursor.Month(), cursor.Day(), 8, 0, 0, 0, tz)
					found = true
					break
				}
			}
			if found {
				break
			}
		}
		if !found {
			return nil, invalid("月评缺少次月首个工作日截止时刻")
		}
	}
	s.ObservedUntil, s.FreezeAt = cutoff.Format(time.RFC3339), freeze.Format(time.RFC3339)
	if !due.IsZero() {
		text := due.Format(time.RFC3339)
		s.CandidateDueAt = &text
	}
	return s, nil
}

func (s *WorkdayScope) validate(start, end string) error {
	if s != nil && s.Version == DailyReviewVersion {
		want, err := dailyWindow(start)
		if err != nil {
			return err
		}
		if s.PeriodEnd != end || !reflect.DeepEqual(s, want) {
			return invalid("日评范围与每日固定窗口不一致")
		}
		return nil
	}
	if s == nil || s.Version != WorkdayScopeVersion || s.PeriodStart != start || s.PeriodEnd != end {
		return invalid("缺少当前工作日范围合同")
	}
	want, err := workdayWindow(start, end, s.RegistrySHA)
	if err != nil {
		return err
	}
	if !reflect.DeepEqual(s, want) {
		return invalid("计分范围与冻结工作日历不一致")
	}
	return nil
}

func (s *WorkdayScope) contains(t time.Time) bool {
	if s.Version == DailyReviewVersion {
		start, _ := time.Parse(time.RFC3339, s.PeriodStart+"T08:00:00+08:00")
		end, _ := time.Parse(time.RFC3339, s.ObservedUntil)
		return !t.Before(start) && t.Before(end)
	}
	d := t.In(time.FixedZone("CST", 8*3600)).Format("2006-01-02")
	dates := s.WorkingDates
	if s.EvaluationDates != nil {
		dates = s.EvaluationDates
	}
	for _, day := range dates {
		if day == d {
			return true
		}
	}
	return false
}
