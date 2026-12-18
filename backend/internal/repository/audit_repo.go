package repository

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/Wei-Shaw/sub2api/internal/service"
)

type auditRepository struct {
	db *sql.DB
}

func NewAuditRepository(db *sql.DB) service.AuditRepository {
	return &auditRepository{db: db}
}

func (r *auditRepository) Create(ctx context.Context, log *service.LLMAuditLog) error {
	if r == nil || r.db == nil || log == nil {
		return nil
	}
	var userID any
	if log.UserID != nil {
		userID = *log.UserID
	}
	var apiKeyID any
	if log.APIKeyID != nil {
		apiKeyID = *log.APIKeyID
	}
	var groupID any
	if log.GroupID != nil {
		groupID = *log.GroupID
	}
	sessionID := strings.TrimSpace(log.SessionID)
	sessionScope := auditSessionScope(log, sessionID)
	requestBody := log.RequestBody
	responseBody := log.ResponseBody
	if sessionID != "" {
		requestTurns, requestErr := json.Marshal([]auditSessionContent{auditRequestContentFromLog(log)})
		responseTurns, responseErr := json.Marshal([]auditSessionContent{auditResponseContentFromLog(log)})
		if requestErr == nil && responseErr == nil {
			requestBody = string(requestTurns)
			responseBody = string(responseTurns)
		}
	}
	return r.db.QueryRowContext(ctx, `
INSERT INTO llm_audit_logs (
    request_id, session_id, session_scope, request_count, user_id, user_email, api_key_id, api_key_name, group_id, group_name,
    platform, endpoint, method, model, status_code, request_body, response_body,
    request_truncated, response_truncated, duration_ms, ip_address, user_agent
) VALUES (
    $1, $2, $3, 1, $4, $5, $6, $7, $8, $9,
    $10, $11, $12, $13, $14, $15, $16,
    $17, $18, $19, $20, $21
)
ON CONFLICT (session_scope)
WHERE session_scope <> ''
DO UPDATE SET
    request_id = EXCLUDED.request_id,
    request_count = llm_audit_logs.request_count + 1,
    user_email = EXCLUDED.user_email,
    api_key_name = EXCLUDED.api_key_name,
    group_name = EXCLUDED.group_name,
    platform = EXCLUDED.platform,
    endpoint = EXCLUDED.endpoint,
    method = EXCLUDED.method,
    model = EXCLUDED.model,
    status_code = EXCLUDED.status_code,
    request_body = append_audit_turns(llm_audit_logs.request_body, EXCLUDED.request_body),
    response_body = append_audit_turns(llm_audit_logs.response_body, EXCLUDED.response_body),
    request_truncated = llm_audit_logs.request_truncated OR EXCLUDED.request_truncated,
    response_truncated = llm_audit_logs.response_truncated OR EXCLUDED.response_truncated,
    duration_ms = llm_audit_logs.duration_ms + EXCLUDED.duration_ms,
    ip_address = EXCLUDED.ip_address,
    user_agent = EXCLUDED.user_agent,
    updated_at = NOW()
RETURNING id, request_count, created_at, updated_at`,
		log.RequestID, sessionID, sessionScope, userID, log.UserEmail, apiKeyID, log.APIKeyName, groupID, log.GroupName,
		log.Platform, log.Endpoint, log.Method, log.Model, log.StatusCode, requestBody, responseBody,
		log.RequestTruncated, log.ResponseTruncated, log.DurationMS, log.IPAddress, log.UserAgent,
	).Scan(&log.ID, &log.RequestCount, &log.CreatedAt, &log.UpdatedAt)
}

func auditSessionScope(log *service.LLMAuditLog, sessionID string) string {
	sessionID = strings.TrimSpace(sessionID)
	if log == nil || sessionID == "" {
		return ""
	}
	apiKeyID := int64(0)
	if log.APIKeyID != nil {
		apiKeyID = *log.APIKeyID
	}
	userID := int64(0)
	if log.UserID != nil {
		userID = *log.UserID
	}
	groupID := int64(0)
	if log.GroupID != nil {
		groupID = *log.GroupID
	}
	return fmt.Sprintf("api:%d|user:%d|group:%d|session:%s", apiKeyID, userID, groupID, sessionID)
}

func (r *auditRepository) Get(ctx context.Context, id int64) (*service.LLMAuditLog, error) {
	var item service.LLMAuditLog
	var userID, apiKeyID, groupID sql.NullInt64
	row := r.db.QueryRowContext(ctx, `
SELECT
    l.id, l.request_id, COALESCE(l.session_id, ''), l.request_count, l.user_id, COALESCE(l.user_email, ''), l.api_key_id, COALESCE(l.api_key_name, ''),
    l.group_id, COALESCE(l.group_name, ''), COALESCE(l.platform, ''), l.endpoint, l.method, COALESCE(l.model, ''),
    l.status_code, l.request_body, l.response_body, l.request_truncated,
    l.response_truncated, l.duration_ms, COALESCE(l.ip_address, ''), COALESCE(l.user_agent, ''), l.created_at, l.updated_at
FROM llm_audit_logs l
WHERE l.id = $1`, id)
	if err := scanAuditLog(row, &item, &userID, &apiKeyID, &groupID); err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return nil, sql.ErrNoRows
		}
		return nil, fmt.Errorf("get audit log: %w", err)
	}
	setAuditLogNullableIDs(&item, userID, apiKeyID, groupID)
	return &item, nil
}

func (r *auditRepository) Count(ctx context.Context, filter service.LLMAuditLogFilter) (int64, error) {
	where, args := buildAuditWhere(filter)
	var total int64
	err := r.db.QueryRowContext(ctx, "SELECT COUNT(*) FROM llm_audit_logs l WHERE "+strings.Join(where, " AND "), args...).Scan(&total)
	if err != nil {
		return 0, fmt.Errorf("count audit logs: %w", err)
	}
	return total, nil
}

func (r *auditRepository) List(ctx context.Context, filter service.LLMAuditLogFilter) ([]service.LLMAuditLog, *service.LLMAuditPagination, error) {
	where, args := buildAuditWhere(filter)
	whereSQL := "WHERE " + strings.Join(where, " AND ")

	params := filter.Pagination
	result := &service.LLMAuditPagination{Page: params.Page, PageSize: params.PageSize}
	limit := params.Limit()
	if filter.SkipCount {
		// 多取一条判断是否还有下一页，不等待百万行的精确统计。
		limit++
	} else {
		total, err := r.Count(ctx, filter)
		if err != nil {
			return nil, nil, err
		}
		page := paginationResultFromTotal(total, params)
		result.Total, result.Pages = &total, &page.Pages
		result.HasMore = params.Page < page.Pages
	}

	bodyColumns := "l.request_body, l.response_body"
	if filter.SummaryOnly {
		bodyColumns = "'' AS request_body, '' AS response_body"
	}

	queryArgs := append([]any{}, args...)
	queryArgs = append(queryArgs, limit, params.Offset())
	rows, err := r.db.QueryContext(ctx, `
SELECT
    l.id, l.request_id, COALESCE(l.session_id, ''), l.request_count, l.user_id, COALESCE(l.user_email, ''), l.api_key_id, COALESCE(l.api_key_name, ''),
    l.group_id, COALESCE(l.group_name, ''), COALESCE(l.platform, ''), l.endpoint, l.method, COALESCE(l.model, ''),
    l.status_code, `+bodyColumns+`, l.request_truncated,
    l.response_truncated, l.duration_ms, COALESCE(l.ip_address, ''), COALESCE(l.user_agent, ''), l.created_at, l.updated_at
FROM llm_audit_logs l `+whereSQL+`
ORDER BY l.updated_at DESC, l.id DESC
LIMIT $`+fmt.Sprint(len(queryArgs)-1)+` OFFSET $`+fmt.Sprint(len(queryArgs)),
		queryArgs...,
	)
	if err != nil {
		return nil, nil, fmt.Errorf("list audit logs: %w", err)
	}
	defer func() { _ = rows.Close() }()

	items := make([]service.LLMAuditLog, 0)
	for rows.Next() {
		var item service.LLMAuditLog
		var userID, apiKeyID, groupID sql.NullInt64
		if err := scanAuditLog(rows, &item, &userID, &apiKeyID, &groupID); err != nil {
			return nil, nil, fmt.Errorf("scan audit log: %w", err)
		}
		setAuditLogNullableIDs(&item, userID, apiKeyID, groupID)
		items = append(items, item)
	}
	if err := rows.Err(); err != nil {
		return nil, nil, fmt.Errorf("iterate audit logs: %w", err)
	}
	if filter.SkipCount && len(items) > params.Limit() {
		result.HasMore = true
		items = items[:params.Limit()]
	}
	return items, result, nil
}

type auditRowScanner interface {
	Scan(dest ...any) error
}

func scanAuditLog(scanner auditRowScanner, item *service.LLMAuditLog, userID, apiKeyID, groupID *sql.NullInt64) error {
	return scanner.Scan(
		&item.ID,
		&item.RequestID,
		&item.SessionID,
		&item.RequestCount,
		userID,
		&item.UserEmail,
		apiKeyID,
		&item.APIKeyName,
		groupID,
		&item.GroupName,
		&item.Platform,
		&item.Endpoint,
		&item.Method,
		&item.Model,
		&item.StatusCode,
		&item.RequestBody,
		&item.ResponseBody,
		&item.RequestTruncated,
		&item.ResponseTruncated,
		&item.DurationMS,
		&item.IPAddress,
		&item.UserAgent,
		&item.CreatedAt,
		&item.UpdatedAt,
	)
}

func setAuditLogNullableIDs(item *service.LLMAuditLog, userID, apiKeyID, groupID sql.NullInt64) {
	if userID.Valid {
		value := userID.Int64
		item.UserID = &value
	}
	if apiKeyID.Valid {
		value := apiKeyID.Int64
		item.APIKeyID = &value
	}
	if groupID.Valid {
		value := groupID.Int64
		item.GroupID = &value
	}
}

func (r *auditRepository) ListWhitelist(ctx context.Context) ([]service.AuditWhitelistEntry, error) {
	rows, err := r.db.QueryContext(ctx, `
SELECT w.user_id, u.email, COALESCE(u.username, ''), w.created_by,
       COALESCE(actor.email, ''), w.created_at
FROM audit_whitelist_users w
JOIN users u ON u.id = w.user_id
LEFT JOIN users actor ON actor.id = w.created_by
ORDER BY w.created_at DESC, w.user_id DESC`)
	if err != nil {
		return nil, fmt.Errorf("list audit whitelist: %w", err)
	}
	defer func() { _ = rows.Close() }()
	items := make([]service.AuditWhitelistEntry, 0)
	for rows.Next() {
		var item service.AuditWhitelistEntry
		var createdBy sql.NullInt64
		if err := rows.Scan(&item.UserID, &item.Email, &item.Username, &createdBy, &item.CreatedByEmail, &item.CreatedAt); err != nil {
			return nil, fmt.Errorf("scan audit whitelist: %w", err)
		}
		if createdBy.Valid {
			value := createdBy.Int64
			item.CreatedBy = &value
		}
		items = append(items, item)
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("iterate audit whitelist: %w", err)
	}
	return items, nil
}

func (r *auditRepository) ListWhitelistUserIDs(ctx context.Context) ([]int64, error) {
	rows, err := r.db.QueryContext(ctx, `SELECT user_id FROM audit_whitelist_users`)
	if err != nil {
		return nil, fmt.Errorf("list audit whitelist user ids: %w", err)
	}
	defer func() { _ = rows.Close() }()
	ids := make([]int64, 0)
	for rows.Next() {
		var id int64
		if err := rows.Scan(&id); err != nil {
			return nil, fmt.Errorf("scan audit whitelist user id: %w", err)
		}
		ids = append(ids, id)
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("iterate audit whitelist user ids: %w", err)
	}
	return ids, nil
}

func (r *auditRepository) AddWhitelist(ctx context.Context, userID int64, createdBy *int64) (*service.AuditWhitelistEntry, error) {
	var actor any
	if createdBy != nil && *createdBy > 0 {
		actor = *createdBy
	}
	var item service.AuditWhitelistEntry
	var itemCreatedBy sql.NullInt64
	err := r.db.QueryRowContext(ctx, `
WITH upsert AS (
    INSERT INTO audit_whitelist_users (user_id, created_by)
    SELECT id, $2 FROM users WHERE id = $1 AND deleted_at IS NULL
    ON CONFLICT (user_id) DO UPDATE SET user_id = EXCLUDED.user_id
    RETURNING user_id, created_by, created_at
)
SELECT w.user_id, u.email, COALESCE(u.username, ''), w.created_by,
       COALESCE(actor.email, ''), w.created_at
FROM upsert w
JOIN users u ON u.id = w.user_id
LEFT JOIN users actor ON actor.id = w.created_by`, userID, actor).Scan(
		&item.UserID, &item.Email, &item.Username, &itemCreatedBy, &item.CreatedByEmail, &item.CreatedAt,
	)
	if err != nil {
		return nil, err
	}
	if itemCreatedBy.Valid {
		value := itemCreatedBy.Int64
		item.CreatedBy = &value
	}
	return &item, nil
}

func (r *auditRepository) RemoveWhitelist(ctx context.Context, userID int64) error {
	if _, err := r.db.ExecContext(ctx, `DELETE FROM audit_whitelist_users WHERE user_id = $1`, userID); err != nil {
		return fmt.Errorf("remove audit whitelist user: %w", err)
	}
	return nil
}

type auditSessionContent struct {
	RequestID  string    `json:"request_id"`
	Endpoint   string    `json:"endpoint"`
	Method     string    `json:"method"`
	Model      string    `json:"model"`
	StatusCode int       `json:"status_code"`
	Content    string    `json:"content"`
	Truncated  bool      `json:"truncated"`
	DurationMS int       `json:"duration_ms"`
	CreatedAt  time.Time `json:"created_at"`
}

func auditRequestContentFromLog(log *service.LLMAuditLog) auditSessionContent {
	return auditContentFromLog(log, log.RequestBody, log.RequestTruncated)
}

func auditResponseContentFromLog(log *service.LLMAuditLog) auditSessionContent {
	return auditContentFromLog(log, log.ResponseBody, log.ResponseTruncated)
}

func auditContentFromLog(log *service.LLMAuditLog, content string, truncated bool) auditSessionContent {
	return auditSessionContent{
		RequestID:  log.RequestID,
		Endpoint:   log.Endpoint,
		Method:     log.Method,
		Model:      log.Model,
		StatusCode: log.StatusCode,
		Content:    content,
		Truncated:  truncated,
		DurationMS: log.DurationMS,
		CreatedAt:  time.Now(),
	}
}

func buildAuditWhere(filter service.LLMAuditLogFilter) ([]string, []any) {
	where := []string{"l.id IS NOT NULL"}
	args := make([]any, 0)
	add := func(sql string, value any) {
		args = append(args, value)
		where = append(where, fmt.Sprintf(sql, len(args)))
	}
	if search := strings.TrimSpace(filter.Search); search != "" {
		args = append(args, "%"+search+"%")
		idx := len(args)
		where = append(where, fmt.Sprintf("(l.request_id ILIKE $%d OR l.session_id ILIKE $%d OR l.user_email ILIKE $%d OR l.api_key_name ILIKE $%d OR l.group_name ILIKE $%d)", idx, idx, idx, idx, idx))
	}
	if platform := strings.TrimSpace(filter.Platform); platform != "" && platform != "all" {
		add("l.platform = $%d", platform)
	}
	if model := strings.TrimSpace(filter.Model); model != "" {
		add("l.model ILIKE $%d", "%"+model+"%")
	}
	if endpoint := strings.TrimSpace(filter.Endpoint); endpoint != "" {
		add("l.endpoint ILIKE $%d", "%"+endpoint+"%")
	}
	if filter.From != nil {
		add("l.updated_at >= $%d", *filter.From)
	}
	if filter.To != nil {
		add("l.updated_at <= $%d", *filter.To)
	}
	return where, args
}
