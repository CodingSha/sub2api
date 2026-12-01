//go:build integration

package handler

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/Wei-Shaw/sub2api/internal/zhiyongli"
)

func TestProductionRecheckWorkerPublishesAndResumesSameBundle(t *testing.T) {
	db, productDSN, c := productionDB(t)
	raw, err := os.ReadFile(c.Bundle)
	var bundle zhiyongli.Bundle
	if err != nil || json.Unmarshal(raw, &bundle) != nil || len(bundle.Reports) == 0 {
		t.Fatal("需要真实已验证报告包")
	}
	bundle.Reports = bundle.Reports[:1]
	r := bundle.Reports[0]
	var source struct {
		Source struct {
			UserID string `json:"user_id"`
		} `json:"source"`
	}
	json.Unmarshal(r.ProcessReport, &source)
	owner, _ := strconv.ParseInt(source.Source.UserID, 10, 64)
	if _, err = db.Exec("INSERT INTO users(id,email) VALUES($1,$2)", owner, r.UserEmail); err != nil {
		t.Fatal(err)
	}
	var firstJob int64
	err = db.QueryRow(`INSERT INTO zhiyongli_jobs(user_id,period_type,period_start,period_end,rules_version,scope_key,state,created_by)
        VALUES($1,$2,$3,$4,$5,'recovery-fixture','running',99991) RETURNING id`, owner, r.PeriodType, r.PeriodStart, r.PeriodEnd, zhiyongli.FormalProcessRule).Scan(&firstJob)
	if err != nil {
		t.Fatal(err)
	}
	store := zhiyongli.NewStore(db)
	initial, err := store.ImportJob(context.Background(), firstJob, bundle)
	if err != nil {
		t.Fatal(err)
	}
	var firstReport int64
	db.QueryRow("SELECT id FROM zhiyongli_reports WHERE run_id=$1", initial.ID).Scan(&firstReport)
	db.Exec("UPDATE zhiyongli_jobs SET state='completed' WHERE id=$1", firstJob)
	var recheck int64
	err = db.QueryRow(`INSERT INTO zhiyongli_jobs(user_id,period_type,period_start,period_end,rules_version,scope_key,state,created_by,recheck_report_id)
        VALUES($1,$2,$3,$4,$5,'recovery-fixture-recheck','failed',99991,$6) RETURNING id`, owner, r.PeriodType, r.PeriodStart, r.PeriodEnd, zhiyongli.FormalProcessRule, firstReport).Scan(&recheck)
	if err != nil {
		t.Fatal(err)
	}
	state := t.TempDir()
	jobDir := filepath.Join(state, "jobs", strconv.FormatInt(recheck, 10))
	os.MkdirAll(jobDir, 0700)
	raw, _ = json.Marshal(bundle)
	os.WriteFile(filepath.Join(jobDir, "import-bundle.json"), raw, 0600)
	var drop atomic.Bool
	drop.Store(true)
	server, keyfile := productionServer(t, db, &drop)
	repository, _ := filepath.Abs("../../..")
	if override := os.Getenv("ZHIYONGLI_WORKER_SOURCE_ROOT"); override != "" {
		repository = override
	}
	run := func() {
		t.Helper()
		job, e := store.ResumeJob(context.Background(), recheck)
		if e != nil || job.Phase != "resume_requested" {
			t.Fatal("正式管理员恢复未标记授权", e, job.Phase)
		}
		cmd := exec.Command(c.Python, filepath.Join(repository, "tools/zhiyongli/worker.py"), "--state", state, "--backend-url", server.URL, "--company-api", "--executor", "pi", "--pi-runtime", c.Runtime, "--max-requests-per-job", "80", "--exclude-api-key-id", "179", "--exclude-api-key-id", "230", "--once")
		cmd.Dir = repository
		cmd.Env = append(os.Environ(), "ZHIYONGLI_DB_DSN="+productDSN, "ZHIYONGLI_SOURCE_DSN="+productDSN, "ZHIYONGLI_WORKER_KEY_FILE="+keyfile, "ZHIYONGLI_MODEL_CONFIG="+c.ModelConfig)
		if output, e := cmd.CombinedOutput(); e != nil {
			t.Fatalf("正式Worker恢复失败：%v %s", e, output)
		}
	}
	run()
	var status string
	db.QueryRow("SELECT state FROM zhiyongli_jobs WHERE id=$1", recheck).Scan(&status)
	if status != "failed" {
		t.Fatal("未实际注入导入提交后的响应丢失", status)
	}
	run()
	db.QueryRow("SELECT state FROM zhiyongli_jobs WHERE id=$1", recheck).Scan(&status)
	var reports, published, runs int
	db.QueryRow("SELECT count(*),count(*) FILTER(WHERE publication_status='published') FROM zhiyongli_reports").Scan(&reports, &published)
	db.QueryRow("SELECT count(*) FROM zhiyongli_runs").Scan(&runs)
	if status != "completed" || reports != 2 || published != 1 || runs != 2 {
		t.Fatal("同包恢复未保持唯一新修订", status, reports, published, runs)
	}
	if paths, _ := filepath.Glob(filepath.Join(jobDir, "run-state.json")); len(paths) > 0 {
		t.Fatal("导入恢复不应重新调用模型")
	}
	evidence, _ := json.MarshalIndent(map[string]any{"state": "passed", "real_http": true, "real_postgres": true, "lost_response": true, "reports": reports, "published": published, "runs": runs, "model_requests": 0, "production_touched": false}, "", "  ")
	os.WriteFile(filepath.Join(c.Root, "recheck-worker-http-evidence.json"), evidence, 0600)
}

func TestProductionResumeSeparatesWeekAndMonthWithSameStart(t *testing.T) {
	db, _, _ := productionDB(t)
	if _, err := db.Exec("INSERT INTO users(id,email) VALUES(101,'scope-fixture@example.test')"); err != nil {
		t.Fatal(err)
	}
	var run int64
	if err := db.QueryRow("INSERT INTO zhiyongli_runs(digest,source_name,report_count,created_by) VALUES('scope-fixture','scope-fixture',2,99991) RETURNING id").Scan(&run); err != nil {
		t.Fatal(err)
	}
	create := func(kind, end, scope string) int64 {
		t.Helper()
		var report, id int64
		err := db.QueryRow(`INSERT INTO zhiyongli_reports(run_id,user_id,period_type,period_start,period_end,revision,body)
            VALUES($1,101,$2,'2026-06-01',$3,1,'{}') ON CONFLICT(user_id,period_type,period_start,revision) DO UPDATE SET body=excluded.body RETURNING id`, run, kind, end).Scan(&report)
		if err != nil {
			t.Fatal(err)
		}
		err = db.QueryRow(`INSERT INTO zhiyongli_jobs(user_id,period_type,period_start,period_end,rules_version,state,created_by,scope_key,recheck_report_id)
            VALUES(101,$1,'2026-06-01',$2,$3,'failed',99991,$4,$5) RETURNING id`, kind, end, zhiyongli.FormalProcessRule, scope, report).Scan(&id)
		if err != nil {
			t.Fatal(err)
		}
		return id
	}
	week := create("week", "2026-06-08", "scope-week-old")
	create("month", "2026-07-01", "scope-month-new")
	store := zhiyongli.NewStore(db)
	if _, err := store.ResumeJob(context.Background(), week); err != nil {
		t.Fatal("同起始日的月复评不应阻断周复评", err)
	}
	db.Exec("UPDATE zhiyongli_jobs SET state='failed' WHERE id=$1", week)
	create("week", "2026-06-08", "scope-week-new")
	if _, err := store.ResumeJob(context.Background(), week); !errors.Is(err, zhiyongli.ErrConflict) {
		t.Fatal("同周期更新的复评仍应阻止旧任务恢复", err)
	}
}

func TestProductionCohortFinalRecovery(t *testing.T) {
	if os.Getenv("ZHIYONGLI_FINISH_COHORT") != "1" {
		t.Skip("仅在冻结批次结束并应用已验证修复后，恢复保留的本机验收任务")
	}
	configFile := os.Getenv("ZHIYONGLI_PRODUCTION_ACCEPTANCE_CONFIG")
	raw, err := os.ReadFile(configFile)
	var c productionAcceptanceConfig
	if err != nil || json.Unmarshal(raw, &c) != nil {
		t.Fatal("隔离配置不可读")
	}
	if _, err = os.Stat(filepath.Join(c.Root, "cohort-worker-evidence.json")); err != nil {
		t.Fatal("前一冻结批次尚未结束")
	}
	dsn, err := os.ReadFile(filepath.Join(filepath.Dir(configFile), "cohort-product.dsn"))
	if err != nil {
		t.Fatal(err)
	}
	u, err := url.Parse(string(dsn))
	if err != nil || u.Hostname() != "127.0.0.1" || u.Port() != "55429" || u.Path != "/zhiyongli_rebuild_test" || !strings.HasPrefix(u.Query().Get("options"), "-c search_path=zy_production_") {
		t.Fatal("仅允许本任务保留的55429隔离schema")
	}
	db, err := sql.Open("postgres", string(dsn))
	if err != nil {
		t.Fatal("隔离库不可连接")
	}
	defer db.Close()
	rows, err := db.Query("SELECT id FROM zhiyongli_jobs WHERE state<>'completed' ORDER BY id")
	if err != nil {
		t.Fatal(err)
	}
	ids := []int64{}
	for rows.Next() {
		var id int64
		if err = rows.Scan(&id); err != nil {
			t.Fatal(err)
		}
		ids = append(ids, id)
	}
	rows.Close()
	if len(ids) != 3 || ids[0] != 10 || ids[1] != 15 || ids[2] != 31 {
		t.Fatal("失败清单与两个空周期及一份凭证准入拒绝报告不符，不自动扩展恢复", ids)
	}
	for _, id := range ids {
		var manifest struct {
			Records []json.RawMessage `json:"records"`
		}
		raw, err = os.ReadFile(filepath.Join(c.Root, "cohort-v1", "jobs", strconv.FormatInt(id, 10), "manifest.json"))
		if err != nil || json.Unmarshal(raw, &manifest) != nil || (id != 31 && len(manifest.Records) != 0) || (id == 31 && len(manifest.Records) == 0) {
			t.Fatal("恢复来源与已审查清单不符", id)
		}
	}
	privacyJob := filepath.Join(c.Root, "cohort-v1", "jobs", "31")
	beforeRequests, _ := filepath.Glob(filepath.Join(privacyJob, "request-*.json"))
	beforeReport, err := os.ReadFile(filepath.Join(privacyJob, "formal-report.json"))
	if err != nil {
		t.Fatal(err)
	}
	store := zhiyongli.NewStore(db)
	for _, id := range ids {
		job, e := store.ResumeJob(context.Background(), id)
		if e != nil || job.Phase != "resume_requested" {
			t.Fatal("正式恢复入口失败", id, e)
		}
	}
	server, keyfile := productionServer(t, db, nil)
	sourceURL, _ := url.Parse(c.DSN)
	q := sourceURL.Query()
	q.Set("options", "-c search_path=zy_accept_source")
	sourceURL.RawQuery = strings.ReplaceAll(q.Encode(), "+", "%20")
	repository, _ := filepath.Abs("../../..")
	state := filepath.Join(c.Root, "cohort-v1")
	for range ids {
		cmd := exec.Command(c.Python, filepath.Join(repository, "tools/zhiyongli/worker.py"), "--state", state, "--backend-url", server.URL, "--company-api", "--executor", "pi", "--pi-runtime", c.Runtime, "--max-requests-per-job", "80", "--exclude-api-key-id", "179", "--exclude-api-key-id", "230", "--once")
		cmd.Dir = repository
		cmd.Env = append(os.Environ(), "ZHIYONGLI_DB_DSN="+string(dsn), "ZHIYONGLI_SOURCE_DSN="+sourceURL.String(), "ZHIYONGLI_WORKER_KEY_FILE="+keyfile, "ZHIYONGLI_MODEL_CONFIG="+c.ModelConfig, "ZHIYONGLI_REBUILD_PYTHON="+c.Python)
		if output, e := cmd.CombinedOutput(); e != nil {
			t.Fatalf("正式Worker恢复异常：%v %s", e, output)
		}
	}
	afterRequests, _ := filepath.Glob(filepath.Join(privacyJob, "request-*.json"))
	afterReport, err := os.ReadFile(filepath.Join(privacyJob, "formal-report.json"))
	if err != nil || len(beforeRequests) != len(afterRequests) || string(beforeReport) != string(afterReport) {
		t.Fatal("凭证导出修复不能重评或改写原正式报告")
	}
	var completed, published, runs int
	db.QueryRow("SELECT count(*) FROM zhiyongli_jobs WHERE state='completed'").Scan(&completed)
	db.QueryRow("SELECT count(*) FROM zhiyongli_reports WHERE publication_status='published'").Scan(&published)
	db.QueryRow("SELECT count(*) FROM zhiyongli_runs").Scan(&runs)
	if completed != 32 || published != 32 || runs != 32 {
		t.Fatal("最终对账未达标", completed, published, runs)
	}
	rows, err = db.Query("SELECT id,user_id,body FROM zhiyongli_reports WHERE publication_status='published' ORDER BY user_id,period_type")
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	output := filepath.Join(c.Root, "published-reports")
	if err = os.MkdirAll(output, 0700); err != nil {
		t.Fatal(err)
	}
	for rows.Next() {
		var id, owner int64
		var body []byte
		if err = rows.Scan(&id, &owner, &body); err != nil {
			t.Fatal(err)
		}
		var report zhiyongli.Result
		if err = json.Unmarshal(body, &report); err != nil {
			t.Fatal(err)
		}
		if err = report.Validate(); err != nil {
			t.Fatal("最终32份正式报告独立复算未通过", id, err)
		}
		name := "user" + strconv.FormatInt(owner, 10) + "-" + report.PeriodType + "-" + report.PeriodStart
		if err = os.WriteFile(filepath.Join(output, name+".json"), body, 0600); err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(filepath.Join(output, name+".process.json"), report.ProcessReport, 0600); err != nil {
			t.Fatal(err)
		}
	}
	if err = rows.Err(); err != nil {
		t.Fatal(err)
	}
	evidence, _ := json.MarshalIndent(map[string]any{"state": "passed", "completed": completed, "published": published, "runs": runs, "resumed_jobs": ids, "original_frozen_batch_preserved": true, "production_touched": false}, "", "  ")
	os.WriteFile(filepath.Join(c.Root, "cohort-final-evidence.json"), evidence, 0600)
}
