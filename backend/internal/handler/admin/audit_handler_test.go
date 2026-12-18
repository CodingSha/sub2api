package admin

import (
	"context"
	"database/sql"
	"encoding/json"
	"net/http/httptest"
	"testing"

	"github.com/Wei-Shaw/sub2api/internal/service"
	"github.com/gin-gonic/gin"
	"github.com/stretchr/testify/require"
)

type auditReadRepoStub struct {
	service.AuditRepository
	filter service.LLMAuditLogFilter
}

func (r *auditReadRepoStub) List(_ context.Context, f service.LLMAuditLogFilter) ([]service.LLMAuditLog, *service.LLMAuditPagination, error) {
	r.filter = f
	page := &service.LLMAuditPagination{Page: f.Pagination.Page, PageSize: f.Pagination.PageSize, HasMore: true}
	if !f.SkipCount {
		total, pages := int64(40), 2
		page.Total, page.Pages = &total, &pages
	}
	return []service.LLMAuditLog{}, page, nil
}

func (r *auditReadRepoStub) Count(_ context.Context, f service.LLMAuditLogFilter) (int64, error) {
	r.filter = f
	return 40, nil
}

func (r *auditReadRepoStub) Get(context.Context, int64) (*service.LLMAuditLog, error) {
	return nil, sql.ErrNoRows
}

func TestAuditReadHandlers(t *testing.T) {
	gin.SetMode(gin.TestMode)
	repo := &auditReadRepoStub{}
	h := NewAuditHandler(service.NewAuditService(repo))
	router := gin.New()
	router.GET("/audit", h.List)
	router.GET("/audit/count", h.Count)
	router.GET("/audit/:id", h.Get)
	for _, tc := range []struct {
		url    string
		status int
		check  func(t *testing.T, data map[string]any)
	}{
		{"/audit", 200, func(t *testing.T, d map[string]any) {
			require.EqualValues(t, 40, d["total"])
			require.EqualValues(t, 2, d["pages"])
			require.False(t, repo.filter.SummaryOnly)
		}},
		{"/audit?summary_only=true&skip_count=true&platform=openai&page_size=1000", 200, func(t *testing.T, d map[string]any) {
			require.Nil(t, d["total"])
			require.Nil(t, d["pages"])
			require.Equal(t, true, d["has_more"])
			require.True(t, repo.filter.SummaryOnly)
			require.True(t, repo.filter.SkipCount)
			require.Equal(t, 100, repo.filter.Pagination.PageSize)
		}},
		{"/audit/count?model=model&search=user&platform=anthropic", 200, func(t *testing.T, d map[string]any) {
			require.EqualValues(t, 40, d["total"])
			require.Equal(t, "model", repo.filter.Model)
			require.Equal(t, "user", repo.filter.Search)
			require.Equal(t, "anthropic", repo.filter.Platform)
		}},
		{"/audit?from=invalid", 400, nil},
		{"/audit/count?to=invalid", 400, nil},
		{"/audit/invalid", 400, nil},
		{"/audit/0", 400, nil},
		{"/audit/404", 404, nil},
	} {
		t.Run(tc.url, func(t *testing.T) {
			w := httptest.NewRecorder()
			router.ServeHTTP(w, httptest.NewRequest("GET", tc.url, nil))
			require.Equal(t, tc.status, w.Code, w.Body.String())
			if tc.check != nil {
				var body struct{ Data map[string]any }
				require.NoError(t, json.Unmarshal(w.Body.Bytes(), &body))
				tc.check(t, body.Data)
			}
		})
	}
}
