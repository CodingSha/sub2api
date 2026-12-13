package zhiyongli

import (
	"encoding/json"
	"testing"
)

func TestReviewedDerivedClaimInputKeepsOriginalModelShape(t *testing.T) {
	version := "zhiyongli-evidence-candidate-20261210.111"
	makeClaim := func() map[string]any {
		return map[string]any{"id": "c1", "content_kind": "assertion", "artifact_refs_derived": true,
			"artifact_refs": []any{map[string]any{"event_id": "r2", "span_id": "L1"}},
			"parts":         []any{map[string]any{"artifact_refs": []any{map[string]any{"event_id": "r2", "span_id": "L1"}}}},
			"input_sha256":  "retained", "judgment_context_id": "retained"}
	}
	input, err := reviewedClaimInput(version, makeClaim())
	if err != nil || input["artifact_refs"] != nil || input["artifact_refs_derived"] != nil || input["input_sha256"] != nil {
		t.Fatal("原始提交形状不能包含程序派生字段", err)
	}
	for _, kind := range []string{"expanded", "omitted", "context", "false-flag", "legacy"} {
		claim := makeClaim()
		current := version
		switch kind {
		case "expanded":
			claim["artifact_refs"] = []any{map[string]any{"event_id": "r3", "span_id": "L1"}}
		case "omitted":
			claim["artifact_refs"] = []any{}
		case "context":
			claim["content_kind"] = "context"
		case "false-flag":
			claim["artifact_refs_derived"] = false
		case "legacy":
			current = "zhiyongli-evidence-candidate-20261210.110"
		}
		if _, err := reviewedClaimInput(current, claim); err == nil {
			t.Fatal("即使重签摘要也不能改派生范围或旧合同", kind)
		}
	}
}

func TestReviewedNestedScopeRetainsOriginalShapeWithoutChangingUnknown(t *testing.T) {
	makeClaim := func() map[string]any {
		return map[string]any{"content_kind": "assertion", "scope_fields_nested": true,
			"parts": []any{map[string]any{"id": "p1", "scope_status": "unresolved", "scope_refs": []any{}}}}
	}
	version := "zhiyongli-evidence-candidate-20261210.112"
	claim := makeClaim()
	before := reviewedClaimHash(claim)
	input, err := reviewedClaimInput(version, claim)
	if err != nil {
		t.Fatal(err)
	}
	part := input["parts"].([]any)[0].(map[string]any)
	scope := part["scope"].(map[string]any)
	if scope["status"] != "unresolved" || len(scope["refs"].([]any)) != 0 || part["scope_status"] != nil || input["scope_fields_nested"] != nil || reviewedClaimHash(claim) != before {
		t.Fatal("原始范围与未知必须保留，不能修改已存对象")
	}
	for _, kind := range []string{"legacy", "false-flag", "context", "matched-empty", "duplicate"} {
		claim := makeClaim()
		current := version
		part := claim["parts"].([]any)[0].(map[string]any)
		switch kind {
		case "legacy":
			current = "zhiyongli-evidence-candidate-20261210.111"
		case "false-flag":
			claim["scope_fields_nested"] = false
		case "context":
			claim["content_kind"] = "context"
		case "matched-empty":
			part["scope_status"] = "matched"
		case "duplicate":
			part["scope"] = map[string]any{"status": "matched"}
		}
		if _, err := reviewedClaimInput(current, claim); err == nil {
			t.Fatal("范围字段不能被补造或追认至旧合同", kind)
		}
	}
}

func TestReviewedDerivedClaimReferencesKeepRolesAndLiteralSelectors(t *testing.T) {
	for _, kind := range []string{"valid", "bad-selector", "source-as-artifact", "answer-self-proof", "legacy-selector"} {
		b, tasks := reviewedClaimsFixture(t, "external", "external", "r3")
		b.CandidateVersion = "zhiyongli-evidence-candidate-20261210.111"
		person := b.Report.Citations["r1"]
		person.Attribution = "person_instruction"
		person.Proof["start"], person.Proof["end"] = json.RawMessage(`0`), json.RawMessage(`8`)
		b.Report.Citations["r1"] = person
		var row map[string]any
		json.Unmarshal(b.Report.Claims["t1"], &row)
		claim := row["claims"].(map[string]any)["c1"].(map[string]any)
		claim["content_kind"], claim["classification_reason"] = "assertion", "合成原文定位，不证明员工评分正确"
		part := claim["parts"].([]any)[0].(map[string]any)
		part["assertion"] = "@artifact:0"
		part["support_check"] = map[string]any{"alternative_status": "excluded", "scenario": "合成外部来源，不以选择器证明正确",
			"refs": part["source_refs"], "source_property_quote": "独立来源正文", "property_relation": "same_property"}
		claim["artifact_refs_derived"] = true
		switch kind {
		case "bad-selector":
			part["assertion"] = "@artifact:01"
		case "source-as-artifact":
			ref := []any{map[string]any{"event_id": "r1", "span_id": "L1"}}
			part["artifact_refs"], claim["artifact_refs"] = ref, ref
		case "answer-self-proof":
			part["source_refs"] = part["artifact_refs"]
		case "legacy-selector":
			b.CandidateVersion = "zhiyongli-evidence-candidate-20261210.110"
			delete(claim, "artifact_refs_derived")
		}
		raw, _ := json.Marshal(claim)
		err := reviewedClaimReferences(b, tasks["t1"], raw)
		if (err == nil) != (kind == "valid") {
			t.Fatal("定位选择器不能放宽角色、独立来源或旧版本", kind, err)
		}
	}
}

func TestReviewedArtifactPropertySelectorCannotReplaceActualSource(t *testing.T) {
	for _, tc := range []struct {
		name, version, kind, source, selector string
		valid                                 bool
	}{
		{"literal_covered", "114", "artifact", "r2", "@artifact:0", true},
		{"other_source", "114", "artifact", "r3", "@artifact:0", false},
		{"external_self_proof", "114", "external", "r2", "@artifact:0", false},
		{"bad_index", "114", "artifact", "r2", "@artifact:01", false},
		{"legacy_unchanged", "113", "artifact", "r2", "@artifact:0", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			b, tasks := reviewedClaimsFixture(t, tc.kind, tc.kind, tc.source)
			b.CandidateVersion = "zhiyongli-evidence-candidate-20261210." + tc.version
			person := b.Report.Citations["r1"]
			person.Attribution = "person_instruction"
			person.Proof["start"], person.Proof["end"] = json.RawMessage(`0`), json.RawMessage(`8`)
			b.Report.Citations["r1"] = person
			var row map[string]any
			json.Unmarshal(b.Report.Claims["t1"], &row)
			claim := row["claims"].(map[string]any)["c1"].(map[string]any)
			claim["content_kind"], claim["classification_reason"], claim["artifact_refs_derived"] = "assertion", "仅验证选择器和原文来源边界", true
			part := claim["parts"].([]any)[0].(map[string]any)
			part["assertion"] = "@artifact:0"
			part["support_check"] = map[string]any{"alternative_status": "excluded", "scenario": "只核原句覆盖，不证明外部事实", "refs": part["source_refs"], "source_property_quote": tc.selector, "property_relation": "same_property"}
			raw, _ := json.Marshal(claim)
			err := reviewedClaimReferences(b, tasks["t1"], raw)
			if (err == nil) != tc.valid {
				t.Fatalf("产物选择器不能替换来源或改变旧合同: %v", err)
			}
		})
	}
}
