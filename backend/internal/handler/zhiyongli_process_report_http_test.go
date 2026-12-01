package handler

import (
	"bytes"
	"database/sql"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/Wei-Shaw/sub2api/internal/server/middleware"
	"github.com/Wei-Shaw/sub2api/internal/zhiyongli"
	"github.com/gin-gonic/gin"
)

func httpProcessBundle() zhiyongli.Bundle {
	raw := json.RawMessage(`{"version":"zhiyongli-process-report-20261128.2","status":"research_candidate","model":"deepseek-v4.1-flash-local","period":{"start":"2026-09-07","end":"2026-09-14","scope_kind":"study_batch","timestamp_basis":"audit_capture"},"summary":"保留分维评价。","calculation":{"status":"observation_only","exact":null,"score":null,"rating":null,"dimensions":[{"code":"P"},{"code":"M"},{"code":"J"},{"code":"E"}]},"rule":{},"items":[{"item_code":"P1"}],"tasks":[{"id":"t1"}],"citations":{},"coverage":{},"source":{},"sha256":"` + strings.Repeat("b", 64) + `"}`)
	return zhiyongli.Bundle{SchemaVersion: 1, SourceName: "research-candidate", Reports: []zhiyongli.Result{{
		UserEmail: "person@example.test", PeriodType: "week", PeriodStart: "2026-09-07", PeriodEnd: "2026-09-14", SourceDigest: strings.Repeat("a", 64), ProcessReport: raw,
	}}}
}

func TestProcessReportImportHTTPContract(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	mock.ExpectBegin()
	mock.ExpectExec(regexp.QuoteMeta("SELECT pg_advisory_xact_lock(241241)")).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectQuery(regexp.QuoteMeta("SELECT id,digest,source_name,report_count,created_at FROM zhiyongli_runs WHERE digest=$1")).WithArgs(sqlmock.AnyArg()).WillReturnError(sql.ErrNoRows)
	mock.ExpectQuery(regexp.QuoteMeta("INSERT INTO zhiyongli_runs(digest,source_name,report_count,created_by) VALUES($1,$2,$3,$4) RETURNING id,digest,source_name,report_count,created_at")).WithArgs(sqlmock.AnyArg(), "research-candidate", 1, int64(1)).WillReturnRows(sqlmock.NewRows([]string{"id", "digest", "source_name", "report_count", "created_at"}).AddRow(11, "a", "research-candidate", 1, time.Date(2026, 11, 28, 0, 0, 0, 0, time.UTC)))
	mock.ExpectQuery(regexp.QuoteMeta("SELECT id FROM users WHERE email=$1 AND deleted_at IS NULL")).WithArgs("person@example.test").WillReturnRows(sqlmock.NewRows([]string{"id"}).AddRow(58))
	mock.ExpectExec(regexp.QuoteMeta("UPDATE zhiyongli_reports SET publication_status='superseded' WHERE user_id=$1 AND period_type=$2 AND period_start=$3::date AND publication_status='draft'")).WithArgs(int64(58), "week", "2026-09-07").WillReturnResult(sqlmock.NewResult(0, 0))
	mock.ExpectQuery(regexp.QuoteMeta("INSERT INTO zhiyongli_reports(run_id,user_id,period_type,period_start,period_end,revision,body)")).WithArgs(int64(11), int64(58), "week", "2026-09-07", "2026-09-14", sqlmock.AnyArg()).WillReturnRows(sqlmock.NewRows([]string{"id"}).AddRow(21))
	mock.ExpectCommit()

	gin.SetMode(gin.TestMode)
	router := gin.New()
	h := NewZhiyongliHandler(db)
	router.POST("/api/v1/admin/zhiyongli/imports", func(c *gin.Context) {
		c.Set(string(middleware.ContextKeyUser), middleware.AuthSubject{UserID: 1})
		h.Import(c)
	})
	payload, err := json.Marshal(httpProcessBundle())
	if err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest(http.MethodPost, "/api/v1/admin/zhiyongli/imports", bytes.NewReader(payload))
	req.Header.Set("Content-Type", "application/json")
	res := httptest.NewRecorder()
	router.ServeHTTP(res, req)
	if res.Code != http.StatusOK || !strings.Contains(res.Body.String(), "report_count") {
		t.Fatalf("导入HTTP合同失败：status=%d body=%s", res.Code, res.Body.String())
	}
	if err = mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}
