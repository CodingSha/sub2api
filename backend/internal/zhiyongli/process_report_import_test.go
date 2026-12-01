package zhiyongli

import (
	"context"
	"database/sql"
	"encoding/json"
	"regexp"
	"strings"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"
)

func TestImportProcessReportCandidatePersistsVersionedBody(t *testing.T) {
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

	store := NewStore(db)
	if _, err = store.Import(context.Background(), Bundle{SchemaVersion: 1, SourceName: "research-candidate", Reports: []Result{processCandidateResult()}}, 1); err != nil {
		t.Fatal(err)
	}
	if err = mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}

func TestResearchCandidateCannotBePublished(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()

	body, err := json.Marshal(processCandidateResult())
	if err != nil {
		t.Fatal(err)
	}
	mock.ExpectBegin()
	mock.ExpectExec(regexp.QuoteMeta("SELECT pg_advisory_xact_lock(241241)")).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectQuery(regexp.QuoteMeta("SELECT " + reportColumns + " FROM zhiyongli_reports r WHERE r.id=$1 FOR UPDATE")).WithArgs(int64(21)).WillReturnRows(
		sqlmock.NewRows([]string{"id", "user_id", "revision", "publication_status", "published_at", "created_at", "body"}).
			AddRow(21, 58, 1, "draft", nil, time.Date(2026, 11, 29, 0, 0, 0, 0, time.UTC), body),
	)
	mock.ExpectRollback()

	_, err = NewStore(db).Publish(context.Background(), 21, 1, 1)
	if err == nil || !strings.Contains(err.Error(), "研究候选") {
		t.Fatalf("研究候选发布未被拒绝：%v", err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}
