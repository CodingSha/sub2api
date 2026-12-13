package zhiyongli

import (
	"encoding/json"
	"os"
	"testing"
)

func TestReviewedCapacityRepairFromPython(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_CAPACITY_ADMISSION_FIXTURE")
	if filename == "" {
		t.Skip("未指定Python原生容量恢复输入")
	}
	raw, err := os.ReadFile(filename)
	var input struct {
		Repair         *reviewedCapacityRepair `json:"repair"`
		Directory      string                  `json:"directory"`
		Case           string                  `json:"case_id"`
		NextContext    string                  `json:"next_context"`
		NextDirectory  string                  `json:"next_directory"`
		Implementation string                  `json:"implementation_sha256"`
		Cumulative     int                     `json:"cumulative_requests"`
		Errors         int                     `json:"tool_errors"`
		Corrected      int                     `json:"corrected_program_tool_errors"`
		Artifacts      map[string]string       `json:"artifacts"`
	}
	if err != nil || json.Unmarshal(raw, &input) != nil {
		t.Fatal("原生容量恢复输入无效", err)
	}
	check := func(p *reviewedCapacityRepair) bool {
		return validReviewedCapacityRepair(p, input.Directory, input.Case, input.NextContext, input.NextDirectory, input.Implementation, input.Cumulative, input.Errors, input.Corrected, input.Artifacts)
	}
	if !check(input.Repair) || check(nil) {
		t.Fatal("原始容量故障证明必须通过，缺少证明必须拒绝")
	}
	for key, value := range map[string]any{"case_id": "foreign", "cumulative_requests": 0, "request_limit": 101, "tool_errors": 4, "corrected_program_tool_errors": 10, "effective_tool_errors": 0, "failed_arguments_adopted": true, "production_import_allowed": true, "corrected_calls": []any{}, "new_version": "changed"} {
		var proof map[string]any
		json.Unmarshal(input.Repair.Proof, &proof)
		proof[key] = value
		changed, _ := json.Marshal(proof)
		sha, _ := planJSONHash(changed)
		if check(&reviewedCapacityRepair{Proof: changed, SHA: sha, Continuation: input.Repair.Continuation}) {
			t.Fatal("重新签摘要不能绕过容量恢复合同", key)
		}
	}
	for name := range input.Artifacts {
		old := input.Artifacts[name]
		delete(input.Artifacts, name)
		var proof struct {
			Files map[string]string `json:"files"`
		}
		json.Unmarshal(input.Repair.Proof, &proof)
		if _, required := proof.Files[name]; required && check(input.Repair) {
			t.Fatal("不能删除原失败证据", name)
		}
		input.Artifacts[name] = old
	}
}
