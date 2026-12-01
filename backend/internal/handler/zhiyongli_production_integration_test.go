//go:build integration

package handler

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"testing"
	"time"

	"github.com/Wei-Shaw/sub2api/internal/server/middleware"
	"github.com/Wei-Shaw/sub2api/internal/zhiyongli"
	"github.com/Wei-Shaw/sub2api/migrations"
	"github.com/gin-gonic/gin"
	_ "github.com/lib/pq"
)

type productionAcceptanceConfig struct {
	DSN               string `json:"dsn"`
	Bundle            string `json:"bundle"`
	Root              string `json:"root"`
	Python            string `json:"python"`
	Runtime           string `json:"runtime"`
	ModelConfig       string `json:"model_config"`
	People            string `json:"people"`
	LocalDaytime      bool   `json:"local_daytime"`
	PriorProcessFault string `json:"prior_process_fault"`
}

// 在本任务模型进程组保存事实后注入一次SIGKILL，并采样Worker进程树。
func observeProduction(state string, stop <-chan struct{}, finished chan<- map[string]any) {
	peakClients, peakProcesses, peakRSS := 0, 0, int64(0)
	injected := false
	ticker := time.NewTicker(250 * time.Millisecond)
	defer ticker.Stop()
	for {
		select {
		case <-stop:
			finished <- map[string]any{"peak_model_clients": peakClients, "peak_worker_processes": peakProcesses, "peak_worker_rss_kib": peakRSS, "process_group_kill_injected": injected}
			return
		case <-ticker.C:
			data, err := exec.Command("ps", "-Ao", "pid=,ppid=,rss=,args=").Output()
			if err != nil {
				continue
			}
			type process struct {
				pid, ppid int
				rss       int64
				command   string
			}
			processes := []process{}
			selected := map[int]bool{}
			clients := 0
			for _, line := range strings.Split(string(data), "\n") {
				fields := strings.Fields(line)
				if len(fields) < 4 {
					continue
				}
				pid, _ := strconv.Atoi(fields[0])
				ppid, _ := strconv.Atoi(fields[1])
				rss, _ := strconv.ParseInt(fields[2], 10, 64)
				command := strings.Join(fields[3:], " ")
				processes = append(processes, process{pid, ppid, rss, command})
				if strings.Contains(command, "worker.py --state "+state) {
					selected[pid] = true
				}
				if strings.Contains(command, "pi_probe.mjs") && strings.Contains(command, "--output "+state) {
					clients++
				}
			}
			for changed := true; changed; {
				changed = false
				for _, p := range processes {
					if selected[p.ppid] && !selected[p.pid] {
						selected[p.pid] = true
						changed = true
					}
				}
			}
			var rss int64
			for _, p := range processes {
				if selected[p.pid] {
					rss += p.rss
				}
			}
			if clients > peakClients {
				peakClients = clients
			}
			if len(selected) > peakProcesses {
				peakProcesses = len(selected)
			}
			if rss > peakRSS {
				peakRSS = rss
			}
			if injected {
				continue
			}
			paths, _ := filepath.Glob(filepath.Join(state, "jobs", "*", "run-state.json"))
			for _, path := range paths {
				var native struct {
					State    string `json:"state"`
					PID      int    `json:"producer_pid"`
					Requests int    `json:"requests"`
				}
				raw, err := os.ReadFile(path)
				if err != nil || json.Unmarshal(raw, &native) != nil || native.State != "requesting" || native.PID <= 0 {
					continue
				}
				directory := filepath.Dir(path)
				stagedPath := filepath.Join(directory, "task-agent-staged.json")
				var staged struct {
					Analysis struct {
						Tasks []struct {
							Process []json.RawMessage `json:"process"`
						} `json:"tasks"`
					} `json:"analysis"`
				}
				raw, err = os.ReadFile(stagedPath)
				if err != nil || json.Unmarshal(raw, &staged) != nil {
					continue
				}
				facts := 0
				for _, task := range staged.Analysis.Tasks {
					facts += len(task.Process)
				}
				if facts == 0 {
					continue
				}
				before, err := os.Stat(stagedPath)
				if err != nil {
					continue
				}
				request, err := os.Stat(filepath.Join(directory, fmt.Sprintf("request-%d.json", native.Requests)))
				if err != nil || !request.ModTime().After(before.ModTime()) {
					continue
				}
				owned := false
				for _, p := range processes {
					if p.pid == native.PID && strings.Contains(p.command, "pi_probe.mjs") && strings.Contains(p.command, directory) {
						owned = true
					}
				}
				if !owned {
					continue
				}
				group, err := syscall.Getpgid(native.PID)
				if err != nil || group != native.PID {
					continue
				}
				if syscall.Kill(-group, syscall.SIGKILL) == nil {
					injected = true
					evidence, _ := json.Marshal(map[string]any{"kind": "native_process_group_sigkill", "directory": directory, "producer_pid": native.PID, "saved_facts": facts, "requests_before_kill": native.Requests, "at": time.Now()})
					os.WriteFile(filepath.Join(state, "injected-process-fault.json"), evidence, 0600)
				}
				break
			}
		}
	}
}

func productionDB(t *testing.T) (*sql.DB, string, productionAcceptanceConfig) {
	t.Helper()
	file := os.Getenv("ZHIYONGLI_PRODUCTION_ACCEPTANCE_CONFIG")
	if file == "" {
		t.Skip("需要显式本机隔离验收配置")
	}
	raw, err := os.ReadFile(file)
	var c productionAcceptanceConfig
	if err != nil || json.Unmarshal(raw, &c) != nil {
		t.Fatal("隔离配置不可读")
	}
	u, err := url.Parse(c.DSN)
	if err != nil || u.Hostname() != "127.0.0.1" || u.Port() != "55429" || u.Path != "/zhiyongli_rebuild_test" {
		t.Fatal("仅允许本任务55429隔离库")
	}
	admin, err := sql.Open("postgres", c.DSN)
	if err != nil {
		t.Fatal(err)
	}
	schema := fmt.Sprintf("zy_production_%d", time.Now().UnixNano())
	if _, err = admin.Exec("CREATE SCHEMA " + schema); err != nil {
		t.Fatal(err)
	}
	keep := os.Getenv("ZHIYONGLI_RUN_COHORT") == "1"
	t.Cleanup(func() {
		if !keep {
			admin.Exec("DROP SCHEMA " + schema + " CASCADE")
		}
		admin.Close()
	})
	q := u.Query()
	q.Set("options", "-c search_path="+schema)
	u.RawQuery = strings.ReplaceAll(q.Encode(), "+", "%20")
	if keep {
		if err = os.WriteFile(filepath.Join(filepath.Dir(file), "cohort-product.dsn"), []byte(u.String()), 0600); err != nil {
			t.Fatal(err)
		}
		evidence, _ := json.Marshal(map[string]any{"schema": schema, "port": 55429, "production_touched": false})
		os.WriteFile(filepath.Join(c.Root, "cohort-schema.json"), evidence, 0600)
	}
	db, err := sql.Open("postgres", u.String())
	if err != nil {
		t.Fatal(err)
	}
	db.SetMaxOpenConns(4)
	t.Cleanup(func() { db.Close() })
	if _, err = db.Exec(`CREATE TABLE users(id BIGINT PRIMARY KEY,email TEXT UNIQUE,role text DEFAULT 'user',deleted_at timestamptz);
 INSERT INTO users(id,email,role) VALUES(99991,'local-admin@example.test','admin');
 CREATE TABLE audit_whitelist_users(user_id bigint PRIMARY KEY);INSERT INTO audit_whitelist_users VALUES(99991)`); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"241_zhiyongli_reports.sql", "245_zhiyongli_jobs.sql", "246_zhiyongli_workday_scope.sql", "247_zhiyongli_task_cases.sql", "248_zhiyongli_daily_reports.sql", "249_zhiyongli_day_rechecks.sql", "253_zhiyongli_process_rechecks.sql", "254_zhiyongli_task_quality.sql"} {
		raw, err = migrations.FS.ReadFile(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = db.Exec(string(raw)); err != nil {
			t.Fatal(name, err)
		}
	}
	return db, u.String(), c
}

func productionServer(t *testing.T, db *sql.DB, drop *atomic.Bool) (*httptest.Server, string) {
	t.Helper()
	key := strings.Repeat("local-worker-test-", 3)
	keyfile := filepath.Join(t.TempDir(), "worker.key")
	if err := os.WriteFile(keyfile, []byte(key), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("ZHIYONGLI_WORKER_KEY_FILE", keyfile)
	gin.SetMode(gin.TestMode)
	router := gin.New()
	h := NewZhiyongliHandler(db)
	router.Use(func(c *gin.Context) {
		if id, err := strconv.ParseInt(c.GetHeader("X-Local-Owner"), 10, 64); err == nil {
			c.Set(string(middleware.ContextKeyUser), middleware.AuthSubject{UserID: id})
		}
	})
	router.POST("/api/v1/internal/zhiyongli/jobs/:id/import", h.ImportJob)
	router.GET("/api/v1/zhiyongli/me/reports/:id", h.MyReport)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if drop != nil && r.Method == "POST" && drop.CompareAndSwap(true, false) {
			recorder := httptest.NewRecorder()
			router.ServeHTTP(recorder, r)
			if recorder.Code == 200 {
				connection, _, err := w.(http.Hijacker).Hijack()
				if err == nil {
					connection.Close()
					return
				}
			}
			for k, values := range recorder.Header() {
				w.Header()[k] = values
			}
			w.WriteHeader(recorder.Code)
			w.Write(recorder.Body.Bytes())
			return
		}
		router.ServeHTTP(w, r)
	}))
	t.Cleanup(server.Close)
	return server, keyfile
}

func TestProductionReportImportPublishAndLostResponse(t *testing.T) {
	db, productDSN, c := productionDB(t)
	raw, err := os.ReadFile(c.Bundle)
	if err != nil {
		t.Fatal(err)
	}
	var bundle zhiyongli.Bundle
	if json.Unmarshal(raw, &bundle) != nil || len(bundle.Reports) != 3 {
		t.Fatal("需要三个真实回归报告")
	}
	var drop atomic.Bool
	server, keyfile := productionServer(t, db, &drop)
	key, _ := os.ReadFile(keyfile)
	request := func(job int64, payload []byte, authorized bool) (int, []byte, error) {
		req, _ := http.NewRequest("POST", fmt.Sprintf("%s/api/v1/internal/zhiyongli/jobs/%d/import", server.URL, job), bytes.NewReader(payload))
		req.Header.Set("Content-Type", "application/json")
		if authorized {
			req.Header.Set("X-Zhiyongli-Worker-Key", string(key))
		}
		res, err := server.Client().Do(req)
		if err != nil {
			return 0, nil, err
		}
		defer res.Body.Close()
		body, err := io.ReadAll(res.Body)
		return res.StatusCode, body, err
	}
	checked := []map[string]any{}
	for _, r := range bundle.Reports {
		var process struct {
			Source struct {
				UserID string `json:"user_id"`
			} `json:"source"`
		}
		json.Unmarshal(r.ProcessReport, &process)
		owner, _ := strconv.ParseInt(process.Source.UserID, 10, 64)
		if _, err = db.Exec("INSERT INTO users(id,email) VALUES($1,$2)", owner, r.UserEmail); err != nil {
			t.Fatal(err)
		}
		var job int64
		if err = db.QueryRow(`INSERT INTO zhiyongli_jobs(user_id,period_type,period_start,period_end,rules_version,scope_key,state,created_by) VALUES($1,$2,$3,$4,$5,'local-formal','running',99991) RETURNING id`, owner, r.PeriodType, r.PeriodStart, r.PeriodEnd, zhiyongli.FormalProcessRule).Scan(&job); err != nil {
			t.Fatal(err)
		}
		single := bundle
		single.Reports = []zhiyongli.Result{r}
		payload, _ := json.Marshal(single)
		if status, _, _ := request(job, payload, false); status != 401 {
			t.Fatal("缺少专用密钥未拒绝", status)
		}
		drop.Store(true)
		if _, _, err = request(job, payload, true); err == nil {
			t.Fatal("响应丢失未实际发生")
		}
		// 模拟Python恢复读取sort_keys检查点，改变任意嵌套键的顺序和空白。
		var semantic any
		decoder := json.NewDecoder(bytes.NewReader(payload))
		decoder.UseNumber()
		if err = decoder.Decode(&semantic); err != nil {
			t.Fatal(err)
		}
		reordered, err := json.MarshalIndent(semantic, "", "  ")
		if err != nil {
			t.Fatal(err)
		}
		status, body, err := request(job, reordered, true)
		if err != nil || status != 200 {
			t.Fatalf("同包恢复失败 HTTP %d %s %v", status, body, err)
		}
		var count int
		var reportID int64
		var publication string
		if err = db.QueryRow("SELECT count(*),min(id),min(publication_status) FROM zhiyongli_reports WHERE user_id=$1", owner).Scan(&count, &reportID, &publication); err != nil || count != 1 || publication != "published" {
			t.Fatal("导入未实现一次发布", count, publication, err)
		}
		status2, body2, err := request(job, payload, true)
		if err != nil || status2 != 200 || !bytes.Equal(body, body2) {
			t.Fatal("已完成发布的同包回执变化")
		}
		for _, person := range []int64{owner, 99999, 0} {
			req, _ := http.NewRequest("GET", fmt.Sprintf("%s/api/v1/zhiyongli/me/reports/%d", server.URL, reportID), nil)
			if person != 0 {
				req.Header.Set("X-Local-Owner", strconv.FormatInt(person, 10))
			}
			res, err := server.Client().Do(req)
			if err != nil {
				t.Fatal(err)
			}
			res.Body.Close()
			expected := 404
			if person == owner {
				expected = 200
			} else if person == 0 {
				expected = 401
			}
			if res.StatusCode != expected {
				t.Fatal("报告读取权限不符", person, res.StatusCode)
			}
		}
		checked = append(checked, map[string]any{"period_type": r.PeriodType, "score_status": r.ScoreStatus, "report_id": reportID, "published_once": true})
	}
	evidence, _ := json.MarshalIndent(map[string]any{"state": "passed", "production_touched": false, "real_postgres": true, "real_http": true, "lost_import_response": true, "worker_key_checked": true, "owner_identity": "local_fixture", "reports": checked}, "", "  ")
	if err = os.WriteFile(filepath.Join(c.Root, "formal-http-evidence.json"), evidence, 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("UPDATE zhiyongli_jobs SET state='completed'"); err != nil {
		t.Fatal(err)
	}
	repository, _ := filepath.Abs("../../..")
	cmd := exec.Command(c.Python, filepath.Join(repository, "tools/zhiyongli/worker.py"), "--state", filepath.Join(c.Root, "empty-worker-smoke"), "--backend-url", server.URL, "--company-api", "--executor", "pi", "--pi-runtime", c.Runtime, "--max-requests-per-job", "100", "--exclude-api-key-id", "179", "--exclude-api-key-id", "230", "--once")
	cmd.Dir = repository
	cmd.Env = append(os.Environ(), "ZHIYONGLI_DB_DSN="+productDSN, "ZHIYONGLI_SOURCE_DSN="+productDSN, "ZHIYONGLI_WORKER_KEY_FILE="+keyfile, "ZHIYONGLI_MODEL_CONFIG="+c.ModelConfig)
	output, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("正式入口无任务启动失败: %v %s", err, output)
	}
}

func TestProductionWorkerCohort(t *testing.T) {
	if os.Getenv("ZHIYONGLI_RUN_COHORT") != "1" {
		t.Skip("整批模型验收须显式启用")
	}
	db, productDSN, c := productionDB(t)
	raw, err := os.ReadFile(c.People)
	if err != nil {
		t.Fatal(err)
	}
	var people struct {
		Accounts map[string]struct {
			Email string `json:"user_email"`
		} `json:"accounts"`
	}
	if json.Unmarshal(raw, &people) != nil || len(people.Accounts) != 16 {
		t.Fatal("需要完整16人固定清单")
	}
	for uid, person := range people.Accounts {
		if _, err = db.Exec("INSERT INTO users(id,email) VALUES($1,$2)", uid, person.Email); err != nil {
			t.Fatal(err)
		}
	}
	store := zhiyongli.NewStore(db)
	tz := time.FixedZone("CST", 8*3600)
	now := time.Date(2026, 12, 1, 0, 0, 0, 0, tz)
	expected := 32
	pilot := os.Getenv("ZHIYONGLI_COHORT_PILOT") == "1"
	if pilot {
		expected = 1
	}
	var scheduled zhiyongli.ScheduleResult
	if pilot {
		scheduled.Jobs, err = store.StartJobs(context.Background(), zhiyongli.StartJobs{UserIDs: []int64{63}, PeriodType: "week", PeriodStart: "2026-11-23", RulesVersion: zhiyongli.QualityProcessRule}, 99991)
	} else {
		scheduled, err = store.ScheduleDue(context.Background(), zhiyongli.ScheduleConfig{Version: 3, Enabled: true, FirstWeek: "2026-11-23", ActorID: 99991}, now)
	}
	if err != nil || len(scheduled.Jobs) != expected {
		t.Fatal("完整周/月人员清单不符", len(scheduled.Jobs), err)
	}
	duplicate := scheduled
	if !pilot {
		duplicate, err = store.ScheduleDue(context.Background(), zhiyongli.ScheduleConfig{Version: 3, Enabled: true, FirstWeek: "2026-11-23", ActorID: 99991}, now)
	}
	if err != nil || len(duplicate.Jobs) != expected {
		t.Fatal("调度幂等失败", err)
	}
	var drop atomic.Bool
	drop.Store(true)
	server, keyfile := productionServer(t, db, &drop)
	sourceURL, _ := url.Parse(c.DSN)
	q := sourceURL.Query()
	q.Set("options", "-c search_path=zy_accept_source")
	sourceURL.RawQuery = strings.ReplaceAll(q.Encode(), "+", "%20")
	repository, err := filepath.Abs("../../..")
	if err != nil {
		t.Fatal(err)
	}
	state := filepath.Join(c.Root, "cohort-v1")
	if err = os.MkdirAll(state, 0700); err != nil {
		t.Fatal(err)
	}
	began := time.Now()
	monitorStop := make(chan struct{})
	monitorResult := make(chan map[string]any, 1)
	go observeProduction(state, monitorStop, monitorResult)
	defer func() {
		close(monitorStop)
		metrics := <-monitorResult
		priorVerified := false
		if c.PriorProcessFault != "" {
			raw, e := os.ReadFile(c.PriorProcessFault)
			var proof struct {
				Kind  string `json:"kind"`
				Facts int    `json:"saved_facts"`
			}
			if e == nil && json.Unmarshal(raw, &proof) == nil && proof.Kind == "native_process_group_sigkill" && proof.Facts > 0 {
				priorVerified = true
				sum := sha256.Sum256(raw)
				metrics["inherited_process_fault_sha256"] = hex.EncodeToString(sum[:])
			}
		}
		data, _ := json.MarshalIndent(metrics, "", "  ")
		os.WriteFile(filepath.Join(c.Root, "cohort-resource-evidence.json"), data, 0600)
		if metrics["peak_model_clients"].(int) != 1 || (metrics["process_group_kill_injected"] != true && !priorVerified) {
			t.Error("单模型槽或真实进程中断验收未达标", metrics)
		}
	}()
	turns := 0
	for turns < 128 {
		var left int
		if err = db.QueryRow("SELECT count(*) FROM zhiyongli_jobs WHERE state<>'completed'").Scan(&left); err != nil {
			t.Fatal(err)
		}
		if left == 0 {
			break
		}
		cmd := exec.Command(c.Python, filepath.Join(repository, "tools/zhiyongli/worker.py"), "--state", state, "--backend-url", server.URL, "--company-api", "--executor", "pi", "--pi-runtime", c.Runtime, "--max-requests-per-job", "100", "--exclude-api-key-id", "179", "--exclude-api-key-id", "230", "--once")
		if c.LocalDaytime {
			// 仅本机隔离验收可在白天压测；生产窗口代码和逐请求检查保持原样。
			code := "import sys,runpy,os;from tools.zhiyongli.rebuild import production_worker as w;original=w.ProductionRunner.__init__;w.ProductionRunner.__init__=lambda self,*a,**kw:original(self,*a,**dict(kw,enforce_window=False));w.allowed=lambda now=None:True;sys.argv=sys.argv[1:];sys.path.insert(0,os.path.dirname(sys.argv[0]));runpy.run_path(sys.argv[0],run_name='__main__')"
			cmd.Args = append([]string{c.Python, "-c", code}, cmd.Args[1:]...)
		}
		cmd.Dir = repository
		cmd.Env = append(os.Environ(), "ZHIYONGLI_DB_DSN="+productDSN, "ZHIYONGLI_SOURCE_DSN="+sourceURL.String(), "ZHIYONGLI_WORKER_KEY_FILE="+keyfile, "ZHIYONGLI_MODEL_CONFIG="+c.ModelConfig, "ZHIYONGLI_REBUILD_PYTHON="+c.Python)
		log, err := os.OpenFile(filepath.Join(state, "worker.log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0600)
		if err != nil {
			t.Fatal(err)
		}
		cmd.Stdout = log
		cmd.Stderr = log
		err = cmd.Run()
		log.Close()
		if err != nil {
			t.Fatal("正式Worker异常退出，详见私有worker.log", err)
		}
		turns++
		var ready bool
		db.QueryRow("SELECT EXISTS(SELECT 1 FROM zhiyongli_jobs WHERE state IN ('queued','running'))").Scan(&ready)
		if !ready {
			time.Sleep(2 * time.Second)
		}
		t.Logf("正式Worker轮次%d，待完成%d，累计%s", turns, left, time.Since(began).Round(time.Second))
	}
	var completed, published, runs int
	db.QueryRow("SELECT count(*) FROM zhiyongli_jobs WHERE state='completed'").Scan(&completed)
	db.QueryRow("SELECT count(*) FROM zhiyongli_reports WHERE publication_status='published'").Scan(&published)
	db.QueryRow("SELECT count(*) FROM zhiyongli_runs").Scan(&runs)
	if completed == expected && published == expected {
		rows, e := db.Query(`SELECT id,user_id,body FROM zhiyongli_reports WHERE publication_status='published' ORDER BY user_id,period_type`)
		if e != nil {
			t.Fatal(e)
		}
		defer rows.Close()
		output := filepath.Join(c.Root, "published-reports")
		os.MkdirAll(output, 0700)
		for rows.Next() {
			var id, owner int64
			var raw []byte
			if e = rows.Scan(&id, &owner, &raw); e != nil {
				t.Fatal(e)
			}
			var report zhiyongli.Result
			if e = json.Unmarshal(raw, &report); e != nil {
				t.Fatal(e)
			}
			name := fmt.Sprintf("user%d-%s-%s", owner, report.PeriodType, report.PeriodStart)
			if e = os.WriteFile(filepath.Join(output, name+".json"), raw, 0600); e != nil {
				t.Fatal(e)
			}
			if e = os.WriteFile(filepath.Join(output, name+".process.json"), report.ProcessReport, 0600); e != nil {
				t.Fatal(e)
			}
		}
	}
	evidence, _ := json.MarshalIndent(map[string]any{"completed": completed, "published": published, "runs": runs, "expected": expected, "turns": turns, "seconds": time.Since(began).Seconds(), "production_touched": false, "state_directory": state}, "", "  ")
	os.WriteFile(filepath.Join(c.Root, "cohort-worker-evidence.json"), evidence, 0600)
	if completed != expected || published != expected || runs != expected {
		t.Fatalf("整批未达标：完成%d 发布%d Run%d；需要%d/%d/%d", completed, published, runs, expected, expected, expected)
	}
}
