//go:build integration

package handler

import (
	"bytes"
	"database/sql"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/Wei-Shaw/sub2api/internal/server/middleware"
	"github.com/Wei-Shaw/sub2api/internal/zhiyongli"
	"github.com/Wei-Shaw/sub2api/migrations"
	"github.com/gin-gonic/gin"
	_ "github.com/lib/pq"
)

// 只用显式配置的本机隔离库；身份注入是测试夹具，不代表生产登录验收。
func TestRebuildProcessReportRealHTTP(t *testing.T) {
	configPath := os.Getenv("ZHIYONGLI_REBUILD_HTTP_CONFIG")
	if configPath == "" {
		t.Skip("需要显式配置隔离数据库和真实新流程报告包")
	}
	var config struct {
		DSN     string   `json:"dsn"`
		Bundles []string `json:"bundles"`
		Output  string   `json:"output"`
	}
	raw, err := os.ReadFile(configPath)
	if err != nil || json.Unmarshal(raw, &config) != nil || len(config.Bundles) == 0 {
		t.Fatal("验收配置不可读或没有真实报告包")
	}
	u, err := url.Parse(config.DSN)
	if err != nil || u.Scheme != "postgresql" || u.Hostname() != "127.0.0.1" || u.Path != "/zhiyongli_rebuild_test" {
		t.Fatal("只能连接本机专用重构验收数据库")
	}
	admin, err := sql.Open("postgres", config.DSN)
	if err != nil {
		t.Fatal("本地数据库配置无效")
	}
	defer admin.Close()
	schema := fmt.Sprintf("zy_rebuild_http_%d", time.Now().UnixNano())
	if _, err = admin.Exec("CREATE SCHEMA " + schema); err != nil {
		t.Fatal(err)
	}
	defer admin.Exec("DROP SCHEMA " + schema + " CASCADE")
	query := u.Query()
	query.Set("search_path", schema)
	u.RawQuery = query.Encode()
	db, err := sql.Open("postgres", u.String())
	if err != nil {
		t.Fatal("隔离数据库连接失败")
	}
	defer db.Close()
	if _, err = db.Exec(`CREATE TABLE users(id BIGINT PRIMARY KEY,email TEXT UNIQUE,deleted_at TIMESTAMPTZ);
		INSERT INTO users(id,email) VALUES(1,'local-admin@example.test')`); err != nil {
		t.Fatal(err)
	}
	migration, err := migrations.FS.ReadFile("241_zhiyongli_reports.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec(string(migration)); err != nil {
		t.Fatal(err)
	}
	gin.SetMode(gin.TestMode)
	router := gin.New()
	var ownerID int64
	router.Use(func(c *gin.Context) {
		switch c.GetHeader("X-Local-Test-Identity") {
		case "admin":
			c.Set(string(middleware.ContextKeyUser), middleware.AuthSubject{UserID: 1})
		case "owner":
			c.Set(string(middleware.ContextKeyUser), middleware.AuthSubject{UserID: ownerID})
		case "other":
			c.Set(string(middleware.ContextKeyUser), middleware.AuthSubject{UserID: 9999})
		}
	})
	h := NewZhiyongliHandler(db)
	// 管理员路由在产品中由统一鉴权保护，这里只显式注入本地管理员夹具。
	adminRoutes := router.Group("/api/v1/admin/zhiyongli", func(c *gin.Context) {
		if c.GetHeader("X-Local-Test-Identity") != "admin" {
			c.AbortWithStatus(http.StatusUnauthorized)
		}
	})
	adminRoutes.POST("/imports", h.Import)
	adminRoutes.GET("/reports", h.AdminReports)
	adminRoutes.GET("/reports/:id", h.AdminReport)
	adminRoutes.POST("/reports/:id/publish", h.Publish)
	router.GET("/api/v1/zhiyongli/me/reports", h.MyReports)
	router.GET("/api/v1/zhiyongli/me/reports/:id", h.MyReport)
	server := httptest.NewServer(router)
	defer server.Close()
	request := func(method, path, identity string, payload []byte, status int) json.RawMessage {
		t.Helper()
		req, e := http.NewRequest(method, server.URL+path, bytes.NewReader(payload))
		if e != nil {
			t.Fatal(e)
		}
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("X-Local-Test-Identity", identity)
		res, e := server.Client().Do(req)
		if e != nil {
			t.Fatal(e)
		}
		defer res.Body.Close()
		body, e := io.ReadAll(res.Body)
		if e != nil || res.StatusCode != status {
			t.Fatalf("HTTP %s %s：预期%d，实际%d，%s", method, path, status, res.StatusCode, body)
		}
		var envelope struct {
			Data json.RawMessage `json:"data"`
		}
		if json.Unmarshal(body, &envelope) != nil {
			t.Fatal("HTTP响应不是有效JSON")
		}
		return envelope.Data
	}
	var checked []map[string]any
	for i, input := range config.Bundles {
		payload, e := os.ReadFile(input)
		if e != nil {
			t.Fatal(e)
		}
		var bundle zhiyongli.Bundle
		if json.Unmarshal(payload, &bundle) != nil || len(bundle.Reports) != 1 || len(bundle.Reports[0].ProcessReport) == 0 {
			t.Fatal("需要单份真实新流程候选，不能使用旧合同或合成占位")
		}
		want := bundle.Reports[0]
		if e = db.QueryRow(`INSERT INTO users(id,email) VALUES($1,$2) ON CONFLICT(email) DO UPDATE SET email=EXCLUDED.email RETURNING id`, 1000+i, want.UserEmail).Scan(&ownerID); e != nil {
			t.Fatal(e)
		}
		var first, again zhiyongli.Run
		json.Unmarshal(request("POST", "/api/v1/admin/zhiyongli/imports", "admin", payload, 200), &first)
		json.Unmarshal(request("POST", "/api/v1/admin/zhiyongli/imports", "admin", payload, 200), &again)
		if first.ID <= 0 || first.ID != again.ID || first.Digest != again.Digest {
			t.Fatal("同包导入未保持幂等")
		}
		var id int64
		if e = db.QueryRow("SELECT id FROM zhiyongli_reports WHERE run_id=$1", first.ID).Scan(&id); e != nil {
			t.Fatal(e)
		}
		path := fmt.Sprintf("/api/v1/admin/zhiyongli/reports/%d", id)
		var got zhiyongli.Report
		json.Unmarshal(request("GET", path, "admin", nil, 200), &got)
		var wantBody, gotBody any
		json.Unmarshal(want.ProcessReport, &wantBody)
		json.Unmarshal(got.ProcessReport, &gotBody)
		if !reflect.DeepEqual(wantBody, gotBody) || !reflect.DeepEqual(got.Score, want.Score) || got.ScoreStatus != want.ScoreStatus || got.PublicationStatus != "draft" {
			t.Fatal("JSONB往返后报告正文、分数或草稿状态发生变化")
		}
		personal := fmt.Sprintf("/api/v1/zhiyongli/me/reports/%d", id)
		request("GET", personal, "owner", nil, 404)
		request("GET", personal, "other", nil, 404)
		request("GET", personal, "", nil, 401)
		var personalList struct {
			Total int `json:"total"`
		}
		json.Unmarshal(request("GET", "/api/v1/zhiyongli/me/reports", "owner", nil, 200), &personalList)
		if personalList.Total != 0 {
			t.Fatal("个人列表提前公开了研究草稿")
		}
		request("POST", path+"/publish", "admin", []byte(`{"revision":99}`), 409)
		request("POST", path+"/publish", "admin", []byte(`{"revision":1}`), 400)
		bundle.SourceName += "-revision-check"
		revised, _ := json.Marshal(bundle)
		request("POST", "/api/v1/admin/zhiyongli/imports", "admin", revised, 200)
		var latest int
		if e = db.QueryRow(`SELECT MAX(revision) FROM zhiyongli_reports WHERE user_id=$1 AND period_type=$2 AND period_start=$3::date`, ownerID, want.PeriodType, want.PeriodStart).Scan(&latest); e != nil || latest != 2 {
			t.Fatal("新导入未分配第二修订", e)
		}
		request("POST", path+"/publish", "admin", []byte(`{"revision":1}`), 409)
		checked = append(checked, map[string]any{"report_sha256": wantBody.(map[string]any)["sha256"], "score_status": got.ScoreStatus, "revision": latest})
	}
	var list struct {
		Items []zhiyongli.Report `json:"items"`
	}
	json.Unmarshal(request("GET", "/api/v1/admin/zhiyongli/reports", "admin", nil, 200), &list)
	if len(list.Items) == 0 {
		t.Fatal("管理员列表没有报告")
	}
	for _, row := range list.Items {
		if len(row.ProcessReport) != 0 {
			t.Fatal("报告列表不应重复返回完整过程原文")
		}
	}
	if config.Output != "" {
		evidence, _ := json.MarshalIndent(map[string]any{"status": "passed", "real_postgres": true, "real_tcp_http": true, "production_touched": false, "auth": "local_identity_fixture", "checks": strings.Split("import,idempotency,jsonb_roundtrip,admin_detail,list_summary,owner_draft_hidden,other_user_hidden,anonymous_denied,candidate_publish_denied,revision_conflict", ","), "reports": checked}, "", "  ")
		if err = os.WriteFile(config.Output, evidence, 0600); err != nil {
			t.Fatal(err)
		}
	}
	t.Logf("真实新流程候选%d份：HTTP导入、幂等、正文保留、草稿隔离及修订冲突通过", len(checked))
}
