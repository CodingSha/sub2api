package zhiyongli

import (
	"encoding/json"
	"fmt"
	"testing"
)

func TestReviewedItemTaskSelectionKeepsAllItemsAndRejectsOmissions(t *testing.T) {
	selected := map[string]bool{"t1": true, "t2": true, "t3": true, "t4": true, "not-selected": false}
	checks := []map[string]any{}
	for n, code := range processCodes {
		checks = append(checks, map[string]any{"item_code": code, "task_ids": []string{fmt.Sprintf("t%d", n/2+1)}, "reason": "合成范围，不判定员工能力"})
	}
	makeBundle := func(rows []map[string]any, version string) reviewedEvidence {
		var b reviewedEvidence
		raw, err := json.Marshal(map[string]any{"candidate_version": version, "selection": map[string]any{"counter_checks": rows}})
		if err != nil || json.Unmarshal(raw, &b) != nil {
			t.Fatal("程序范围装配失败", err)
		}
		return b
	}
	version := "zhiyongli-evidence-candidate-20261210.108"
	b := makeBundle(checks, version)
	mapping, err := reviewedItemTaskSelection(b, selected)
	if err != nil || len(mapping) != 8 {
		t.Fatal("八个子项应全部保留", err)
	}
	count := 0
	for _, tasks := range mapping {
		count += len(tasks) * 3
	}
	if count != 24 {
		t.Fatal("每项三个判据应保留，不机械扩成96", count)
	}
	legacy, err := reviewedItemTaskSelection(makeBundle(nil, "zhiyongli-evidence-candidate-20261210.107"), selected)
	if err != nil || len(legacy["P1"]) != 4 {
		t.Fatal("旧版范围必须保持", err)
	}
	for _, kind := range []string{"missing-item", "duplicate-item", "duplicate-task", "unselected-task", "missing-task", "empty-reason"} {
		raw, _ := json.Marshal(checks)
		var rows []map[string]any
		json.Unmarshal(raw, &rows)
		switch kind {
		case "missing-item":
			rows = rows[:7]
		case "duplicate-item":
			rows[7]["item_code"] = "P1"
		case "duplicate-task":
			rows[0]["task_ids"] = []string{"t1", "t1"}
		case "unselected-task":
			rows[0]["task_ids"] = []string{"not-selected"}
		case "missing-task":
			rows[6]["task_ids"], rows[7]["task_ids"] = []string{"t3"}, []string{"t3"}
		case "empty-reason":
			rows[0]["reason"] = " "
		}
		if _, err := reviewedItemTaskSelection(makeBundle(rows, version), selected); err == nil {
			t.Fatal("不完整或跨范围选择应拒绝", kind)
		}
	}
}

func TestReviewedSourceCandidateLinksRecomputeFromOriginalPersonRefs(t *testing.T) {
	// 两个候选对应同一个已存任务；关系依据是输入发生，不依赖编号相同。
	fixture := map[string]any{
		"candidate_version": "zhiyongli-evidence-candidate-20261210.110",
		"source_inventory": map[string]any{"groups": map[string]any{
			"g1": map[string]any{"occurrence_ids": []string{"r1"}},
			"g2": map[string]any{"occurrence_ids": []string{"r2"}},
			"g3": map[string]any{"occurrence_ids": []string{"r3"}},
		}},
		"source_dispositions": map[string]any{
			"g1": map[string]any{"group_id": "g1", "disposition": "task", "task_id": "candidate-A"},
			"g2": map[string]any{"group_id": "g2", "disposition": "task", "task_id": "candidate-B"},
			"g3": map[string]any{"group_id": "g3", "disposition": "task", "task_id": "not-reviewed"},
		},
		"initial_analysis": map[string]any{"tasks": []any{map[string]any{
			"id": "actual-task-name", "process": []any{
				map[string]any{"id": "f1", "subject": "person_instruction", "evidence_stage": "current_instruction", "refs": []any{map[string]any{"event_id": "real-event-1", "span_id": "L1"}}},
				map[string]any{"id": "f2", "subject": "person_instruction", "evidence_stage": "feedback_response", "refs": []any{map[string]any{"event_id": "r2", "span_id": "L1"}}},
			},
		}}},
	}
	declarations := []map[string]any{{"task_id": "actual-task-name", "selected": true, "scene": "合成校验", "reason": "同一目标的实际初始输入和后续反馈",
		"stages": []string{"current_instruction", "feedback_response"}, "source_candidate_ids": []string{"candidate-A", "candidate-B"}}}
	bindings := map[string]any{"actual-task-name": map[string]any{"candidate-A": []string{"r1"}, "candidate-B": []string{"r2"}}}
	unselected := []map[string]any{{"candidate_ids": []string{"not-reviewed"}, "reason": "合成未取证说明，仍保留独立抽查"}}
	fixture["selection"] = map[string]any{"tasks": declarations, "source_candidate_bindings": bindings,
		"source_occurrence_bindings": map[string]any{"actual-task-name": []string{"r1", "r2"}}, "unselected_candidates": unselected}
	fixture["candidate_report"] = map[string]any{"coverage": map[string]any{"source_candidate_selection": map[string]any{
		"policy_id": "zhiyongli-source-candidate-links-20261210.1", "bindings": bindings, "tasks": declarations, "unselected_candidates": unselected, "limitation": "仅位置关联，不证明语义覆盖",
	}}}
	aliases := map[string]string{"real-event-1": "r1", "r1": "r1", "r2": "r2", "r3": "r3"}
	makeBundle := func() reviewedEvidence {
		raw, _ := json.Marshal(fixture)
		var b reviewedEvidence
		if err := json.Unmarshal(raw, &b); err != nil {
			t.Fatal(err)
		}
		return b
	}
	check := func(b reviewedEvidence) error {
		tasks := map[string]reviewedTask{}
		for _, task := range b.Analysis.Tasks {
			tasks[task.ID] = task
		}
		return reviewedSourceCandidateBindings(b, tasks, aliases)
	}
	if err := check(makeBundle()); err != nil {
		t.Fatal("编号不同但真实输入精确关联应通过", err)
	}
	for _, kind := range []string{"no-person", "wrong-input", "missing-link", "duplicate-link", "unexplained-candidate", "overlap", "forged-stage", "forged-binding", "report-omission"} {
		b := makeBundle()
		switch kind {
		case "no-person":
			b.Analysis.Tasks[0].Process[0].Subject = "assistant_claim"
		case "wrong-input":
			b.Analysis.Tasks[0].Process[0].Refs = []json.RawMessage{json.RawMessage(`{"event_id":"r3","span_id":"L1"}`)}
		case "missing-link":
			b.Selection.Tasks[0].Candidates = nil
		case "duplicate-link":
			b.Selection.Tasks[0].Candidates = append(b.Selection.Tasks[0].Candidates, "candidate-A")
		case "unexplained-candidate":
			b.Selection.UnselectedCandidates = nil
		case "overlap":
			b.Selection.UnselectedCandidates[0].Candidates = []string{"candidate-A"}
		case "forged-stage":
			b.Selection.Tasks[0].Stages = append(b.Selection.Tasks[0].Stages, "agent_execution")
		case "forged-binding":
			b.Selection.SourceBindings["actual-task-name"]["candidate-A"] = []string{"r3"}
		case "report-omission":
			b.Report.Coverage.SourceCandidates = nil
		}
		if err := check(b); err == nil {
			t.Fatal("来源关系不能由布尔声明或重签名替代", kind)
		}
	}
	b := makeBundle()
	b.CandidateVersion = "zhiyongli-evidence-candidate-20261210.109"
	b.Selection.SourceBindings = nil
	b.Report.Coverage.SourceCandidates = nil
	if err := check(b); err != nil {
		t.Fatal("旧版冻结解释保持", err)
	}
}
