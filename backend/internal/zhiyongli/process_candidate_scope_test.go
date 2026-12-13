package zhiyongli

import (
	"sort"
	"testing"
)

func TestReviewedRiskScopeKeepsCriticalAndRejectsMissingOrFalseCoverage(t *testing.T) {
	if reviewedFocusedScope("zhiyongli-evidence-candidate-20261209.94") || !reviewedFocusedScope("zhiyongli-evidence-candidate-20261209.95") {
		t.Fatal("新旧范围不能混用")
	}
	makeTargets := func() map[string]reviewedTarget {
		result := map[string]reviewedTarget{}
		for _, code := range processCodes {
			for _, suffix := range []string{"1", "2", "3"} {
				level := 3
				row := &reviewedObservation{Task: "t1", Facet: code + suffix, State: "scored", Level: &level}
				result["observation:"+code+":t1:"+row.Facet] = reviewedTarget{kind: "observation", row: row}
			}
		}
		result["task:t1"] = reviewedTarget{kind: "task"}
		return result
	}
	b := reviewedEvidence{}
	ids := []string{}
	for _, facet := range []string{"P11", "P22", "M11", "J11", "E11", "E12", "E13", "E21", "E22", "E23"} {
		ids = append(ids, "observation:"+facet[:2]+":t1:"+facet)
	}
	sort.Strings(ids)
	b.Report.Sampling.Observations = &reviewedObservationPolicy{Policy: scoringRiskReviewPolicy, Total: 24, Count: 10, IDs: ids, Note: "抽样不是全覆盖"}
	targets := makeTargets()
	if err := reviewedRiskScope(b, targets); err != nil || len(targets) != 11 {
		t.Fatalf("风险复核范围不符: %v", err)
	}
	if _, ok := targets["task:t1"]; !ok {
		t.Fatal("任务事实不能被删")
	}
	b.Report.Sampling.Observations.IDs = ids[1:]
	b.Report.Sampling.Observations.Count = 9
	if reviewedRiskScope(b, makeTargets()) == nil {
		t.Fatal("不能重新计数后跳过必要目标")
	}
}
