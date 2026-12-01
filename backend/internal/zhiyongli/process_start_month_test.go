package zhiyongli

import (
	"testing"
	"time"
)

func TestProcessMonthCanStartAfterCrossMonthFirstWeek(t *testing.T) {
	tz := time.FixedZone("CST", 8*3600)
	week := time.Date(2026, 11, 30, 0, 0, 0, 0, tz)
	for _, test := range []struct{ input, want string }{{"", "2026-11-01"}, {"2026-11-01", "2026-11-01"}, {"2026-12-01", "2026-12-01"}, {"2027-01-01", "2027-01-01"}} {
		got, err := firstProcessMonth(ScheduleConfig{FirstMonth: test.input}, week)
		if err != nil || got.Format("2006-01-02") != test.want {
			t.Fatalf("月起点%s无效：%v", test.input, err)
		}
	}
	for _, input := range []string{"2026-10-01", "2026-12-02", "2026-2-01", "not-a-date"} {
		if _, err := firstProcessMonth(ScheduleConfig{FirstMonth: input}, week); err == nil {
			t.Fatalf("无效月起点%s被接受", input)
		}
	}
}
