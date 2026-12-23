package zhiyongli

import (
	"encoding/json"
	"os"
	"testing"
)

// 原生Python证明通过，重新计算摘要也不能扩大这一次恢复的边界。
func TestReviewedHintRepairFromPython(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_HINT_ADMISSION_FIXTURE")
	if filename == "" {
		t.Skip("未指定提示误拒的私有原生证明")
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
		t.Fatal("提示恢复输入无效", err)
	}
	check := func(repair *reviewedCapacityRepair) bool {
		return validReviewedCapacityRepair(repair, input.Directory, input.Case, input.NextContext, input.NextDirectory, input.Implementation, input.Cumulative, input.Errors, input.Corrected, input.Artifacts)
	}
	if !check(input.Repair) || check(nil) {
		t.Fatal("真实提示误拒证明必须通过，缺证必须拒绝")
	}
	for key, value := range map[string]any{"version": "unknown", "case_id": "foreign", "cumulative_requests": 0, "request_limit": 101, "tool_errors": 9, "corrected_program_tool_errors": 9, "effective_tool_errors": 1, "failed_arguments_adopted": true, "saved_facts_adopted": true, "production_import_allowed": true, "corrected_calls": []any{}, "new_version": "changed"} {
		var proof map[string]any
		json.Unmarshal(input.Repair.Proof, &proof)
		proof[key] = value
		changed, _ := json.Marshal(proof)
		sha, _ := planJSONHash(changed)
		if check(&reviewedCapacityRepair{Proof: changed, SHA: sha, Continuation: input.Repair.Continuation}) {
			t.Fatal("不能靠重签摘要扩大恢复边界", key)
		}
	}
	for name, signature := range input.Artifacts {
		delete(input.Artifacts, name)
		if check(input.Repair) {
			t.Fatal("不能删除原始证明或恢复凭据", name)
		}
		input.Artifacts[name] = signature
	}
}
