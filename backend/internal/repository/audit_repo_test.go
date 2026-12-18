package repository

import (
	"context"
	"database/sql"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/Wei-Shaw/sub2api/internal/pkg/pagination"
	"github.com/Wei-Shaw/sub2api/internal/service"
	"github.com/Wei-Shaw/sub2api/migrations"
	"github.com/stretchr/testify/require"
)

func rowsColumnsForAudit() []string {
	return []string{
		"id", "request_id", "session_id", "request_count", "user_id", "user_email", "api_key_id", "api_key_name",
		"group_id", "group_name", "platform", "endpoint", "method", "model", "status_code", "request_body", "response_body",
		"request_truncated", "response_truncated", "duration_ms", "ip_address", "user_agent", "created_at", "updated_at",
	}
}

func auditTestRows(requestBody, responseBody string) *sqlmock.Rows {
	return sqlmock.NewRows(rowsColumnsForAudit()).AddRow(7, "req-7", "session-7", 1, 12, "user@example.com", nil, "", nil, "", "openai", "/v1/responses", "POST", "model", 200,
		requestBody, responseBody, false, false, 12, "", "", time.Now(), time.Now())
}

func TestAuditListBodyProjectionAndPagination(t *testing.T) {
	for _, summary := range []bool{true, false} {
		t.Run(map[bool]string{true: "摘要不读取正文", false: "保留旧调用方正文合同"}[summary], func(t *testing.T) {
			// 在SQL匹配阶段核对投影，不能只证明返回JSON中没有正文。
			matcher := sqlmock.QueryMatcherFunc(func(expected, actual string) error {
				if strings.Contains(actual, "ORDER BY l.updated_at") {
					require.Equal(t, !summary, strings.Contains(actual, "l.request_body"))
					require.Equal(t, !summary, strings.Contains(actual, "l.response_body"))
					require.Contains(t, actual, "COALESCE(l.user_email, '')")
				}
				return sqlmock.QueryMatcherRegexp.Match(expected, actual)
			})
			db, mock, err := sqlmock.New(sqlmock.QueryMatcherOption(matcher))
			require.NoError(t, err)
			defer func() { _ = db.Close() }()
			mock.ExpectQuery(regexp.QuoteMeta("SELECT COUNT(*) FROM llm_audit_logs l WHERE l.id IS NOT NULL AND l.platform = $1")).
				WithArgs("openai").WillReturnRows(sqlmock.NewRows([]string{"total"}).AddRow(40))
			request, response := "", ""
			if !summary {
				request, response = "large request", "large response"
			}
			mock.ExpectQuery(`SELECT .* FROM llm_audit_logs l .*ORDER BY l.updated_at DESC, l.id DESC LIMIT \$2 OFFSET \$3`).
				WithArgs("openai", 20, 20).WillReturnRows(auditTestRows(request, response))
			repo := NewAuditRepository(db)
			items, result, err := repo.List(context.Background(), service.LLMAuditLogFilter{
				SummaryOnly: summary, Platform: "openai", Pagination: pagination.PaginationParams{Page: 2, PageSize: 20},
			})
			require.NoError(t, err)
			require.Len(t, items, 1)
			require.Equal(t, request, items[0].RequestBody)
			require.Equal(t, response, items[0].ResponseBody)
			require.EqualValues(t, 12, *items[0].UserID)
			require.Nil(t, items[0].APIKeyID)
			require.EqualValues(t, 40, *result.Total)
			require.Equal(t, 2, result.Page)
			require.NoError(t, mock.ExpectationsWereMet())
		})
	}
}

func TestAuditGetFullRecordAndMissing(t *testing.T) {
	db, mock, err := sqlmock.New()
	require.NoError(t, err)
	defer func() { _ = db.Close() }()
	mock.ExpectQuery(`SELECT .*l.request_body, l.response_body.*WHERE l.id = \$1`).WithArgs(int64(7)).
		WillReturnRows(auditTestRows("full request", "full response"))
	mock.ExpectQuery(`SELECT .*WHERE l.id = \$1`).WithArgs(int64(404)).WillReturnError(sql.ErrNoRows)
	repo := NewAuditRepository(db)
	item, err := repo.Get(context.Background(), 7)
	require.NoError(t, err)
	require.Equal(t, "full request", item.RequestBody)
	require.Equal(t, "full response", item.ResponseBody)
	_, err = repo.Get(context.Background(), 404)
	require.ErrorIs(t, err, sql.ErrNoRows)
	require.NoError(t, mock.ExpectationsWereMet())
}

func TestAuditLightweightListDoesNotCount(t *testing.T) {
	for _, size := range []int{0, 2, 3} {
		t.Run(strconv.Itoa(size), func(t *testing.T) {
			db, mock, err := sqlmock.New()
			require.NoError(t, err)
			defer func() { _ = db.Close() }()
			rows := auditTestRows("", "")
			if size == 0 {
				rows = sqlmock.NewRows(rowsColumnsForAudit())
			} else {
				for i := 1; i < size; i++ {
					rows.AddRow(i+7, "req", "session", 1, nil, "", nil, "", nil, "", "", "/", "POST", "", 200,
						"", "", false, false, 1, "", "", time.Now(), time.Now())
				}
			}
			// 没有设置 COUNT 预期；多取一条只用于判断下一页。
			mock.ExpectQuery(`SELECT .*'' AS request_body, '' AS response_body.*LIMIT \$1 OFFSET \$2`).
				WithArgs(3, 0).WillReturnRows(rows)
			items, page, err := NewAuditRepository(db).List(context.Background(), service.LLMAuditLogFilter{
				SummaryOnly: true, SkipCount: true, Pagination: pagination.PaginationParams{Page: 1, PageSize: 2},
			})
			require.NoError(t, err)
			require.Nil(t, page.Total)
			require.Nil(t, page.Pages)
			require.Equal(t, size > 2, page.HasMore)
			require.Len(t, items, min(size, 2))
			require.NoError(t, mock.ExpectationsWereMet())
		})
	}
}

func TestAuditListingMigrationUsesConcurrentIndexes(t *testing.T) {
	name := "255_optimize_llm_audit_listing_notx.sql"
	content, err := migrations.FS.ReadFile(name)
	require.NoError(t, err)
	nonTx, err := validateMigrationExecutionMode(name, string(content))
	require.NoError(t, err)
	require.True(t, nonTx)
	require.Contains(t, string(content), "ON llm_audit_logs (updated_at DESC, id DESC)")
	require.Contains(t, string(content), "ON llm_audit_logs (platform, updated_at DESC, id DESC)")
}
