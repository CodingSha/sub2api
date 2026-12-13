package zhiyongli

import (
	"encoding/json"
	"fmt"
	"strings"
	"testing"
)

func TestReviewedLiteralAssertionPreservesOriginalAndLegacyContract(t *testing.T) {
	for _, tc := range []struct {
		name, version, assertion string
		valid                    bool
	}{
		{"literal", "75", "答复中的结论", true},
		{"expanded", "75", "答复中的结论已获生产验证", false},
		{"source_is_not_artifact", "75", "独立来源正文", false},
		{"other_record_is_not_artifact", "75", "请求查询真实结果", false},
		{"unicode_or_whitespace_not_rewritten", "75", "答复 中的结论", false},
		{"legacy_paraphrase_retained", "74", "旧版转述保持，不追认新合同", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
			b.CandidateVersion = "zhiyongli-evidence-candidate-20261208." + tc.version
			var row map[string]any
			if err := json.Unmarshal(b.Report.Claims["t1"], &row); err != nil {
				t.Fatal(err)
			}
			claim := row["claims"].(map[string]any)["c1"].(map[string]any)
			part := claim["parts"].([]any)[0].(map[string]any)
			part["assertion"] = tc.assertion
			part["support_check"] = map[string]any{"alternative_status": "excluded", "scenario": "只验证原句定位合同，不代表真实语义通过", "refs": part["source_refs"]}
			raw, err := json.Marshal(claim)
			if err != nil {
				t.Fatal(err)
			}
			err = reviewedClaimReferences(b, tasks["t1"], raw)
			if (err == nil) != tc.valid {
				t.Fatalf("原句定位或旧版合同被改变: %v", err)
			}
		})
	}
}

func TestReviewedLiteralClaimClosurePinsVersionAndRejectsRehashedParaphrase(t *testing.T) {
	for _, name := range []string{"current", "old_completion", "rehashed_paraphrase", "current76", "old_completion76", "rehashed_property76"} {
		t.Run(name, func(t *testing.T) {
			b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
			b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.75"
			if strings.HasSuffix(name, "76") {
				b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.76"
			}
			var row map[string]any
			if err := json.Unmarshal(b.Report.Claims["t1"], &row); err != nil {
				t.Fatal(err)
			}
			claims := row["claims"].(map[string]any)
			claim := claims["c1"].(map[string]any)
			part := claim["parts"].([]any)[0].(map[string]any)
			part["assertion"] = "答复中的结论"
			part["support_check"] = map[string]any{"alternative_status": "excluded", "scenario": "合成来源合同，不证明真实语义", "refs": part["source_refs"]}
			if strings.HasSuffix(name, "76") {
				check := part["support_check"].(map[string]any)
				check["source_property_quote"], check["property_relation"] = "独立来源正文", "same_property"
				if name == "rehashed_property76" {
					check["property_relation"] = "uncertain"
				}
			}
			if name == "rehashed_paraphrase" {
				part["assertion"] = "答复中的结论已在生产验证"
			}
			original := map[string]any{}
			for _, key := range []string{"id", "label", "artifact_refs", "parts", "limitations"} {
				original[key] = claim[key]
			}
			claim["input_sha256"] = reviewedClaimHash(original)
			completion := row["completion"].(map[string]any)
			completion["version"] = "zhiyongli-task-claims-20261208.5"
			if strings.HasSuffix(name, "76") {
				completion["version"] = "zhiyongli-task-claims-20261208.6"
			}
			if name == "old_completion" {
				completion["version"] = "zhiyongli-task-claims-20261208.4"
			} else if name == "old_completion76" {
				completion["version"] = "zhiyongli-task-claims-20261208.5"
			}
			completion["claims_sha256"] = reviewedClaimHash(claims)
			raw, err := json.Marshal(row)
			if err != nil {
				t.Fatal(err)
			}
			b.Report.Claims["t1"] = raw
			err = reviewedClaimTargets(b, tasks, map[string]bool{"t1": true}, map[string]reviewedTarget{})
			if (err == nil) != strings.HasPrefix(name, "current") {
				t.Fatalf("新版完整核查未按原句及版本验证: %v", err)
			}
		})
	}
}

func TestReviewedPropertyAlignmentCannotBeOverriddenOrBorrowedFromArtifact(t *testing.T) {
	for _, name := range []string{"direct_same", "inferred_same", "inferred_related", "direct_related", "counter_same", "unknown_null", "unknown_different", "same_null", "different_direct", "uncertain_inference", "missing_relation", "missing_quote", "invented_quote", "artifact_quote", "goal_quote", "numeric_quote", "extra_field"} {
		t.Run(name, func(t *testing.T) {
			b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
			b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.76"
			var row map[string]any
			if err := json.Unmarshal(b.Report.Claims["t1"], &row); err != nil {
				t.Fatal(err)
			}
			claim := row["claims"].(map[string]any)["c1"].(map[string]any)
			part := claim["parts"].([]any)[0].(map[string]any)
			part["assertion"] = "答复中的结论"
			check := map[string]any{"alternative_status": "excluded", "scenario": "独立属性与整体标签分开核验，仅为程序夹具", "refs": part["source_refs"], "source_property_quote": "独立来源正文", "property_relation": "same_property"}
			part["support_check"] = check
			valid := false
			switch name {
			case "direct_same":
				valid = true
			case "inferred_same":
				part["relation"], valid = "entailed_inference", true
			case "inferred_related":
				part["relation"], check["property_relation"], valid = "entailed_inference", "entailed_property", true
			case "direct_related":
				check["property_relation"] = "entailed_property"
			case "counter_same":
				part["relation"], valid = "contradiction", true
			case "unknown_null", "unknown_different":
				part["relation"], check["alternative_status"], check["refs"] = "unresolved", "unknown", []any{}
				check["property_relation"], check["source_property_quote"] = "uncertain", nil
				if name == "unknown_different" {
					check["property_relation"], check["source_property_quote"] = "different_property", "独立来源正文"
				}
				valid = true
			case "same_null":
				check["source_property_quote"] = nil
			case "different_direct":
				check["property_relation"] = "different_property"
			case "uncertain_inference":
				part["relation"], check["property_relation"] = "entailed_inference", "uncertain"
			case "missing_relation":
				delete(check, "property_relation")
			case "missing_quote":
				delete(check, "source_property_quote")
			case "invented_quote":
				check["source_property_quote"] = "来源未曾陈述的属性"
			case "artifact_quote":
				check["source_property_quote"] = "答复中的结论"
			case "goal_quote":
				check["source_property_quote"] = "请求查询真实结果"
			case "numeric_quote":
				check["source_property_quote"] = 1
			case "extra_field":
				check["invented_verification"] = true
			}
			raw, err := json.Marshal(claim)
			if err != nil {
				t.Fatal(err)
			}
			err = reviewedClaimReferences(b, tasks["t1"], raw)
			if (err == nil) != valid {
				t.Fatalf("属性核对不应被整体标签或其他原文覆盖: %v", err)
			}
		})
	}
}

func TestReviewedAlternativeCheckRequiresExplicitGroundedExclusion(t *testing.T) {
	for _, name := range []string{"excluded", "unresolved_possible", "unresolved_unknown", "missing", "extra_part", "extra_check", "null_check", "null_refs", "no_exclusion_source", "possible_support", "unknown_support", "answer_self_proof", "foreign_source"} {
		t.Run(name, func(t *testing.T) {
			b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
			b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.73"
			var row map[string]any
			if err := json.Unmarshal(b.Report.Claims["t1"], &row); err != nil {
				t.Fatal(err)
			}
			claim := row["claims"].(map[string]any)["c1"].(map[string]any)
			part := claim["parts"].([]any)[0].(map[string]any)
			check := map[string]any{"alternative_status": "excluded", "scenario": "独立来源是否也允许当前结论为假的解释，合成原文只用于合同校验", "refs": part["source_refs"]}
			part["support_check"] = check
			valid := false
			switch name {
			case "excluded":
				valid = true
			case "unresolved_possible", "unresolved_unknown":
				part["relation"], check["alternative_status"], check["refs"] = "unresolved", strings.TrimPrefix(name, "unresolved_"), []any{}
				valid = true
			case "missing":
				delete(part, "support_check")
			case "extra_part":
				part["invented_support"] = true
			case "extra_check":
				check["invented_support"] = true
			case "null_check":
				part["support_check"] = nil
			case "null_refs":
				check["refs"] = nil
			case "no_exclusion_source":
				check["refs"] = []any{}
			case "possible_support":
				check["alternative_status"] = "possible"
			case "unknown_support":
				check["alternative_status"] = "unknown"
			case "answer_self_proof":
				check["refs"] = part["artifact_refs"]
			case "foreign_source":
				check["refs"] = []any{map[string]any{"event_id": "foreign", "span_id": "L1"}}
			}
			raw, err := json.Marshal(claim)
			if err != nil {
				t.Fatal(err)
			}
			err = reviewedClaimReferences(b, tasks["t1"], raw)
			if (err == nil) != valid {
				t.Fatalf("其他解释核对的来源与状态合同不符: %v", err)
			}
		})
	}
}

func TestReviewedIndependentClaimsUseOwnSummaryAndRejectInitialContext(t *testing.T) {
	check := func(kind, state string, inherit bool) error {
		source := "r3"
		if kind == "artifact" {
			source = "r2"
		}
		b, tasks := reviewedClaimsFixture(t, kind, "external", source)
		b.Analysis.Tasks = []reviewedTask{tasks["t1"]}
		b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.59"
		var row map[string]any
		json.Unmarshal(b.Report.Claims["t1"], &row)
		context := strings.Repeat("b", 64)
		if inherit {
			context = strings.Repeat("a", 64)
		}
		claims := row["claims"].(map[string]any)
		for _, raw := range claims {
			raw.(map[string]any)["judgment_context_id"] = context
		}
		completion := row["completion"].(map[string]any)
		completion["claims_sha256"], completion["judgment_context_id"] = reviewedClaimHash(claims), context
		var level any
		if state == "scored" {
			level = 3
		}
		raw, _ := json.Marshal(map[string]any{"claim_support": map[string]any{"t1": row}, "findings": []any{map[string]any{
			"target_id": "observation:E1:t1:E13", "independent_state": state, "independent_level": level,
		}}})
		json.Unmarshal(raw, &b.Review)
		return reviewedIndependentClaims(b, map[string]bool{strings.Repeat("b", 64): true})
	}
	if err := check("artifact", "unobservable", false); err != nil {
		t.Fatal("复核自己的未知应保持，不复制初评评分", err)
	}
	if err := check("external", "scored", false); err != nil {
		t.Fatal("复核自己的实际来源支持允许独立充分判断", err)
	}
	if err := check("artifact", "scored", false); err == nil {
		t.Fatal("复核自己的外部目标未知，不能评分")
	}
	if err := check("artifact", "unobservable", true); err == nil {
		t.Fatal("初评会话不能冒充复核自己的断言")
	}
	b, _ := reviewedClaimsFixture(t, "external", "external", "r3")
	b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.59"
	if err := reviewedIndependentClaims(b, map[string]bool{}); err == nil {
		t.Fatal("新版不能遗漏独立核查")
	}
}

func TestReviewedTaskGoalReferencesKeepPersonWindowBoundary(t *testing.T) {
	b, tasks := reviewedClaimsFixture(t, "artifact", "artifact", "r2")
	task := tasks["t1"]
	full := json.RawMessage(`{"event_id":"r1","span_id":"L1"}`)
	short := json.RawMessage(`{"event_id":"r1","quote":"请求"}`)
	c := b.Report.Citations["r1"]
	c.Attribution = "person_instruction"
	c.Proof["start"], c.Proof["end"] = json.RawMessage(`0`), json.RawMessage(`8`)
	b.Report.Citations["r1"] = c
	shortCitation := c
	shortCitation.Proof = map[string]json.RawMessage{}
	for k, v := range c.Proof {
		shortCitation.Proof[k] = v
	}
	delete(shortCitation.Proof, "span_id")
	shortCitation.Proof["quote"], shortCitation.Proof["end"] = json.RawMessage(`"请求"`), json.RawMessage(`2`)
	b.Report.Citations["short"] = shortCitation
	var raw map[string]json.RawMessage
	if err := json.Unmarshal(task.Raw, &raw); err != nil {
		t.Fatal(err)
	}
	raw["goal_refs"], _ = json.Marshal([]json.RawMessage{short})
	task.Raw, _ = json.Marshal(raw)
	task.Process[0].Stage = "current_instruction"
	if err := json.Unmarshal([]byte(`[{"event_id":"r1","kind":"person_instruction"}]`), &b.Analysis.Input); err != nil {
		t.Fatal(err)
	}
	if !reviewedTaskGoalReferenceAllowed(b, task, full) {
		t.Fatal("完整已核本人要求被标题摘录拒绝")
	}
	for _, stage := range []string{"background", "unresolved"} {
		task.Process[0].Stage = stage
		if reviewedTaskGoalReferenceAllowed(b, task, full) {
			t.Fatalf("%s事实扩大了目标", stage)
		}
	}
	task.Process[0].Stage = "current_instruction"
	c.Attribution = "uncertain"
	b.Report.Citations["r1"] = c
	if reviewedTaskGoalReferenceAllowed(b, task, full) {
		t.Fatal("未归属输入扩大了目标")
	}
	if reviewedTaskGoalReferenceAllowed(b, task, json.RawMessage(`{"event_id":"r2","span_id":"L1"}`)) {
		t.Fatal("AI答复成为用户目标")
	}
	if reviewedTaskGoalReferences("zhiyongli-evidence-candidate-20261209.98") || !reviewedTaskGoalReferences("zhiyongli-evidence-candidate-20261209.99") {
		t.Fatal("新目标范围改写旧冻结合同")
	}
}

func reviewedClaimsFixture(t *testing.T, partKind, goalKind, source string) (reviewedEvidence, map[string]reviewedTask) {
	t.Helper()
	b := reviewedTargetFixture(t, false)
	b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.58"
	ref := func(alias string) map[string]any { return map[string]any{"event_id": alias, "span_id": "L1"} }
	encode := func(value any) json.RawMessage {
		raw, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		return raw
	}
	for _, row := range []struct{ alias, role, kind, quote string }{{"r1", "user", "text", "请求查询真实结果"}, {"r2", "assistant", "text", "答复中的结论"}, {"r3", "tool", "tool_result", "独立来源正文"}} {
		var citation reviewedCitation
		json.Unmarshal(encode(map[string]any{"protocol_role": row.role, "kind": row.kind, "proof": map[string]any{"event_id": "event" + row.alias, "record_alias": row.alias, "span_id": "L1", "quote": row.quote}}), &citation)
		b.Report.Citations[row.alias] = citation
	}
	var task reviewedTask
	json.Unmarshal(encode(map[string]any{"id": "t1", "goal_refs": []any{ref("r1")}, "process": []any{
		map[string]any{"id": "f1", "subject": "person_instruction", "refs": []any{ref("r1")}},
		map[string]any{"id": "f2", "subject": "assistant_claim", "refs": []any{ref("r2")}},
		map[string]any{"id": "f3", "subject": "tool_feedback", "refs": []any{ref("r3")}},
	}}), &task)
	part := map[string]any{"id": "p1", "assertion": "合成结论，不代表真实语义", "artifact_refs": []any{ref("r2")}, "kind": partKind,
		"goal_relation": "necessary", "goal_reason": "合成目标", "goal_refs": []any{ref("r1")}, "relation": "direct", "source_refs": []any{ref(source)},
		"scope_status": "matched", "scope_refs": []any{ref(source)}, "explanation": "只验证结构与原文类型"}
	claim := map[string]any{"id": "c1", "label": "合成产物核查", "artifact_refs": []any{ref("r2")}, "parts": []any{part}, "limitations": []string{}}
	sha := reviewedClaimHash(claim)
	claim["input_sha256"], claim["judgment_context_id"] = sha, strings.Repeat("a", 64)
	claims := map[string]json.RawMessage{"c1": encode(claim)}
	coverage := []map[string]any{{"goal": "用户实际需要的结果", "goal_refs": []any{ref("r1")}, "required_kind": goalKind, "part_refs": []map[string]string{{"claim_id": "c1", "part_id": "p1"}}, "reason": "合成目标类型与部分对应"}}
	var goals []reviewedClaimGoal
	json.Unmarshal(encode(coverage), &goals)
	summary, err := reviewedClaimSummary(claims, goals)
	if err != nil {
		t.Fatal(err)
	}
	completion := map[string]any{"version": "zhiyongli-task-claims-20261208.3", "claims_sha256": reviewedClaimHash(claims), "summary": summary,
		"coverage": coverage, "limitations": []string{}, "input_sha256": reviewedClaimHash(map[string]any{"task_id": "t1", "coverage": coverage, "limitations": []string{}}), "judgment_context_id": strings.Repeat("a", 64)}
	taskSHA, _ := planJSONHash(task.Raw)
	b.Report.Claims = map[string]json.RawMessage{"t1": encode(map[string]any{"task_sha256": taskSHA, "claims": claims, "completion": completion})}
	for index := range b.Report.Items {
		for row := range b.Report.Items[index].Quality.Rows {
			if b.Report.Items[index].Quality.Rows[row].Facet == "E13" {
				level := 3
				b.Report.Items[index].Quality.Rows[row].State = "scored"
				b.Report.Items[index].Quality.Rows[row].Level = &level
			}
		}
	}
	return b, map[string]reviewedTask{"t1": task}
}

func TestReviewedClaimGoalTypePreventsTextFromSatisfyingExternalFact(t *testing.T) {
	for _, level := range []int{2, 3, 4} {
		b, tasks := reviewedClaimsFixture(t, "artifact", "external", "r2")
		for index := range b.Report.Items {
			for row := range b.Report.Items[index].Quality.Rows {
				if b.Report.Items[index].Quality.Rows[row].Facet == "E13" {
					b.Report.Items[index].Quality.Rows[row].Level = &level
				}
			}
		}
		if err := reviewedClaimTargets(b, tasks, map[string]bool{"t1": true}, map[string]reviewedTarget{}); err == nil {
			t.Fatal("即使摘要全部重算，文本存在也不能给外部事实补分", level)
		}
	}
	b, tasks := reviewedClaimsFixture(t, "artifact", "external", "r2")
	for index := range b.Report.Items {
		for row := range b.Report.Items[index].Quality.Rows {
			if b.Report.Items[index].Quality.Rows[row].Facet == "E13" {
				b.Report.Items[index].Quality.Rows[row].State = "unobservable"
				b.Report.Items[index].Quality.Rows[row].Level = nil
			}
		}
	}
	if err := reviewedClaimTargets(b, tasks, map[string]bool{"t1": true}, map[string]reviewedTarget{}); err != nil {
		t.Fatal("未知必须保留，不能自动补低分", err)
	}
}

func TestReviewedClaimEvidenceAndTargetsCannotBeOmittedOrSelfProved(t *testing.T) {
	b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
	targets := map[string]reviewedTarget{}
	if err := reviewedClaimTargets(b, tasks, map[string]bool{"t1": true}, targets); err != nil || targets["claim:t1:c1"].kind != "claim" {
		t.Fatal("真实类型来源与目标匹配的合成正例应可核验并生成完整目标", err)
	}
	b, tasks = reviewedClaimsFixture(t, "external", "external", "r2")
	if err := reviewedClaimTargets(b, tasks, map[string]bool{"t1": true}, map[string]reviewedTarget{}); err == nil {
		t.Fatal("已重签的答案自证不能通过")
	}
	b, tasks = reviewedClaimsFixture(t, "external", "external", "r3")
	b.Report.Claims = nil
	if err := reviewedClaimTargets(b, tasks, map[string]bool{"t1": true}, map[string]reviewedTarget{}); err == nil {
		t.Fatal("新版不能删掉全部断言再重签放行E13")
	}
	b, tasks = reviewedClaimsFixture(t, "external", "external", "r3")
	task := tasks["t1"]
	task.Raw = json.RawMessage(`{"id":"t1","changed":true}`)
	tasks["t1"] = task
	if err := reviewedClaimTargets(b, tasks, map[string]bool{"t1": true}, map[string]reviewedTarget{}); err == nil {
		t.Fatal("任务事实改变不能沿用旧断言")
	}
	if !reviewedGoalClaimsRequired("zhiyongli-evidence-candidate-20261209.1") || reviewedGoalClaimsRequired("zhiyongli-evidence-candidate-20261208.52") {
		t.Fatal("新版要求与旧冻结版本边界错误")
	}
}

func TestReviewedExternalScopeCanCompareAnswerWhileSupportStaysIndependent(t *testing.T) {
	b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
	var value map[string]any
	json.Unmarshal(b.Report.Claims["t1"], &value)
	groups := value["claims"].(map[string]any)
	claim := groups["c1"].(map[string]any)
	part := claim["parts"].([]any)[0].(map[string]any)
	part["scope_refs"] = []any{map[string]any{"event_id": "r2", "span_id": "L1"}}
	delete(claim, "input_sha256")
	context := claim["judgment_context_id"]
	delete(claim, "judgment_context_id")
	sha := reviewedClaimHash(claim)
	claim["input_sha256"], claim["judgment_context_id"] = sha, context
	value["completion"].(map[string]any)["claims_sha256"] = reviewedClaimHash(groups)
	raw, _ := json.Marshal(value)
	b.Report.Claims["t1"] = raw
	if err := reviewedClaimTargets(b, tasks, map[string]bool{"t1": true}, map[string]reviewedTarget{}); err != nil {
		t.Fatal("范围比较可引用实际答复，外部支持仍引用独立来源", err)
	}
}

func TestReviewedStructuredPartReferencesNeverGuessSeparators(t *testing.T) {
	for _, ref := range []string{`"c1:p1"`, `"c1/p1"`, `"p1"`} {
		var goal reviewedClaimGoal
		if err := json.Unmarshal([]byte(`{"goal":"实际目标","required_kind":"external","part_refs":[`+ref+`]}`), &goal); err == nil {
			t.Fatal("引用必须显式包含claim_id/part_id，不猜分隔符", ref)
		}
	}
}

func TestReviewedTaskSourceScopePinsFreezeAndClaimClosure(t *testing.T) {
	for _, scenario := range []string{"valid", "missing_scope", "changed_task", "changed_scope_body", "changed_closure", "old_closure", "omitted_anchor", "duplicate_record", "restricted_admitted", "unknown_state_dropped", "new_current", "new_missing_kind", "new_missing_reason", "new_old_completion"} {
		t.Run(scenario, func(t *testing.T) {
			b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
			b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.78"
			if strings.HasPrefix(scenario, "new_") {
				b.CandidateVersion = "zhiyongli-evidence-candidate-20261209.85"
			}
			b.Inventory.Manifest = strings.Repeat("b", 64)
			taskSHA, _ := planJSONHash(tasks["t1"].Raw)
			record := map[string]any{"event_id": "r3", "body_sha256": strings.Repeat("c", 64), "chars": 6, "kind": "tool_result", "restricted": false, "context_only": false, "external_source_candidate": true, "basis": "captured_same_request_tool_context"}
			scope := map[string]any{"version": "zhiyongli-task-source-scope-20261209.2", "manifest_sha256": b.Inventory.Manifest, "task_sha256": taskSHA,
				"records": []any{record}, "artifacts": []any{}, "anchor_event_ids": []string{"r1", "r2", "r3"}, "scope_kind": "captured_request_tool_context_and_explicit_submissions", "limitation": "程序夹具只核范围绑定，未证明模型语义"}
			if scenario == "changed_task" {
				scope["task_sha256"] = strings.Repeat("d", 64)
			}
			if scenario == "omitted_anchor" {
				scope["anchor_event_ids"] = []string{"r1", "r2"}
			}
			if scenario == "duplicate_record" {
				scope["records"] = []any{record, record}
			}
			if scenario == "restricted_admitted" {
				record["restricted"] = true
			}
			if scenario == "unknown_state_dropped" {
				record["context_only"] = nil
			}
			scope["sha256"] = reviewedClaimHash(scope)
			if scenario == "changed_scope_body" {
				record["chars"] = 600
			}
			encoded, _ := json.Marshal(scope)
			b.Selection.SourceScopes = map[string]json.RawMessage{"t1": encoded}
			if scenario == "missing_scope" {
				b.Selection.SourceScopes = nil
			}
			var row map[string]any
			json.Unmarshal(b.Report.Claims["t1"], &row)
			claim := row["claims"].(map[string]any)["c1"].(map[string]any)
			part := claim["parts"].([]any)[0].(map[string]any)
			part["assertion"] = "答复中的结论"
			part["support_check"] = map[string]any{"alternative_status": "excluded", "scenario": "合成来源，只验证当前范围合同", "refs": part["source_refs"], "source_property_quote": "独立来源正文", "property_relation": "same_property"}
			original := map[string]any{}
			if strings.HasPrefix(scenario, "new_") {
				claim["content_kind"] = "assertion"
				claim["classification_reason"] = "合成原句包含主张，不能排除为上下文"
				original["content_kind"] = claim["content_kind"]
				original["classification_reason"] = claim["classification_reason"]
			}
			for _, key := range []string{"id", "label", "artifact_refs", "parts", "limitations"} {
				original[key] = claim[key]
			}
			claim["input_sha256"] = reviewedClaimHash(original)
			completion := row["completion"].(map[string]any)
			completion["version"] = "zhiyongli-task-claims-20261209.7"
			if strings.HasPrefix(scenario, "new_") && scenario != "new_old_completion" {
				completion["version"] = "zhiyongli-task-claims-20261209.8"
			}
			if scenario == "new_missing_kind" {
				delete(claim, "content_kind")
			}
			if scenario == "new_missing_reason" {
				delete(claim, "classification_reason")
			}
			completion["source_scope_sha256"] = scope["sha256"]
			completion["claims_sha256"] = reviewedClaimHash(row["claims"])
			if scenario == "changed_closure" {
				completion["source_scope_sha256"] = strings.Repeat("f", 64)
			}
			if scenario == "old_closure" {
				completion["version"] = "zhiyongli-task-claims-20261208.6"
				delete(completion, "source_scope_sha256")
			}
			b.Report.Claims["t1"], _ = json.Marshal(row)
			err := reviewedClaimTargets(b, tasks, map[string]bool{"t1": true}, map[string]reviewedTarget{})
			if (err == nil) != (scenario == "valid" || scenario == "new_current") {
				t.Fatalf("材料范围或收口保护结果不符: %v", err)
			}
		})
	}
}

func TestReviewedContextGroupsRetainEvidenceWithoutSupportingGoals(t *testing.T) {
	for _, scenario := range []string{"context", "missing_reason", "with_parts", "missing_kind", "assertion_without_parts", "legacy"} {
		t.Run(scenario, func(t *testing.T) {
			b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
			b.CandidateVersion = "zhiyongli-evidence-candidate-20261209.85"
			var row map[string]any
			json.Unmarshal(b.Report.Claims["t1"], &row)
			claim := row["claims"].(map[string]any)["c1"].(map[string]any)
			claim["content_kind"], claim["classification_reason"] = "context", "程序分类夹具，语义尚需独立复核"
			if scenario != "with_parts" {
				claim["parts"] = []any{}
			}
			if scenario == "missing_kind" {
				delete(claim, "content_kind")
			}
			if scenario == "missing_reason" {
				delete(claim, "classification_reason")
			}
			if scenario == "assertion_without_parts" {
				claim["content_kind"] = "assertion"
			}
			if scenario == "legacy" {
				b.CandidateVersion = "zhiyongli-evidence-candidate-20261209.84"
			}
			raw, _ := json.Marshal(claim)
			err := reviewedClaimReferences(b, tasks["t1"], raw)
			if (err == nil) != (scenario == "context") {
				t.Fatalf("上下文原文或分类合同不符: %v", err)
			}
			if scenario != "context" {
				return
			}
			summary, err := reviewedClaimSummary(map[string]json.RawMessage{"c1": raw}, []reviewedClaimGoal{{Goal: "实际目标", Kind: "artifact", Parts: []reviewedClaimReference{}}})
			if err != nil {
				t.Fatal(err)
			}
			if summary["parts"] != 0 || summary["fully_supported"] != false || len(summary["necessary_unresolved"].([]string)) != 1 {
				t.Fatal("上下文不能证明交付完成", summary)
			}
			if _, err := reviewedClaimSummary(map[string]json.RawMessage{"c1": raw}, []reviewedClaimGoal{{Goal: "实际目标", Kind: "artifact", Parts: []reviewedClaimReference{{Claim: "c1", Part: "p1"}}}}); err == nil {
				t.Fatal("上下文不能引用不存在的部分以支持目标")
			}
		})
	}
}

func TestReviewedWholeArtifactCoverageAndWhitespace(t *testing.T) {
	for _, scenario := range []string{"complete", "missing_tail", "false_whitespace", "hidden_candidate", "wrong_body"} {
		t.Run(scenario, func(t *testing.T) {
			b, _ := reviewedClaimsFixture(t, "external", "external", "r3")
			sha := strings.Repeat("d", 64)
			ref := func(span string) map[string]any { return map[string]any{"event_id": "r2", "span_id": span} }
			makeCitation := func(span, quote string, start, end int) reviewedCitation {
				raw, _ := json.Marshal(map[string]any{"protocol_role": "assistant", "kind": "text", "proof": map[string]any{
					"event_id": "eventr2", "record_alias": "r2", "span_id": span, "quote": quote, "start": start, "end": end, "body_sha256": sha}})
				var citation reviewedCitation
				json.Unmarshal(raw, &citation)
				return citation
			}
			b.Report.Citations["r2"] = makeCitation("L1", "甲", 0, 1)
			b.Report.Citations["tail"] = makeCitation("L2", "乙", 4, 5)
			refs := []any{ref("L1")}
			if scenario != "missing_tail" {
				refs = append(refs, ref("L2"))
			}
			b.Report.Claims["t1"], _ = json.Marshal(map[string]any{"claims": map[string]any{"c1": map[string]any{"artifact_refs": refs}}})
			runs := [][]int{{10, 1}, {32, 1}, {9, 1}}
			if scenario == "false_whitespace" {
				runs = [][]int{{65, 3}}
			}
			artifact := map[string]any{"event_id": "r2", "body_sha256": sha, "chars": 5, "kind": "text", "restricted": false, "artifact_candidate": true,
				"whitespace_windows": []any{map[string]any{"start": 1, "end": 4, "runs": runs}}}
			if scenario == "hidden_candidate" {
				artifact["artifact_candidate"] = false
			}
			if scenario == "wrong_body" {
				artifact["body_sha256"] = strings.Repeat("e", 64)
			}
			raw, _ := json.Marshal([]any{artifact})
			outcome, _ := json.Marshal(ref("L1"))
			err := reviewedTaskArtifactCoverage(b, "t1", []json.RawMessage{outcome}, raw)
			if (err == nil) != (scenario == "complete") {
				t.Fatalf("整份产物覆盖或空白检查不符: %v", err)
			}
			b.CandidateVersion = "zhiyongli-evidence-candidate-20261209.95"
			err = reviewedTaskArtifactCoverage(b, "t1", []json.RawMessage{outcome}, raw)
			if (err == nil) != (scenario == "complete" || scenario == "missing_tail") {
				t.Fatalf("关键交付核查仍须保留真实范围和字节身份: %v", err)
			}
		})
	}
}

func TestReviewedSmallClaimBatchKeepsLegacyLimit(t *testing.T) {
	b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
	var row map[string]any
	json.Unmarshal(b.Report.Claims["t1"], &row)
	claim := row["claims"].(map[string]any)["c1"].(map[string]any)
	part := claim["parts"].([]any)[0].(map[string]any)
	part["assertion"] = "答复中的结论"
	part["support_check"] = map[string]any{"source_property_quote": "独立来源正文", "property_relation": "same_property", "alternative_status": "excluded", "scenario": "合成字段", "refs": part["source_refs"]}
	parts := []any{}
	for n := 0; n < 5; n++ {
		copy := map[string]any{}
		for key, value := range part {
			copy[key] = value
		}
		copy["id"] = fmt.Sprintf("p%d", n)
		parts = append(parts, copy)
	}
	claim["parts"] = parts
	raw, _ := json.Marshal(claim)
	b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.77"
	if err := reviewedClaimReferences(b, tasks["t1"], raw); err != nil {
		t.Fatal("旧批量合同应保留", err)
	}
	b.CandidateVersion = "zhiyongli-evidence-candidate-20261208.78"
	if err := reviewedClaimReferences(b, tasks["t1"], raw); err == nil {
		t.Fatal("新版单次批量上限不能绕过")
	}
}
