package zhiyongli

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func reviewedRuleFixture(t *testing.T) reviewedRegistration {
	t.Helper()
	policy := "zhiyongli-decision-policy-20261210.12"
	raw, err := candidateRegisteredPolicy(policy)
	if err != nil {
		t.Fatal(err)
	}
	value, _ := candidateMap(raw)
	sha, _ := candidateHash(value)
	rule := reviewedRegistration{ID: "reviewed:fixture-v1", Candidate: "zhiyongli-evidence-candidate-20261210.113", Policy: policy, PolicySHA: sha, Implementation: strings.Repeat("a", 64), Parent: QualityProcessRule, EmptyFiles: map[string]string{}}
	for _, name := range []string{"candidate_run.py", "candidate_agent.py", "candidate_protocol.py", "candidate_decision.py", "assessment_support.py", "quality_agent.py", "quality_rule.py", "task_quality_scores.py"} {
		rule.EmptyFiles[name] = strings.Repeat("b", 64)
	}
	return rule
}

func writeReviewedRegistry(t *testing.T, rule reviewedRegistration) string {
	t.Helper()
	filename := filepath.Join(t.TempDir(), "registry.json")
	raw, _ := json.Marshal(map[string]any{"schema_version": 1, "rules": []reviewedRegistration{rule}})
	if err := os.WriteFile(filename, raw, 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("ZHIYONGLI_REVIEWED_RULE_REGISTRY", filename)
	return filename
}

func TestReviewedRegistrationRequiresOptInAndRollbackKeepsOldIdentity(t *testing.T) {
	rule := reviewedRuleFixture(t)
	t.Setenv("ZHIYONGLI_REVIEWED_RULE_REGISTRY", "")
	t.Setenv("ZHIYONGLI_REVIEW_PLAN", "")
	if IsProcessRule(rule.ID) {
		t.Fatal("没有登记不能接受新规则")
	}
	if selected, err := planRuleForPeriod("2026-12-14"); err != nil || selected != QualityProcessRule {
		t.Fatal("默认周期规则改变", selected, err)
	}
	writeReviewedRegistry(t, rule)
	t.Setenv("ZHIYONGLI_REVIEW_PLAN", rule.ID)
	t.Setenv("ZHIYONGLI_PLAN_EFFECTIVE_WEEK", "2026-12-14")
	for period, want := range map[string]string{"2026-12-07": QualityProcessRule, "2026-12-14": rule.ID, "2026-12-01": QualityProcessRule} {
		if selected, err := planRuleForPeriod(period); err != nil || selected != want {
			t.Fatal("周期生效边界错误", period, selected, err)
		}
	}
	t.Setenv("ZHIYONGLI_REVIEW_PLAN", "")
	if selected, err := planRuleForPeriod("2026-12-21"); err != nil || selected != QualityProcessRule || !IsProcessRule(rule.ID) {
		t.Fatal("回退只停止未来选择，不能改绑已有规则", selected, err)
	}
}

func TestReviewedRegistrationRejectsChangedPolicyAndMissingImplementation(t *testing.T) {
	for _, change := range []func(*reviewedRegistration){
		func(r *reviewedRegistration) { r.PolicySHA = strings.Repeat("c", 64) },
		func(r *reviewedRegistration) { delete(r.EmptyFiles, "candidate_run.py") },
		func(r *reviewedRegistration) { r.Parent = "unregistered-parent" },
	} {
		rule := reviewedRuleFixture(t)
		change(&rule)
		writeReviewedRegistry(t, rule)
		if _, err := registeredReviewedRule(rule.ID); err == nil {
			t.Fatal("未核政策或实现被接受")
		}
	}
}

func TestReviewedPrivateProofCannotEscapeRootOrFollowLinks(t *testing.T) {
	root, outside := t.TempDir(), t.TempDir()
	t.Setenv("ZHIYONGLI_REVIEWED_STATE_ROOT", root)
	if err := os.WriteFile(filepath.Join(root, "proof.json"), []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := reviewedProofFile("proof.json"); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(outside, filepath.Join(root, "link")); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{"../proof.json", "/proof.json", "link/proof.json", "./proof.json", "missing.json"} {
		if _, err := reviewedProofFile(path); err == nil {
			t.Fatal("不安全核验定位被接受", path)
		}
	}
}

func TestReviewedPublicationReplaysCredentialAndNULRepairs(t *testing.T) {
	secret := "sk-abcdefghijklmnopqrstuv"
	original, _ := reviewedSealMap(map[string]any{"version": "fixture", "summary": "说明 " + secret + "\x00保留", "calculation": map[string]any{"score": "82.0"}})
	redacted, _ := reviewedJSONMap(original)
	redacted["summary"] = "说明 [凭证已隐藏]\x00保留"
	redacted["publication_redactions"] = map[string]any{"version": "credential-display-redaction-20261130.1", "source_report_sha256": original["sha256"], "fields": []any{map[string]any{"path": "/summary", "spans": [][]int{{3, 3 + len([]rune(secret))}}, "source_text_sha256": reviewedTextSHA("说明 " + secret + "\x00保留")}}}
	redacted, _ = reviewedSealMap(redacted)
	declared, _ := reviewedJSONMap(redacted)
	declared["summary"] = "说明 [凭证已隐藏]␀保留"
	declared["publication_repairs"] = map[string]any{"version": "publication-compat-20261205.1", "source_report_sha256": redacted["sha256"], "fields": []any{map[string]any{"path": "/summary", "kind": "visible_nul", "count": 1, "source_text_sha256": reviewedTextSHA("说明 [凭证已隐藏]\x00保留")}}}
	declared, _ = reviewedSealMap(declared)
	if _, err := reviewedPublishedReport(original, declared); err != nil {
		t.Fatal(err)
	}
	changed, _ := reviewedJSONMap(declared)
	changed["calculation"].(map[string]any)["score"] = "85.0"
	changed, _ = reviewedSealMap(changed)
	if _, err := reviewedPublishedReport(original, changed); err == nil {
		t.Fatal("重签摘要不能改变原分数")
	}
	bad, _ := reviewedJSONMap(declared)
	bad["publication_redactions"].(map[string]any)["fields"].([]any)[0].(map[string]any)["spans"] = [][]int{{0, 2}}
	bad, _ = reviewedSealMap(bad)
	if _, err := reviewedPublishedReport(original, bad); err == nil {
		t.Fatal("不能以隐藏凭证为名删改一般判断文字")
	}
}

func TestReviewedFormalPythonFixture(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_REVIEWED_FORMAL_FIXTURE")
	if filename == "" {
		t.Skip("未指定实际Python封装夹具")
	}
	raw, err := os.ReadFile(filename)
	var bundle Bundle
	if err != nil || json.Unmarshal(raw, &bundle) != nil || len(bundle.Reports) != 1 {
		t.Fatal("实际Python封装不可读", err)
	}
	r := bundle.Reports[0]
	if err := r.Validate(); err != nil {
		t.Fatal("Python封装未通过独立Go准入", err)
	}
	var report map[string]any
	json.Unmarshal(r.ProcessReport, &report)
	locator := report["reviewed_execution"].(map[string]any)
	for key, wrong := range map[string]string{"proof_path": "../outside.json", "proof_sha256": strings.Repeat("d", 64), "registration_sha256": strings.Repeat("e", 64)} {
		original := locator[key]
		locator[key] = wrong
		value, _ := reviewedSealMap(report)
		r.ProcessReport, _ = json.Marshal(value)
		if r.Validate() == nil {
			t.Fatal("重签报告摘要不能伪造核验文件绑定", key)
		}
		locator[key] = original
	}
	t.Logf("verified_proof_sha256=%s", locator["proof_sha256"])
}
