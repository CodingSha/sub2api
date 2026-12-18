package admin

import (
	"strconv"
	"strings"
	"time"

	"github.com/Wei-Shaw/sub2api/internal/pkg/pagination"
	"github.com/Wei-Shaw/sub2api/internal/pkg/response"
	"github.com/Wei-Shaw/sub2api/internal/server/middleware"
	"github.com/Wei-Shaw/sub2api/internal/service"
	"github.com/gin-gonic/gin"
)

type AuditHandler struct {
	service *service.AuditService
}

type addAuditWhitelistRequest struct {
	UserID int64 `json:"user_id" binding:"required,gt=0"`
}

func NewAuditHandler(svc *service.AuditService) *AuditHandler {
	return &AuditHandler{service: svc}
}

func (h *AuditHandler) List(c *gin.Context) {
	filter, ok := parseAuditFilter(c)
	if !ok {
		return
	}
	items, pageResult, err := h.service.List(c.Request.Context(), filter)
	if err != nil {
		response.ErrorFrom(c, err)
		return
	}
	response.Success(c, gin.H{
		"items": items, "total": pageResult.Total, "page": pageResult.Page,
		"page_size": pageResult.PageSize, "pages": pageResult.Pages, "has_more": pageResult.HasMore,
	})
}

func (h *AuditHandler) Count(c *gin.Context) {
	filter, ok := parseAuditFilter(c)
	if !ok {
		return
	}
	total, err := h.service.Count(c.Request.Context(), filter)
	if err != nil {
		response.ErrorFrom(c, err)
		return
	}
	response.Success(c, gin.H{"total": total})
}

func parseAuditFilter(c *gin.Context) (service.LLMAuditLogFilter, bool) {
	page, pageSize := response.ParsePagination(c)
	filter := service.LLMAuditLogFilter{
		Pagination: pagination.PaginationParams{
			Page:      page,
			PageSize:  pageSize,
			SortOrder: pagination.SortOrderDesc,
		},
		Search:      c.Query("search"),
		Platform:    c.Query("platform"),
		Model:       c.Query("model"),
		Endpoint:    c.Query("endpoint"),
		SummaryOnly: strings.EqualFold(strings.TrimSpace(c.Query("summary_only")), "true"),
		SkipCount:   strings.EqualFold(strings.TrimSpace(c.Query("skip_count")), "true"),
	}
	if raw := strings.TrimSpace(c.Query("from")); raw != "" {
		t, err := time.Parse(time.RFC3339, raw)
		if err != nil {
			response.BadRequest(c, "Invalid from")
			return filter, false
		}
		filter.From = &t
	}
	if raw := strings.TrimSpace(c.Query("to")); raw != "" {
		t, err := time.Parse(time.RFC3339, raw)
		if err != nil {
			response.BadRequest(c, "Invalid to")
			return filter, false
		}
		filter.To = &t
	}
	return filter, true
}

func (h *AuditHandler) Get(c *gin.Context) {
	id, err := strconv.ParseInt(strings.TrimSpace(c.Param("id")), 10, 64)
	if err != nil || id <= 0 {
		response.BadRequest(c, "Invalid audit log ID")
		return
	}
	item, err := h.service.Get(c.Request.Context(), id)
	if err != nil {
		response.ErrorFrom(c, err)
		return
	}
	response.Success(c, item)
}

func (h *AuditHandler) ListWhitelist(c *gin.Context) {
	items, err := h.service.ListWhitelist(c.Request.Context())
	if err != nil {
		response.ErrorFrom(c, err)
		return
	}
	response.Success(c, items)
}

func (h *AuditHandler) AddWhitelist(c *gin.Context) {
	var req addAuditWhitelistRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		response.BadRequest(c, "Invalid request: "+err.Error())
		return
	}
	var createdBy *int64
	if subject, ok := middleware.GetAuthSubjectFromContext(c); ok && subject.UserID > 0 {
		createdBy = &subject.UserID
	}
	item, err := h.service.AddWhitelist(c.Request.Context(), req.UserID, createdBy)
	if err != nil {
		response.ErrorFrom(c, err)
		return
	}
	response.Success(c, item)
}

func (h *AuditHandler) RemoveWhitelist(c *gin.Context) {
	userID, err := strconv.ParseInt(strings.TrimSpace(c.Param("user_id")), 10, 64)
	if err != nil || userID <= 0 {
		response.BadRequest(c, "Invalid user ID")
		return
	}
	if err := h.service.RemoveWhitelist(c.Request.Context(), userID); err != nil {
		response.ErrorFrom(c, err)
		return
	}
	response.Success(c, gin.H{"user_id": userID})
}
