package zhiyongli

import (
	"encoding/json"
	"testing"
)

func reviewedConstructionFixture(t *testing.T) (reviewedEvidence, reviewedTask, map[string]any) {
	t.Helper()
	b, tasks := reviewedClaimsFixture(t, "artifact", "artifact", "r2")
	b.CandidateVersion = "zhiyongli-evidence-candidate-20261209.97"
	var root map[string]any
	json.Unmarshal(b.Report.Claims["t1"], &root)
	claim := root["claims"].(map[string]any)["c1"].(map[string]any)
	claim["content_kind"], claim["classification_reason"] = "assertion", "合成文档正文属性"
	part := claim["parts"].([]any)[0].(map[string]any)
	part["assertion"] = "答复中的结论"
	part["support_check"] = map[string]any{"alternative_status": "excluded", "scenario": "合成联合来源，不证明真实语义", "refs": part["source_refs"], "source_property_quote": "答复中的结论", "property_relation": "same_property"}
	claim["construction"] = map[string]any{
		"receipt_refs":   []any{map[string]any{"event_id": "r3", "span_id": "L1"}},
		"metadata_refs":  []any{map[string]any{"event_id": "r2", "observation": "occurrence"}, map[string]any{"event_id": "r3", "observation": "occurrence"}},
		"payload_status": "literal_artifact_content", "execution_status": "confirmed_success", "explanation": "模型判断正文及成功回执，不将写入当作外部事实正确",
	}
	for _, alias := range []string{"r2", "r3"} {
		citation := b.Report.Citations[alias]
		if alias == "r2" {
			citation.Kind = "tool_call"
		}
		citation.Proof["source"] = json.RawMessage(`{"request_row":7}`)
		b.Report.Citations[alias] = citation
		header := map[string]any{"event_id": alias, "protocol_role": citation.Role, "kind": citation.Kind, "call_id": "call-fixture", "session_id": "session-fixture", "restricted": false, "requires_input_attribution": false}
		encoded, _ := json.Marshal(map[string]any{"protocol_role": citation.Role, "kind": citation.Kind, "proof": map[string]any{"event_id": "event" + alias, "record_alias": alias, "observation": "occurrence", "metadata": header}})
		var metadata reviewedCitation
		json.Unmarshal(encoded, &metadata)
		b.Report.Citations[alias+":meta"] = metadata
	}
	task := tasks["t1"]
	task.Process = append(task.Process[:1:1], task.Process[2:]...)
	return b, task, claim
}

func TestReviewedConstructionRequiresTaskBoundMatchingMetadataAndKeepsUnknown(t *testing.T) {
	for _, name := range []string{"current", "same_session", "unknown", "failed", "ordinary_call", "old_contract", "foreign_call", "empty_session", "cross_task", "missing_metadata", "extra_metadata", "background", "restricted", "self_metadata", "external", "execution", "unknown_support", "instruction_support", "context"} {
		t.Run(name, func(t *testing.T) {
			b, task, claim := reviewedConstructionFixture(t)
			construction := claim["construction"].(map[string]any)
			part := claim["parts"].([]any)[0].(map[string]any)
			valid := false
			mutateMetadata := func(key string, value any) {
				citation := b.Report.Citations["r2:meta"]
				var header map[string]any
				json.Unmarshal(citation.Proof["metadata"], &header)
				header[key] = value
				citation.Proof["metadata"], _ = json.Marshal(header)
				b.Report.Citations["r2:meta"] = citation
			}
			switch name {
			case "current":
				valid = true
			case "same_session":
				b.Report.Citations["r2"].Proof["source"] = json.RawMessage(`{"request_row":8}`)
				valid = true
			case "unknown", "failed":
				if name == "unknown" {
					construction["payload_status"] = "instructions_or_unknown"
				} else {
					construction["execution_status"] = "failed_or_unknown"
				}
				part["relation"] = "unresolved"
				valid = true
			case "ordinary_call":
				delete(claim, "construction")
			case "old_contract":
				b.CandidateVersion = "zhiyongli-evidence-candidate-20261209.96"
			case "foreign_call":
				mutateMetadata("call_id", "other")
			case "empty_session":
				mutateMetadata("session_id", "")
				b.Report.Citations["r2"].Proof["source"] = json.RawMessage(`{"request_row":8}`)
			case "cross_task":
				task.Process = task.Process[:1]
			case "missing_metadata":
				construction["metadata_refs"] = construction["metadata_refs"].([]any)[:1]
			case "extra_metadata":
				construction["metadata_refs"] = append(construction["metadata_refs"].([]any), map[string]any{"event_id": "r1", "observation": "occurrence"})
			case "background":
				mutateMetadata("context_only", true)
			case "restricted":
				mutateMetadata("restricted", true)
			case "self_metadata":
				mutateMetadata("event_id", "r3")
			case "external", "execution":
				part["kind"] = name
			case "unknown_support":
				construction["execution_status"] = "failed_or_unknown"
			case "instruction_support":
				construction["payload_status"] = "instructions_or_unknown"
			case "context":
				claim["content_kind"] = "context"
			}
			// 即使调用者重新计算摘要，也必须重新核正文、任务和真实关系。
			input := map[string]any{}
			for key, value := range claim {
				if key != "input_sha256" && key != "judgment_context_id" {
					input[key] = value
				}
			}
			claim["input_sha256"] = reviewedClaimHash(input)
			raw, _ := json.Marshal(claim)
			err := reviewedClaimReferences(b, task, raw)
			if (err == nil) != valid {
				t.Fatalf("联合正文准入或未知边界不符: %v", err)
			}
		})
	}
}

func TestReviewedConstructionScopeIsLimitedToArtifactAssessment(t *testing.T) {
	b, task, claim := reviewedConstructionFixture(t)
	raw, _ := json.Marshal(claim)
	row, _ := json.Marshal(map[string]any{"claims": map[string]json.RawMessage{"c1": raw}})
	b.Report.Claims["t1"] = row
	events, err := reviewedTaskConstructionEvents(b, task)
	if err != nil || !events["r2"] || !events["eventr2"] || events["r3"] {
		t.Fatal("联合载荷扩展范围不符", err)
	}
	// 载荷扩展不改变本人来源集合。
	decision := map[string]any{"behavior_kind": "instruction", "behavior_status": "observed", "behavior_refs": []any{map[string]any{"event_id": "r2", "span_id": "L1"}}, "scope_refs": []any{}, "requirements": []any{}}
	encoded, _ := json.Marshal(decision)
	if _, err := reviewedDecision(encoded, events, map[string]bool{"r1": true}); err == nil {
		t.Fatal("AI写入载荷不能变成本人行为")
	}
}

func TestReviewedConstructionRestoresReportCitationKeysWithoutExpandingOtherTasks(t *testing.T) {
	b, _, claim := reviewedConstructionFixture(t)
	row, _ := json.Marshal(map[string]any{"claims": map[string]any{"c1": claim}})
	body := map[string]any{"citations": b.Report.Citations, "claim_support": map[string]json.RawMessage{"t1": row},
		"tasks": []any{map[string]any{"id": "t1", "process": []any{map[string]any{"refs": []string{"r1", "r3"}}}}, map[string]any{"id": "t2", "process": []any{}}}}
	raw, _ := json.Marshal(body)
	events, err := reviewedReportConstruction(raw, b.CandidateVersion)
	if err != nil || !events["t1"]["eventr2"] || len(events["t2"]) != 0 {
		t.Fatal("报告引用键转换后联合证据未保持", err)
	}
	if _, err := reviewedReportConstruction(raw, "zhiyongli-evidence-candidate-20261209.96"); err == nil {
		t.Fatal("旧报告合同不得追认新字段")
	}
}
