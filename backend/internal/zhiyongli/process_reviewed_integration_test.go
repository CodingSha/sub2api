//go:build integration

package zhiyongli

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/Wei-Shaw/sub2api/migrations"
)

func TestReviewedPythonZeroImportsAndRecoversInIsolatedPostgres(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_REVIEWED_FORMAL_FIXTURE")
	if filename == "" {
		t.Skip("未指定实际零来源封装夹具")
	}
	raw, err := os.ReadFile(filename)
	var bundle Bundle
	if err != nil || json.Unmarshal(raw, &bundle) != nil || len(bundle.Reports) != 1 {
		t.Fatal("实际封装夹具不可读", err)
	}
	r := bundle.Reports[0]
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	var body qualityProcessBody
	if json.Unmarshal(r.ProcessReport, &body) != nil || body.Execution.Runtime != "source_empty" || body.Execution.Requests != 0 {
		t.Fatal("本用例必须使用真实零来源程序结果，不模拟有分模型评审")
	}
	uid, err := strconv.ParseInt(body.Source.UserID, 10, 64)
	if err != nil || uid <= 1 {
		t.Fatal("零来源夹具须为明确普通账户", err)
	}
	if uid == 2 {
		t.Fatal("须使用与旧 PMJE 基线不同的普通账户")
	}
	s, _, pmjeJob, pmjeReport := candidateIsolationBaseline(t)
	baseline := func() string {
		t.Helper()
		var snapshot string
		if err := s.db.QueryRow(`SELECT jsonb_build_array(to_jsonb(j),to_jsonb(r),to_jsonb(p),
			(SELECT jsonb_agg(to_jsonb(e) ORDER BY e.item_code,e.evidence_key) FROM zhiyongli_evidence e WHERE e.report_id=p.id))::text
			FROM zhiyongli_reports p JOIN zhiyongli_runs r ON r.id=p.run_id CROSS JOIN zhiyongli_jobs j
			WHERE j.id=$1 AND p.id=$2 AND p.publication_status='published'`, pmjeJob, pmjeReport).Scan(&snapshot); err != nil {
			t.Fatal(err)
		}
		return snapshot
	}
	before := baseline()
	migration, err := migrations.FS.ReadFile("255_zhiyongli_reviewed_rechecks.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec(string(migration)); err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec(`INSERT INTO users(id,email,role) VALUES($1,$2,'user')
        ON CONFLICT(id) DO UPDATE SET email=EXCLUDED.email,role='user'`, uid, r.UserEmail); err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	t.Setenv("ZHIYONGLI_REVIEW_PLAN", r.PolicyVersions.Rules)
	t.Setenv("ZHIYONGLI_PLAN_EFFECTIVE_WEEK", "2026-11-30")
	if selected, err := planRuleForPeriod(r.PeriodStart); err != nil || selected != r.PolicyVersions.Rules {
		t.Fatal("未选中登记规则", err)
	}
	z := time.FixedZone("CST", 8*3600)
	start, err := time.ParseInLocation("2006-01-02", r.PeriodStart, z)
	if err != nil || r.PeriodType != "week" {
		t.Fatal("需要完整周来源", err)
	}
	ready, err := processReady(start, start.AddDate(0, 0, 7))
	if err != nil || ready.IsZero() {
		t.Fatal("缺少实际工作周封口时间", err)
	}
	config := ScheduleConfig{Version: 4, Enabled: true, FirstWeek: r.PeriodStart, FirstMonth: "2026-12-01", ActorID: 1}
	target := []PreparationTarget{{UserID: uid, UserEmail: r.UserEmail}}
	early, err := s.scheduleWorktime(ctx, config, ready.Add(-time.Second), target)
	if err != nil || len(early.Jobs) != 0 || early.ProcessPreparation == nil || early.ProcessPreparation.RulesVersions["week"] != r.PolicyVersions.Rules {
		t.Fatal("封口前只能准备，不能生成正式作业", err)
	}
	due, err := s.scheduleWorktime(ctx, config, ready, target)
	jobs := due.Jobs
	if err != nil || len(jobs) != 1 || jobs[0].RulesVersion != r.PolicyVersions.Rules || jobs[0].ScopeKey != ProcessWorktimeVersion+":"+r.PolicyVersions.Rules {
		t.Fatal("工作时段调度未选中登记规则", err)
	}
	again, err := s.scheduleWorktime(ctx, config, ready.Add(time.Minute), target)
	if err != nil || len(again.Jobs) != 1 || again.Jobs[0].ID != jobs[0].ID {
		t.Fatal("重复调度未复用原作业", err)
	}
	if os.Getenv("ZHIYONGLI_TEST_RESIDENT") == "1" {
		t.Setenv("ZHIYONGLI_REVIEWED_STATE_ROOT", "/input/worker")
		checkResidentDelivery(t, s, jobs[0].ID)
		if baseline() != before {
			t.Fatal("新规则接入改变了旧 PMJE 结果")
		}
		t.Log("resident_import_recovered pmje_unchanged")
		return
	}
	if os.Getenv("ZHIYONGLI_TEST_SCHEDULE_EXPORT") == "1" {
		raw, err := json.Marshal(jobs[0])
		if err != nil {
			t.Fatal(err)
		}
		fmt.Printf("scheduled_job=%s\n", raw)
		// 等待独立 Worker 的原子交付，只读挂载，超时不能回退到旧夹具。
		expires := time.Now().Add(90 * time.Second)
		for {
			data, err := os.ReadFile("/input/worker/bundle.json")
			if errors.Is(err, os.ErrNotExist) && time.Now().Before(expires) {
				time.Sleep(200 * time.Millisecond)
				continue
			}
			var delivered Bundle
			if err != nil || json.Unmarshal(data, &delivered) != nil || !reflect.DeepEqual(delivered, bundle) {
				t.Fatal("调度后独立执行的结果与冻结零来源不一致", err)
			}
			t.Setenv("ZHIYONGLI_REVIEWED_STATE_ROOT", "/input/worker")
			if err := delivered.Reports[0].Validate(); err != nil {
				t.Fatal("Worker 交接证明不符", err)
			}
			bundle = delivered
			break
		}
		t.Log("v4: before_close_preparation_only duplicate_job_reused worker_handoff_verified")
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", jobs[0].ID); err != nil {
		t.Fatal(err)
	}
	first, err := s.ImportJob(ctx, jobs[0].ID, bundle)
	if err != nil {
		t.Fatal("真实零来源封装未通过正式事务", err)
	}
	var oldID int64
	var oldBody string
	if err = s.db.QueryRow("SELECT id,body::text FROM zhiyongli_reports WHERE run_id=$1 AND publication_status='published'", first.ID).Scan(&oldID, &oldBody); err != nil {
		t.Fatal(err)
	}
	// 调用方重启后仍由同一内容包恢复，不生成新的接入记录。
	if again, err := NewStore(s.db).ImportJob(ctx, jobs[0].ID, bundle); err != nil || again.ID != first.ID {
		t.Fatal("新规则同包接入不幂等", again, err)
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='completed' WHERE id=$1", jobs[0].ID); err != nil {
		t.Fatal(err)
	}
	recheck, err := s.StartReportRecheck(ctx, oldID, 1)
	if err != nil || recheck.RulesVersion != r.PolicyVersions.Rules {
		t.Fatal("复评改绑了已经登记的规则", err)
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", recheck.ID); err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec(`CREATE FUNCTION reject_reviewed_publication() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN IF NEW.publication_status='published' AND OLD.publication_status='draft' THEN
        RAISE EXCEPTION 'reviewed_publication_failure'; END IF; RETURN NEW; END $$;
        CREATE TRIGGER reviewed_publication_failure BEFORE UPDATE ON zhiyongli_reports
        FOR EACH ROW EXECUTE FUNCTION reject_reviewed_publication()`); err != nil {
		t.Fatal(err)
	}
	if _, err = s.ImportJob(ctx, recheck.ID, bundle); err == nil || !strings.Contains(err.Error(), "reviewed_publication_failure") {
		t.Fatal("没有观察到隔离数据库的预设发布故障", err)
	}
	var pendingRun int64
	if err = s.db.QueryRow("SELECT run_id FROM zhiyongli_reports WHERE publication_status='draft'").Scan(&pendingRun); err != nil {
		t.Fatal("事务故障后未保留原待发布修订", err)
	}
	var unchanged string
	if err = s.db.QueryRow("SELECT body::text FROM zhiyongli_reports WHERE id=$1 AND publication_status='published'", oldID).Scan(&unchanged); err != nil || unchanged != oldBody {
		t.Fatal("发布故障改动了原正式报告", err)
	}
	if _, err = s.db.Exec("DROP TRIGGER reviewed_publication_failure ON zhiyongli_reports; DROP FUNCTION reject_reviewed_publication()"); err != nil {
		t.Fatal(err)
	}
	for range 2 {
		if restored, err := NewStore(s.db).ImportJob(ctx, recheck.ID, bundle); err != nil || restored.ID != pendingRun {
			t.Fatal("恢复产生了新的Run或不能发布原修订", restored, err)
		}
	}
	var total, published, superseded int
	if err = s.db.QueryRow(`SELECT count(*),count(*) FILTER(WHERE publication_status='published'),
        count(*) FILTER(WHERE publication_status='superseded') FROM zhiyongli_reports WHERE user_id=$1`, uid).Scan(&total, &published, &superseded); err != nil || total != 2 || published != 1 || superseded != 1 {
		t.Fatal("恢复或重入产生了多份正式结果", total, published, superseded, err)
	}
	t.Setenv("ZHIYONGLI_REVIEW_PLAN", "")
	if selected, err := planRuleForPeriod(r.PeriodStart); err != nil || selected != QualityProcessRule {
		t.Fatal("停止选择新规则后不能回退到原默认规则", selected, err)
	}
	if !IsProcessRule(r.PolicyVersions.Rules) {
		t.Fatal("停止选择不应使原规则或已发布报告失效")
	}
	if baseline() != before {
		t.Fatal("接入、恢复或回退改写了旧 PMJE")
	}
	t.Log("reviewed: positive_integration idempotent_reentry recovery rollback pmje_unchanged")
}

// 仅在断网测试库内丢弃第一次成功回执，检验 Worker 能用原包恢复正式发布。
func checkResidentDelivery(t *testing.T, s *Store, id int64) {
	t.Helper()
	runs := make(chan Run, 2)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var b Bundle
		if r.Method != http.MethodPost || r.URL.Path != fmt.Sprintf("/api/v1/internal/zhiyongli/jobs/%d/import", id) || json.NewDecoder(r.Body).Decode(&b) != nil {
			http.Error(w, "invalid test request", http.StatusBadRequest)
			return
		}
		result, err := s.ImportJob(r.Context(), id, b)
		if err != nil {
			t.Errorf("接入失败: %v", err)
			http.Error(w, "import failed", http.StatusConflict)
			return
		}
		select {
		case runs <- result:
		default:
			t.Error("意外重复接入")
			return
		}
		if len(runs) == 1 {
			http.Error(w, "lost receipt", http.StatusServiceUnavailable)
			return
		}
		json.NewEncoder(w).Encode(result)
	}))
	defer server.Close()
	fmt.Printf("resident_endpoint=%s\n", server.URL)
	deadline := time.Now().Add(75 * time.Second)
	for {
		var state string
		if err := s.db.QueryRow(`SELECT state FROM zhiyongli_jobs WHERE id=$1`, id).Scan(&state); err != nil {
			t.Fatal(err)
		}
		if state == "completed" {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("等待 Worker 超时", state)
		}
		time.Sleep(150 * time.Millisecond)
	}
	if len(runs) != 2 {
		t.Fatal("必须验证两次接入")
	}
	first, second := <-runs, <-runs
	var count int
	if first.ID <= 0 || first.ID != second.ID || first.Digest != second.Digest ||
		s.db.QueryRow(`SELECT count(*) FROM zhiyongli_reports WHERE run_id=$1 AND publication_status='published'`, first.ID).Scan(&count) != nil || count != 1 {
		t.Fatal("恢复后未保持唯一发布结果")
	}
}
