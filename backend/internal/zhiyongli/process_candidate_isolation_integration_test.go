//go:build integration

package zhiyongli

import (
	"context"
	"strings"
	"testing"
)

// 合成事务夹具只验证隔离、拒绝及恢复，不证明候选的真实语义或正式接入。
func candidateIsolationBaseline(t *testing.T) (*Store, Result, int64, int64) {
	t.Helper()
	s := testStore(t)
	preparePlanStore(t, s)
	r, body := qualityResult(t)
	r.UserEmail = "person@example.test"
	body["source"].(map[string]any)["user_id"] = "2"
	sealFormal(t, &r, body)
	jobs, err := s.StartJobs(context.Background(), StartJobs{UserIDs: []int64{2}, PeriodType: r.PeriodType, PeriodStart: r.PeriodStart, RulesVersion: QualityProcessRule}, 1)
	if err != nil || len(jobs) != 1 {
		t.Fatal("合成正式作业创建失败", jobs, err)
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", jobs[0].ID); err != nil {
		t.Fatal(err)
	}
	run, err := s.ImportJob(context.Background(), jobs[0].ID, Bundle{SchemaVersion: 1, SourceName: "synthetic-isolation-baseline", Reports: []Result{r}})
	if err != nil {
		t.Fatal(err)
	}
	var reportID int64
	if err = s.db.QueryRow("SELECT id FROM zhiyongli_reports WHERE run_id=$1 AND publication_status='published'", run.ID).Scan(&reportID); err != nil {
		t.Fatal(err)
	}
	return s, r, jobs[0].ID, reportID
}

func candidateIsolationSnapshot(t *testing.T, s *Store) string {
	t.Helper()
	var parts []string
	for _, table := range []string{"zhiyongli_runs", "zhiyongli_reports", "zhiyongli_evidence", "zhiyongli_jobs"} {
		var rows string
		// 表名均为本测试声明的常量；对全部业务行及正文排序取快照，不只比较数量。
		if err := s.db.QueryRow("SELECT COALESCE(jsonb_agg(to_jsonb(r) ORDER BY to_jsonb(r)::text),'[]'::jsonb)::text FROM " + table + " r").Scan(&rows); err != nil {
			t.Fatal(err)
		}
		parts = append(parts, table+":"+rows)
	}
	return strings.Join(parts, "\n")
}

func TestCandidateRejectionPreservesPublishedReportAndRunningJob(t *testing.T) {
	s, formal, jobID, _ := candidateIsolationBaseline(t)
	candidate, body := candidateVerificationFixture(t)
	candidate.UserEmail = formal.UserEmail
	body["source"].(map[string]any)["user_id"] = "2"
	version := "zhiyongli-evidence-candidate-20261208.79"
	candidate.PolicyVersions.Scale, candidate.PolicyVersions.Rules = version, version
	body["version"] = version
	body["candidate_protocol"].(map[string]any)["version"] = version
	rule := body["rule"].(map[string]any)
	rule["rule_id"] = version
	rule["sha256"], _ = candidateHash(rule)
	sealFormal(t, &candidate, body)
	if err := candidate.VerifyCandidateCalculation(); err != nil {
		t.Fatal("夹具必须先通过候选独立计算校验，不能以损坏输入代替隔离验证", err)
	}
	if candidate.Validate() == nil {
		t.Fatal("独立计算核验不能授予正式导入资格")
	}
	before := candidateIsolationSnapshot(t, s)
	for _, reports := range [][]Result{{candidate}, {formal, candidate}, {candidate, formal}} {
		if _, err := s.Import(context.Background(), Bundle{SchemaVersion: 1, SourceName: "synthetic-candidate-must-not-import", Reports: reports}, 1); err == nil {
			t.Fatal("候选或混合结果包被正式入口接受")
		}
		if candidateIsolationSnapshot(t, s) != before {
			t.Fatal("拒绝候选后，报告、证据、接入记录或作业状态发生变化")
		}
	}
	if _, err := s.ImportJob(context.Background(), jobID, Bundle{SchemaVersion: 1, SourceName: "synthetic-candidate-job-rejected", Reports: []Result{candidate}}); err == nil {
		t.Fatal("旧规则作业接受了研究候选")
	}
	if candidateIsolationSnapshot(t, s) != before {
		t.Fatal("作业接入拒绝后未保持原冻结状态")
	}
}

func TestFormalPublicationFailureRecoversSameRunAndRevision(t *testing.T) {
	s, formal, jobID, oldID := candidateIsolationBaseline(t)
	ctx := context.Background()
	if _, err := s.db.Exec("UPDATE zhiyongli_jobs SET state='completed' WHERE id=$1", jobID); err != nil {
		t.Fatal(err)
	}
	recheck, err := s.StartReportRecheck(ctx, oldID, 1)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec("UPDATE zhiyongli_jobs SET state='running' WHERE id=$1", recheck.ID); err != nil {
		t.Fatal(err)
	}
	var originalBody string
	if err = s.db.QueryRow("SELECT body::text FROM zhiyongli_reports WHERE id=$1", oldID).Scan(&originalBody); err != nil {
		t.Fatal(err)
	}
	if _, err = s.db.Exec(`CREATE FUNCTION reject_synthetic_publication() RETURNS trigger LANGUAGE plpgsql AS $$
	BEGIN IF NEW.publication_status='published' AND OLD.publication_status='draft' THEN
	RAISE EXCEPTION 'synthetic_publication_failure'; END IF; RETURN NEW; END $$;
	CREATE TRIGGER synthetic_publication_failure BEFORE UPDATE ON zhiyongli_reports
	FOR EACH ROW EXECUTE FUNCTION reject_synthetic_publication()`); err != nil {
		t.Fatal(err)
	}
	bundle := Bundle{SchemaVersion: 1, SourceName: "synthetic-recovery-no-new-assessment", Reports: []Result{formal}}
	if _, err = s.ImportJob(ctx, recheck.ID, bundle); err == nil || !strings.Contains(err.Error(), "synthetic_publication_failure") {
		t.Fatal("没有观察到预设的真实数据库发布故障", err)
	}
	var revision, runID int64
	if err = s.db.QueryRow("SELECT revision,run_id FROM zhiyongli_reports WHERE publication_status='draft'").Scan(&revision, &runID); err != nil || revision != 2 {
		t.Fatal("接入已完成后应保留同一待发布修订", err)
	}
	var oldStatus, savedBody string
	if err = s.db.QueryRow("SELECT publication_status,body::text FROM zhiyongli_reports WHERE id=$1", oldID).Scan(&oldStatus, &savedBody); err != nil || oldStatus != "published" || savedBody != originalBody {
		t.Fatal("发布事务失败不能撤下或改写原正式报告", err)
	}
	if _, err = s.db.Exec("DROP TRIGGER synthetic_publication_failure ON zhiyongli_reports; DROP FUNCTION reject_synthetic_publication()"); err != nil {
		t.Fatal(err)
	}
	// 重建Store模拟无内存回执的调用方；依数据库及同一包摘要恢复，不重新评审。
	restored := NewStore(s.db)
	for range 2 {
		run, err := restored.ImportJob(ctx, recheck.ID, bundle)
		if err != nil || run.ID != runID {
			t.Fatal("发布故障恢复产生新Run或不能复用原包", run, err)
		}
	}
	var reports, runs, published, superseded int
	if err = s.db.QueryRow(`SELECT count(*),count(*) FILTER(WHERE publication_status='published'),
	count(*) FILTER(WHERE publication_status='superseded') FROM zhiyongli_reports`).Scan(&reports, &published, &superseded); err != nil || reports != 2 || published != 1 || superseded != 1 {
		t.Fatal("重复接入或发布产生重复修订", reports, published, superseded, err)
	}
	if err = s.db.QueryRow("SELECT count(*) FROM zhiyongli_runs").Scan(&runs); err != nil || runs != 2 {
		t.Fatal("恢复后接入次数不幂等", runs, err)
	}
	if err = s.db.QueryRow("SELECT body::text FROM zhiyongli_reports WHERE id=$1", oldID).Scan(&savedBody); err != nil || savedBody != originalBody {
		t.Fatal("历史报告正文被恢复流程覆盖", err)
	}
	var linked int64
	if err = s.db.QueryRow("SELECT recheck_run_id FROM zhiyongli_jobs WHERE id=$1", recheck.ID).Scan(&linked); err != nil || linked != runID {
		t.Fatal("原作业与恢复Run关联不符", err)
	}
}
