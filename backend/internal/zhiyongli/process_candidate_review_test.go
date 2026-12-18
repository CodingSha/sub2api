package zhiyongli

import (
	"encoding/json"
	"fmt"
	"os"
	"path"
	"strings"
	"testing"
)

func TestReviewedWindowPauseRequiresBoundContinuation(t *testing.T) {
	const version = "zhiyongli-evidence-candidate-20261210.116"
	for _, n := range []int{0, 3} {
		state, sent, used := "paused", false, 29+n
		if n == 0 {
			state = "needs_review"
		}
		sha, next := strings.Repeat("a", 64), strings.Repeat("b", 64)
		p := &reviewedWindowPause{&sent, &n, &used, sha, sha, sha, next}
		files := map[string]string{"a/run-state.json": sha, "a/events.ndjson": sha, "b/resume-parent.json": sha,
			fmt.Sprintf("a/assistant-%d.json", n+1): sha, "a/review-required.json": sha}
		valid := func(s, child string, cumulative int) bool {
			return validReviewedWindowPause(p, version, s, "a", child, "b", n, cumulative, files)
		}
		if !valid(state, next, used) || valid(state, "", used) || valid(state, next, used+1) || valid("completed", next, used) {
			t.Fatal("暂停终态、后继或累计数校验错误")
		}
		sent = true
		if valid(state, next, used) {
			t.Fatal("接受了已发送的请求")
		}
		sent = false
		files[fmt.Sprintf("a/request-%d.json", n+1)] = sha
		if valid(state, next, used) {
			t.Fatal("接受了多余请求原件")
		}
	}
}

func TestReviewedDisagreementsAreCompleteButCannotUseAgreementAdmission(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_DISAGREEMENT_EVIDENCE_FIXTURE")
	if filename == "" {
		t.Skip("未指定已有完整复核证据；故障注入不作为新模型判断")
	}
	raw, err := os.ReadFile(filename)
	if err != nil || VerifyReviewedCandidateEvidence(raw) != nil {
		t.Fatal("原完整复核证据须先通过既有入口", err)
	}
	base, _ := candidateMap(raw)
	base["state"] = "reviewed_disagreements_verified"
	review := base["independent_review"].(map[string]any)
	review["status"] = "needs_review"
	findings := review["findings"].([]any)
	var chosen map[string]any
	for _, row := range findings {
		finding := row.(map[string]any)
		if strings.HasPrefix(finding["target_id"].(string), "observation:") {
			chosen = finding
			break
		}
	}
	if chosen == nil {
		t.Fatal("夹具没有判据目标")
	}
	chosen["verdict"] = "uncertain"
	review["conflicts"] = []any{chosen["target_id"]}
	seal := func(value map[string]any) []byte {
		value["sha256"], _ = candidateHash(value)
		raw, _ := json.Marshal(value)
		return raw
	}
	good := seal(base)
	if verifyCandidateReviewEvidence(good, true) != nil || VerifyReviewedCandidateEvidence(good) == nil {
		t.Fatal("完整但有分歧的证明只可进入后续裁定，不能伪装无分歧")
	}
	for _, change := range []func(map[string]any){
		func(v map[string]any) { v["independent_review"].(map[string]any)["conflicts"] = []any{} },
		func(v map[string]any) {
			r := v["independent_review"].(map[string]any)
			r["conflicts"] = []any{chosen["target_id"], chosen["target_id"]}
		},
		func(v map[string]any) {
			r := v["independent_review"].(map[string]any)
			r["findings"] = r["findings"].([]any)[1:]
		},
		func(v map[string]any) {
			for _, row := range v["independent_review"].(map[string]any)["findings"].([]any) {
				f := row.(map[string]any)
				if f["target_id"] == chosen["target_id"] {
					f["comparison_status"] = "disagreed"
				}
			}
		},
		func(v map[string]any) {
			r := v["independent_review"].(map[string]any)
			for _, row := range r["findings"].([]any) {
				f := row.(map[string]any)
				if !strings.HasPrefix(f["target_id"].(string), "observation:") {
					f["verdict"] = "uncertain"
					r["conflicts"] = append(r["conflicts"].([]any), f["target_id"])
					return
				}
			}
			t.Fatal("夹具缺少来源或事实目标")
		},
	} {
		changed, _ := candidateMap(good)
		change(changed)
		if verifyCandidateReviewEvidence(seal(changed), true) == nil {
			t.Fatal("分歧证明不能删目标、藏分歧、伪造比较或混入来源分歧")
		}
	}
}

func TestReviewedTransportFailureKeepsUnknownCostAndRejectsUnboundRecovery(t *testing.T) {
	directory, nextDirectory, caseID := "/synthetic/failed", "/synthetic/continued", strings.Repeat("a", 64)
	nextContext, _ := planJSONHash(json.RawMessage(`"/synthetic/continued"`))
	files := map[string]string{}
	artifacts := map[string]string{path.Join(nextDirectory, "transport-recovery.json"): strings.Repeat("b", 64)}
	for _, name := range []string{"run-state.json", "manifest.json", "candidate-policy.json", "events.ndjson", "implementation-manifest.json", "request-2.json", "response-2.json", "assistant-2.json", "http-2.json", "http-body-2.bin", "http-body-2.json", "provider-tool-deltas-2.ndjson", "provider-tool-deltas-2.json"} {
		files[name], artifacts[path.Join(directory, name)] = strings.Repeat("c", 64), strings.Repeat("c", 64)
	}
	base := map[string]any{"version": "zhiyongli-no-local-submission-transport-recovery-20261210.1", "parent": directory,
		"case_id": caseID, "failed_request": 2, "http_status": 502, "cumulative_requests": 56, "tool_errors": 1,
		"local_tool_submission_absent": true, "failed_output_adopted": false, "upstream_generation_outcome": "unknown",
		"request_cost_conservatively_counted": true, "production_import_allowed": false, "files": files}
	seal := func(value map[string]any) *reviewedTransportFailure {
		raw, _ := json.Marshal(value)
		sha, _ := planJSONHash(raw)
		return &reviewedTransportFailure{Proof: raw, SHA: sha, Continuation: nextContext}
	}
	errors := 1
	check := func(p *reviewedTransportFailure) bool {
		return validReviewedTransportFailure("needs_receipt_review", directory, caseID, nextContext, nextDirectory, 2, 56, &errors, p, artifacts)
	}
	if !check(seal(base)) || check(nil) || validReviewedTransportFailure("completed", directory, caseID, nextContext, nextDirectory, 2, 56, &errors, seal(base), artifacts) {
		t.Fatal("失败必须有原失败证明，不能变更为完成")
	}
	for key, wrong := range map[string]any{"http_status": 401, "failed_request": 1, "cumulative_requests": 0, "tool_errors": 0,
		"local_tool_submission_absent": false, "failed_output_adopted": true, "upstream_generation_outcome": "completed",
		"request_cost_conservatively_counted": false, "production_import_allowed": true} {
		old := base[key]
		base[key] = wrong
		if check(seal(base)) {
			t.Fatal("重新签摘要不能追认错误恢复", key)
		}
		base[key] = old
	}
	changed := seal(base)
	changed.Continuation = strings.Repeat("d", 64)
	if check(changed) {
		t.Fatal("不能换恢复分支")
	}
	base["version"], base["http_status"], base["upstream_generation_outcome"] = "zhiyongli-no-local-submission-output-recovery-20261210.1", 200, "known_truncated"
	if check(seal(base)) || !validReviewedTransportFailure("output_limit", directory, caseID, nextContext, nextDirectory, 2, 56, &errors, seal(base), artifacts) {
		t.Fatal("纯推理截断须保留独立失败类型，不能伪装网络失败")
	}
	base["version"], base["http_status"], base["upstream_generation_outcome"] = "zhiyongli-no-local-submission-transport-recovery-20261210.1", 502, "unknown"
	delete(artifacts, path.Join(directory, "http-body-2.bin"))
	if check(seal(base)) {
		t.Fatal("失败原字节必须保留在执行证据中")
	}
}

func TestReviewedTransportFailureFromPython(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_TRANSPORT_ADMISSION_FIXTURE")
	if filename == "" {
		t.Skip("未指定Python原生执行链输入")
	}
	raw, err := os.ReadFile(filename)
	var value struct {
		State         string                    `json:"state"`
		Failure       *reviewedTransportFailure `json:"failure"`
		Directory     string                    `json:"directory"`
		Case          string                    `json:"case_id"`
		NextContext   string                    `json:"next_context"`
		NextDirectory string                    `json:"next_directory"`
		Requests      int                       `json:"requests"`
		Cumulative    int                       `json:"cumulative_requests"`
		Errors        int                       `json:"tool_errors"`
		Artifacts     map[string]string         `json:"artifacts"`
	}
	if err != nil || json.Unmarshal(raw, &value) != nil {
		t.Fatal("Python执行链输入无效", err)
	}
	if value.State == "" {
		value.State = "needs_receipt_review"
	}
	if !validReviewedTransportFailure(value.State, value.Directory, value.Case, value.NextContext, value.NextDirectory, value.Requests, value.Cumulative, &value.Errors, value.Failure, value.Artifacts) {
		t.Fatal("Python从原生链重新核验的失败恢复证明不能通过Go独立合同", err)
	}
}

func TestReviewedReviewContextBoundaryFromPythonSDK(t *testing.T) {
	raw, err := os.ReadFile("testdata/candidate-review-stage-boundary.json")
	if err != nil {
		t.Fatal(err)
	}
	var good reviewedStageBoundary
	if err := json.Unmarshal(raw, &good); err != nil || !validReviewedStageBoundary("stage_checkpoint", "candidate_independent_review", &good, 6, 80) {
		t.Fatal("实际Python SDK未发送边界应可跨语言核验", err)
	}
	for _, change := range []func(*reviewedStageBoundary){
		func(p *reviewedStageBoundary) { p.Version = "zhiyongli-stage-checkpoint-20261208.1" },
		func(p *reviewedStageBoundary) { yes := true; p.Sent = &yes },
		func(p *reviewedStageBoundary) { p.Cumulative = 0 },
		func(p *reviewedStageBoundary) { p.After = p.Before },
		func(p *reviewedStageBoundary) { p.After["item_code"] = "Q1" },
		func(p *reviewedStageBoundary) { p.After["extra"] = "unexpected" },
		func(p *reviewedStageBoundary) { delete(p.Files, "candidate-review-staged.json") },
	} {
		var changed reviewedStageBoundary
		if err := json.Unmarshal(raw, &changed); err != nil {
			t.Fatal(err)
		}
		change(&changed)
		if validReviewedStageBoundary("stage_checkpoint", "candidate_independent_review", &changed, 6, 80) {
			t.Fatal("错误版本、在途、清零、未变阶段或篡改范围不得通过")
		}
	}
	if validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", &good, 6, 80) {
		t.Fatal("复核边界不能冒充初评边界")
	}
}

func TestReviewedReviewContextNullMetadata(t *testing.T) {
	raw := `{"name":"review_context","kind":"group","task_id":null,"item_code":null}`
	var stage map[string]string
	if err := json.Unmarshal([]byte(raw), &stage); err != nil {
		t.Fatal(err)
	}
	no := false
	proof := &reviewedStageBoundary{Version: "zhiyongli-review-checkpoint-20261209.1", Sent: &no,
		Before: stage, After: map[string]string{"name": "review_finish"}, Requests: 1, Cumulative: 81,
		Files: map[string]string{"candidate-review-input.json": strings.Repeat("a", 64), "candidate-review-staged.json": strings.Repeat("b", 64)}}
	if !validReviewedStageBoundary("stage_checkpoint", "candidate_independent_review", proof, 1, 81) {
		t.Fatal("非任务目标的显式null应保留其无任务含义")
	}
}

func TestReviewedDimensionBoundaryFromPythonSDK(t *testing.T) {
	raw, err := os.ReadFile("testdata/candidate-review-dimension-boundary.json")
	if err != nil {
		t.Fatal(err)
	}
	var proof reviewedStageBoundary
	if err := json.Unmarshal(raw, &proof); err != nil ||
		!validReviewedStageBoundary("stage_checkpoint", "candidate_independent_review", &proof, 3, 3) {
		t.Fatal("SDK一次保存同维度六判据后的未发送边界应可核验", err)
	}
	if proof.Before["item_code"] != "P1" || proof.After["item_code"] != "M1" {
		t.Fatal("实际SDK夹具须保持从P维度到M维度的边界")
	}
}

func TestReviewedSearchSharedMetadataPreservesExplicitValues(t *testing.T) {
	raw := json.RawMessage(`{"span_columns":["span_id","start","end","text"],"record_defaults":{"kind":"tool_result","protocol_role":"tool"},"records":[{"event_id":"r1"},{"event_id":"r2","kind":"text","context_only":true}]}`)
	rows, err := reviewedSearchRecords(raw)
	if err != nil || len(rows) != 2 || rows[0].Kind != "tool_result" || rows[1].Kind != "text" || !rows[1].ContextOnly || rows[0].ContextOnly {
		t.Fatal("共享字段展开或单条显式值优先失效", rows, err)
	}
	plain, err := reviewedSearchRecords(json.RawMessage(`{"records":[{"event_id":"r1","kind":"tool_result"}]}`))
	if err != nil || len(plain) != 1 || plain[0] != rows[0] {
		t.Fatal("原非压缩来源应继续可核", plain, err)
	}
	for _, invalidRaw := range []string{
		`{"record_defaults":{"kind":"tool_result"},"records":[{"event_id":"r1"}]}`,
		`{"span_columns":["wrong"],"records":[]}`,
		`{"span_columns":["span_id","start","end","text"],"record_defaults":{"event_id":"r1"},"records":[{}]}`,
		`{"span_columns":["span_id","start","end","text"],"record_defaults":{"context_only":false},"records":[{"event_id":"r1"}]}`,
		`{"span_columns":["span_id","start","end","text"],"record_defaults":null,"records":[]}`,
		`{"records":[null]}`,
	} {
		if _, err := reviewedSearchRecords(json.RawMessage(invalidRaw)); err == nil {
			t.Fatal("不应接受缺声明、错误列或共享来源身份", invalidRaw)
		}
	}
}

func TestReviewedTimeBoundaryCannotHideInflightOrResetBudget(t *testing.T) {
	no := false
	good := &reviewedTimeBoundary{Version: "zhiyongli-request-boundary-20261207.1", Policy: "checkpoint_before_request", Sent: &no, Limit: 1000, Elapsed: 1001, Requests: 3, Cumulative: 55}
	if !validReviewedTimeBoundary("time_budget_exhausted", good, 3, 55) || !validReviewedTimeBoundary("completed", nil, 3, 55) {
		t.Fatal("已收口边界及原完成状态应有效")
	}
	if validReviewedTimeBoundary("time_budget_exhausted", nil, 3, 55) || validReviewedTimeBoundary("completed", good, 3, 55) {
		t.Fatal("不能缺少边界或将时限证明冒充完成")
	}
	for _, mutate := range []func(*reviewedTimeBoundary){
		func(v *reviewedTimeBoundary) { yes := true; v.Sent = &yes },
		func(v *reviewedTimeBoundary) { v.Sent = nil },
		func(v *reviewedTimeBoundary) { v.Cumulative = 0 },
		func(v *reviewedTimeBoundary) { v.Requests = 0 },
		func(v *reviewedTimeBoundary) { v.Elapsed = 999 },
		func(v *reviewedTimeBoundary) { v.Policy = "abort" },
		func(v *reviewedTimeBoundary) { v.Limit = 1800001 },
	} {
		changed := *good
		mutate(&changed)
		if validReviewedTimeBoundary("time_budget_exhausted", &changed, 3, 55) {
			t.Fatal("在途、缺声明、改时限或清零用量不能通过")
		}
	}
}

func TestReviewedBusinessStageBoundaryRequiresChangedStageAndUnsentRequest(t *testing.T) {
	no := false
	good := &reviewedStageBoundary{Version: "zhiyongli-stage-checkpoint-20261208.1", Sent: &no,
		Before: map[string]string{"name": "claims", "task_id": "t1"}, After: map[string]string{"name": "grades", "task_id": "t1"}, Requests: 3, Cumulative: 55,
		Files: map[string]string{"candidate-selection.json": strings.Repeat("a", 64), "task-agent-staged.json": strings.Repeat("b", 64)}}
	if !validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", good, 3, 55) || !validReviewedStageBoundary("completed", "candidate_assessment", nil, 3, 55) {
		t.Fatal("已收口的业务阶段变更应可核验")
	}
	for _, change := range []func(*reviewedStageBoundary){
		func(p *reviewedStageBoundary) { yes := true; p.Sent = &yes }, func(p *reviewedStageBoundary) { p.After = p.Before },
		func(p *reviewedStageBoundary) { p.Cumulative = 0 }, func(p *reviewedStageBoundary) { p.Files = map[string]string{} },
		func(p *reviewedStageBoundary) { p.After = map[string]string{"name": "unknown"} },
	} {
		p := *good
		change(&p)
		if validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", &p, 3, 55) {
			t.Fatal("不能伪造业务边界或重置用量")
		}
	}
	if validReviewedStageBoundary("stage_checkpoint", "candidate_independent_review", good, 3, 55) || validReviewedStageBoundary("completed", "candidate_assessment", good, 3, 55) {
		t.Fatal("不能将阶段变更冒充正式完成或复核")
	}
	if !reviewedStageContractRequired("zhiyongli-evidence-candidate-20261208.60") || reviewedStageContractRequired("zhiyongli-evidence-candidate-20261208.59") {
		t.Fatal("新旧合同边界错误")
	}
}

func TestReviewedTaskContextBoundaryIsVersionedAndKeepsBudgetProof(t *testing.T) {
	no := false
	proof := &reviewedStageBoundary{Version: "zhiyongli-stage-checkpoint-20261208.1", Sent: &no,
		Before: map[string]string{"name": "task_assessment", "task_id": "t1"}, After: map[string]string{"name": "task_assessment", "task_id": "t2"}, Requests: 6, Cumulative: 56,
		Files: map[string]string{"candidate-selection.json": strings.Repeat("a", 64), "task-agent-staged.json": strings.Repeat("b", 64)}}
	if !validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", proof, 6, 56, "zhiyongli-evidence-candidate-20261209.98") {
		t.Fatal("任务变更后的未发送边界应可独立核验")
	}
	if validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", proof, 6, 56, "zhiyongli-evidence-candidate-20261209.97") ||
		validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", proof, 6, 0, "zhiyongli-evidence-candidate-20261209.98") {
		t.Fatal("新阶段不能追认旧合同或清零已用次数")
	}
	changed := *proof
	changed.After = proof.Before
	if validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", &changed, 6, 56, "zhiyongli-evidence-candidate-20261209.98") {
		t.Fatal("同一任务内不能伪造上下文切换证明")
	}
}

func TestReviewedTaskToolChangeRequiresItsOwnCheckpoint(t *testing.T) {
	no := false
	proof := &reviewedStageBoundary{Version: "zhiyongli-stage-checkpoint-20261208.1", Sent: &no,
		Before: map[string]string{"name": "task_grades", "task_id": "t1"}, After: map[string]string{"name": "task_claims", "task_id": "t1"},
		Requests: 4, Cumulative: 72, Files: map[string]string{"candidate-selection.json": strings.Repeat("a", 64), "task-agent-staged.json": strings.Repeat("b", 64)}}
	if !validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", proof, 4, 72, "zhiyongli-evidence-candidate-20261210.105") ||
		validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", proof, 4, 72, "zhiyongli-evidence-candidate-20261210.104") {
		t.Fatal("工具集合变化的检查点须按版本接纳，不能追改旧合同")
	}
}

func TestReviewedTaskToolBoundariesFromPythonSDK(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_TOOL_PHASE_BOUNDARIES")
	if filename == "" {
		t.Skip("未指定实际SDK阶段检查点")
	}
	raw, err := os.ReadFile(filename)
	var rows []struct {
		Proof      reviewedStageBoundary `json:"proof"`
		Requests   int                   `json:"requests"`
		Cumulative int                   `json:"cumulative_requests"`
	}
	if err != nil || json.Unmarshal(raw, &rows) != nil || len(rows) != 3 {
		t.Fatal("实际SDK阶段边界缺失", err)
	}
	for _, row := range rows {
		if !validReviewedStageBoundary("stage_checkpoint", "candidate_assessment", &row.Proof, row.Requests, row.Cumulative, "zhiyongli-evidence-candidate-20261210.105") {
			t.Fatal("实际SDK阶段边界未通过独立Go合同", row.Proof.Before, row.Proof.After)
		}
	}
}

func TestReviewedDecisionDoesNotImputeUnknownOrBorrowAnotherTask(t *testing.T) {
	policy := candidateTestPolicy(t)
	raw, _ := json.Marshal(candidateTestDecision(policy, "P11"))
	value, _ := candidateMap(raw)
	ref := []any{map[string]any{"event_id": "r1", "span_id": "L1"}}
	value["scope_refs"], value["behavior_refs"] = ref, ref
	condition := value["requirements"].([]any)[0].(map[string]any)
	condition["support_refs"] = ref
	check := func() (candidateDecision, error) {
		raw, _ := json.Marshal(value)
		return reviewedDecision(raw, map[string]bool{"r1": true}, map[string]bool{"r1": true})
	}
	d, err := check()
	if err != nil {
		t.Fatal(err)
	}
	state, level, err := deriveCandidateDecision("P11", d, policy)
	if err != nil || state != "scored" || level == nil || *level != 3 {
		t.Fatal("引用编码不能改写明确条件的等级", state, level, err)
	}
	condition["assessment"], condition["support_refs"] = "unknown", []any{}
	d, err = check()
	if err != nil {
		t.Fatal(err)
	}
	state, level, err = deriveCandidateDecision("P11", d, policy)
	if err != nil || state != "unobservable" || level != nil {
		t.Fatal("未知必要条件不能补分", state, level, err)
	}
	value["behavior_refs"] = []any{map[string]any{"event_id": "r2", "span_id": "L1"}}
	if _, err = check(); err == nil {
		t.Fatal("其他任务原文不能认可当前任务")
	}
	value["behavior_refs"] = ref
	raw, _ = json.Marshal(value)
	if _, err = reviewedDecision(raw, map[string]bool{"r1": true}, map[string]bool{}); err == nil {
		t.Fatal("本人行为必须有本人来源，不能仅凭同任务来源放行")
	}
}

func TestReviewedP22UsesMaterialAttributionWithoutBorrowingAIBehavior(t *testing.T) {
	policyRaw, err := candidateRegisteredPolicy("zhiyongli-decision-policy-20261208.11")
	if err != nil {
		t.Fatal(err)
	}
	var policy candidatePolicy
	if err := json.Unmarshal(policyRaw, &policy); err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(candidateTestDecision(policy, "P22"))
	value, _ := candidateMap(raw)
	ref := []any{map[string]any{"event_id": "r1", "span_id": "L1"}}
	value["scope_refs"], value["behavior_refs"] = ref, ref
	value["requirements"].([]any)[0].(map[string]any)["support_refs"] = ref
	value["material_need"] = map[string]any{"basis": "provided_input_content", "explanation": "合成本人提供材料构成当前输入", "refs": ref}
	raw, _ = json.Marshal(value)
	d, err := reviewedDecision(raw, map[string]bool{"r1": true}, map[string]bool{}, map[string]bool{"r1": true})
	if err != nil {
		t.Fatal("已归属的本人材料应可作为材料行为依据", err)
	}
	if state, _, err := deriveCandidateDecision("P22", d, policy); err != nil || state != "scored" {
		t.Fatal(state, err)
	}
	if _, err := reviewedDecision(raw, map[string]bool{"r1": true}, map[string]bool{"r1": true}, map[string]bool{}); err == nil {
		t.Fatal("P22不能凭一般本人来源清单绕过材料主体核验")
	}
	for _, fault := range []any{nil, map[string]any{"basis": "provided_input_content", "explanation": "没有资料引用", "refs": nil}, map[string]any{"basis": "provided_input_content", "explanation": "混入额外判断", "refs": ref, "score": 3}} {
		value["material_need"] = fault
		raw, _ = json.Marshal(value)
		if _, err := reviewedDecision(raw, map[string]bool{"r1": true}, map[string]bool{}, map[string]bool{"r1": true}); err == nil {
			t.Fatal("错误资料需要字段须拒绝")
		}
	}
}

func TestReviewedFactReferenceMustMatchOriginalReportLocation(t *testing.T) {
	var citation reviewedCitation
	json.Unmarshal([]byte(`{"proof":{"event_id":"event1","record_alias":"r1","span_id":"L1","quote":"合成输入","start":0,"end":4}}`), &citation)
	for _, raw := range []string{`{"event_id":"r1","span_id":"L1"}`, `{"event_id":"event1","start":0,"end":4,"quote":"合成输入"}`} {
		if !reviewedRefMatches(json.RawMessage(raw), citation) {
			t.Fatal("原事件或其冻结别名应指向同一真实区间")
		}
	}
	for _, raw := range []string{`{"event_id":"r2","span_id":"L1"}`, `{"event_id":"r1","quote":"其他文本"}`, `{"event_id":"r1","start":1,"end":4,"quote":"合成输入"}`} {
		if reviewedRefMatches(json.RawMessage(raw), citation) {
			t.Fatal("错事件、错原文或错区间不能匹配")
		}
	}
}

func reviewedTargetFixture(t *testing.T, unselected bool) reviewedEvidence {
	t.Helper()
	items := []any{}
	for _, code := range processCodes {
		rows := []any{}
		for facet := 1; facet <= 3; facet++ {
			rows = append(rows, map[string]any{"task_id": "t1", "facet_code": fmt.Sprintf("%s%d", code, facet), "state": "unobservable", "level": nil})
		}
		items = append(items, map[string]any{"item_code": code, "quality_score": map[string]any{"observations": rows}})
	}
	caseID := strings.Repeat("a", 64)
	analysisTasks, reportTasks, selections := []any{}, []any{}, []any{}
	ids := []string{"t1"}
	if unselected {
		ids = append(ids, "t2")
	}
	for _, id := range ids {
		fact := map[string]any{"id": id + ":f1", "subject": "person_instruction", "evidence_stage": "current_instruction"}
		analysis := map[string]any{"id": fact["id"], "subject": fact["subject"], "evidence_stage": fact["evidence_stage"], "refs": []any{map[string]any{"event_id": "r1", "span_id": "L1"}}}
		analysisTasks = append(analysisTasks, map[string]any{"id": id, "process": []any{analysis}})
		fact["refs"] = []string{"c1"}
		reportTasks = append(reportTasks, map[string]any{"id": id, "process": []any{fact}})
		selections = append(selections, map[string]any{"task_id": id, "selected": id == "t1"})
	}
	result := json.RawMessage(`{"records":[]}`)
	sha, _ := planJSONHash(result)
	value := map[string]any{
		"candidate_report": map[string]any{"source": map[string]any{"case_id": caseID}, "items": items, "tasks": reportTasks,
			"citations": map[string]any{"c1": map[string]any{"protocol_role": "user", "kind": "text", "attribution": "person_instruction", "proof": map[string]any{"event_id": "event1", "record_alias": "r1", "span_id": "L1"}}}},
		"initial_analysis":    map[string]any{"tasks": analysisTasks, "input_attributions": []any{map[string]any{"event_id": "r1", "kind": "person_instruction"}}},
		"source_inventory":    map[string]any{"groups": map[string]any{"g1": map[string]any{"occurrence_ids": []string{"r1"}}}},
		"source_dispositions": map[string]any{"g1": map[string]any{"group_id": "g1", "disposition": "task"}},
		"selection":           map[string]any{"tasks": selections, "execution_checks": []any{map[string]any{"task_id": "t1", "execution_search_receipt": "receipt", "relationship": "no_match", "fact_ids": []string{}}}},
		"execution_searches":  map[string]any{"receipt": map[string]any{"input": map[string]any{"case_id": caseID, "operation": "search", "args": map[string]any{"kinds": []string{"tool_result"}}}, "result": result, "result_sha256": sha}},
	}
	raw, _ := json.Marshal(value)
	var b reviewedEvidence
	if err := json.Unmarshal(raw, &b); err != nil {
		t.Fatal(err)
	}
	return b
}

func TestReviewedTargetsRetainAllCriteriaAndUnselectedTaskFacts(t *testing.T) {
	b := reviewedTargetFixture(t, false)
	targets, _, _, err := reviewedTargets(b)
	if err != nil || len(targets) != 26 {
		t.Fatal("一个来源组、一个事实任务及24个判据均须复核", len(targets), err)
	}
	b.Report.Items[0].Quality.Rows = b.Report.Items[0].Quality.Rows[1:]
	if _, _, _, err = reviewedTargets(b); err == nil {
		t.Fatal("不能因子项标题仍在就放过缺失判据")
	}
	b = reviewedTargetFixture(t, true)
	targets, _, _, err = reviewedTargets(b)
	if err != nil || len(targets) != 27 || targets["task:t2"].kind != "task" {
		t.Fatal("未选任务的事实仍须独立复核", len(targets), err)
	}
	b.Analysis.Tasks[0].Process[0].Refs = []json.RawMessage{json.RawMessage(`{"event_id":"r1","span_id":"L2"}`)}
	if _, _, _, err = reviewedTargets(b); err == nil {
		t.Fatal("原始事实与报告定位必须逐条对应")
	}
}
