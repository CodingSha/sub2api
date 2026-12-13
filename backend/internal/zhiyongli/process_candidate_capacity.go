package zhiyongli

import (
	"encoding/json"
	"path"
)

// 保留原失败与费用，只接纳评分前取证的累计归属容量修复。
type reviewedCapacityRepair struct {
	Proof        json.RawMessage `json:"proof"`
	SHA          string          `json:"proof_sha256"`
	Continuation string          `json:"continuation_context_id"`
}

func validReviewedCapacityRepair(repair *reviewedCapacityRepair, directory, caseID, nextContext, nextDirectory, implementation string, cumulative, total, corrected int, artifacts map[string]string) bool {
	if repair == nil || repair.Continuation != nextContext || !hashValid(nextContext) {
		return false
	}
	var proof struct {
		Version        string            `json:"version"`
		Parent         string            `json:"parent"`
		Root           string            `json:"root_recovery_directory"`
		Case           string            `json:"case_id"`
		Old            string            `json:"old_version"`
		New            string            `json:"new_version"`
		Used           int               `json:"cumulative_requests"`
		Limit          int               `json:"request_limit"`
		Total          int               `json:"tool_errors"`
		Corrected      int               `json:"corrected_program_tool_errors"`
		Effective      int               `json:"effective_tool_errors"`
		Adopted        *bool             `json:"failed_arguments_adopted"`
		Import         *bool             `json:"production_import_allowed"`
		Implementation json.RawMessage   `json:"new_implementation"`
		Files          map[string]string `json:"files"`
		Calls          []struct {
			Context   string `json:"context_id"`
			Request   int    `json:"request_number"`
			ID        string `json:"tool_call_id"`
			Arguments string `json:"arguments_sha256"`
			Delivered string `json:"delivered_results_sha256"`
			Before    int    `json:"before"`
			After     int    `json:"after"`
		} `json:"corrected_calls"`
		Segments []struct {
			Directory string `json:"directory"`
			Context   string `json:"context_id"`
			Requests  int    `json:"requests"`
			Used      int    `json:"cumulative_requests"`
			Errors    int    `json:"tool_errors"`
			Corrected int    `json:"corrected_program_tool_errors"`
		} `json:"segments"`
	}
	sha, err := planJSONHash(repair.Proof)
	if json.Unmarshal(repair.Proof, &proof) != nil || err != nil || sha != repair.SHA {
		return false
	}
	newSHA, err := planJSONHash(proof.Implementation)
	if err != nil || newSHA != implementation || proof.Version != "zhiyongli-attribution-capacity-recovery-20261210.1" ||
		proof.Parent != directory || proof.Root != nextDirectory || proof.Case != caseID ||
		proof.Old != "zhiyongli-evidence-candidate-20261210.103" || proof.New != "zhiyongli-evidence-candidate-20261210.104" ||
		proof.Used != cumulative || cumulative <= 0 || cumulative >= 100 || proof.Limit != 100 ||
		proof.Total != total || total != 10 || proof.Corrected != corrected || corrected <= 0 || corrected > total ||
		proof.Effective != total-corrected || proof.Effective >= 10 || len(proof.Calls) != corrected ||
		proof.Adopted == nil || *proof.Adopted || proof.Import == nil || *proof.Import ||
		!hashValid(artifacts[path.Join(nextDirectory, "capacity-recovery.json")]) {
		return false
	}
	used, errors, credits := 0, 0, 0
	contexts := map[string]int{}
	for _, row := range proof.Segments {
		raw, _ := json.Marshal(row.Directory)
		context, _ := planJSONHash(raw)
		if context != row.Context || contexts[context] != 0 || row.Requests <= 0 || row.Used != used+row.Requests ||
			row.Errors < errors || row.Corrected < credits || row.Corrected > row.Errors {
			return false
		}
		contexts[context] = row.Requests
		used, errors, credits = row.Used, row.Errors, row.Corrected
		for _, name := range []string{"run-state.json", "manifest.json", "events.ndjson", "implementation-manifest.json"} {
			if !hashValid(proof.Files[path.Join(row.Directory, name)]) {
				return false
			}
		}
	}
	if used != cumulative || errors != total || credits != corrected || len(proof.Segments) == 0 || proof.Segments[len(proof.Segments)-1].Directory != directory || !hashValid(proof.Files[path.Join(directory, "task-agent-staged.json")]) {
		return false
	}
	seen := map[string]bool{}
	for _, call := range proof.Calls {
		key := call.Context + ":" + call.ID
		if seen[key] || call.ID == "" || call.Request <= 0 || call.Request > contexts[call.Context] ||
			!hashValid(call.Arguments) || !hashValid(call.Delivered) || call.Before != 100 || call.After <= 100 {
			return false
		}
		seen[key] = true
	}
	for name, signature := range proof.Files {
		if !path.IsAbs(name) || !hashValid(signature) || artifacts[name] != signature {
			return false
		}
	}
	return true
}
