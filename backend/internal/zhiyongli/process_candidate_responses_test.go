package zhiyongli

import (
	"encoding/json"
	"os"
	"testing"
)

func TestReviewedTaskResponseOriginalClaimFromPython(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_TASK_RESPONSE_FIXTURE")
	if filename == "" {
		t.Skip("未指定真实来源的程序参数对照")
	}
	var input struct {
		Bundle reviewedEvidence `json:"bundle"`
		Task   reviewedTask     `json:"task"`
		Claim  json.RawMessage  `json:"claim"`
	}
	body, err := os.ReadFile(filename)
	if err != nil || json.Unmarshal(body, &input) != nil {
		t.Fatal("真实来源对照无法读取", err)
	}
	if err := reviewedClaimReferences(input.Bundle, input.Task, input.Claim); err != nil {
		t.Fatal("对应答复及显式原引用选择应通过结构核验", err)
	}
	input.Bundle.CandidateVersion = "zhiyongli-evidence-candidate-20261210.106"
	if reviewedClaimReferences(input.Bundle, input.Task, input.Claim) == nil {
		t.Fatal("旧版本不能追认新原文资格或引用选择器")
	}
}

func TestReviewedTaskResponsesKeepRequestAndPersonBoundary(t *testing.T) {
	raw := func(value any) json.RawMessage {
		body, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		return body
	}
	b := reviewedEvidence{CandidateVersion: "zhiyongli-evidence-candidate-20261210.107"}
	ref := raw(map[string]string{"event_id": "r1", "quote": "请核对"})
	input := reviewedCitation{Role: "user", Kind: "text", Attribution: "person_instruction", Proof: map[string]json.RawMessage{
		"event_id": raw("event-1"), "record_alias": raw("r1"), "quote": raw("请核对"),
		"source": raw(map[string]any{"request_row": 7, "side": "request"}),
	}}
	response := reviewedCitation{Role: "assistant", Kind: "text", Proof: map[string]json.RawMessage{
		"event_id": raw("event-2"), "record_alias": raw("r2"), "quote": raw("核对答复"),
		"source": raw(map[string]any{"request_row": 7, "side": "response"}),
	}}
	b.Report.Citations = map[string]reviewedCitation{"input": input, "response": response}
	b.Analysis.Input = append(b.Analysis.Input, struct {
		Event string `json:"event_id"`
		Kind  string `json:"kind"`
	}{Event: "r1", Kind: "person_instruction"})
	task := reviewedTask{ID: "t1", Process: []reviewedFact{{Subject: "person_instruction", Stage: "delegation", Refs: []json.RawMessage{ref}}}}
	if !reviewedTaskResponses(b, task)["r2"] {
		t.Fatal("本任务本人输入的对应答复应可供核查")
	}
	for _, change := range []struct {
		role, kind, side string
		request          int
	}{
		{"assistant", "text", "response", 8}, {"assistant", "text", "request", 7},
		{"user", "text", "response", 7}, {"assistant", "reasoning", "response", 7},
	} {
		response.Role, response.Kind = change.role, change.kind
		response.Proof["source"] = raw(map[string]any{"request_row": change.request, "side": change.side})
		b.Report.Citations["response"] = response
		if len(reviewedTaskResponses(b, task)) != 0 {
			t.Fatal("跨请求、输入或内部推理不能变成任务答复")
		}
	}
	response.Role, response.Kind = "assistant", "text"
	response.Proof["source"] = raw(map[string]any{"request_row": 7, "side": "response"})
	b.Report.Citations["response"] = response
	for _, stage := range []string{"background", "unresolved"} {
		task.Process[0].Stage = stage
		if len(reviewedTaskResponses(b, task)) != 0 {
			t.Fatal("背景或未明事实不能授予对应答复资格")
		}
	}
	task.Process[0].Stage = "delegation"
	b.CandidateVersion = "zhiyongli-evidence-candidate-20261210.106"
	if len(reviewedTaskResponses(b, task)) != 0 {
		t.Fatal("旧冻结版本行为须保持")
	}
}
