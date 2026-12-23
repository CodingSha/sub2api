package zhiyongli

import (
	"encoding/json"
	"path"
	"strings"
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
		Version           string            `json:"version"`
		Parent            string            `json:"parent"`
		Root              string            `json:"root_recovery_directory"`
		Case              string            `json:"case_id"`
		Old               string            `json:"old_version"`
		New               string            `json:"new_version"`
		Used              int               `json:"cumulative_requests"`
		Limit             int               `json:"request_limit"`
		Total             int               `json:"tool_errors"`
		Corrected         int               `json:"corrected_program_tool_errors"`
		Effective         int               `json:"effective_tool_errors"`
		Adopted           *bool             `json:"failed_arguments_adopted"`
		Import            *bool             `json:"production_import_allowed"`
		Implementation    json.RawMessage   `json:"new_implementation"`
		OldImplementation map[string]string `json:"old_implementation"`
		FactsAdopted      *bool             `json:"saved_facts_adopted"`
		Files             map[string]string `json:"files"`
		Calls             []struct {
			Context   string `json:"context_id"`
			Request   int    `json:"request_number"`
			ID        string `json:"tool_call_id"`
			Arguments string `json:"arguments_sha256"`
			Delivered string `json:"delivered_results_sha256"`
			Before    int    `json:"before"`
			After     int    `json:"after"`
			Adopted   *bool  `json:"failed_arguments_adopted"`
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
	hint := proof.Version == "zhiyongli-progress-hint-recovery-20261223.1"
	proofFile := "capacity-recovery.json"
	if hint {
		proofFile = "hint-recovery.json"
		if proof.Case != "42bfb96adb5e0af8a29753f0c378fd915eb91abadee37bcd8ff513618a6363cc" ||
			proof.Old != "zhiyongli-evidence-candidate-20261210.116" || proof.New != proof.Old ||
			cumulative != 20 || corrected != 10 || proof.FactsAdopted == nil || *proof.FactsAdopted || len(proof.Segments) != 1 {
			return false
		}
		for _, name := range []string{"task-agent-staged.json", "candidate-selection.json", "candidate-task-claims.json", "submitted.json", "report.json", "resume-parent.json", "hint-recovery.json", "capacity-recovery.json"} {
			if _, exists := proof.Files[path.Join(directory, name)]; exists {
				return false
			}
		}
		var next map[string]string
		if json.Unmarshal(proof.Implementation, &next) != nil || len(proof.OldImplementation) == 0 {
			return false
		}
		allowed := map[string]bool{"candidate_contract.cjs": true, "candidate_execution_hints.cjs": true, "probe_budget.cjs": true, "production_runner.py": true, "candidate_run.py": true}
		for name, signature := range proof.OldImplementation {
			if !hashValid(signature) || proof.Files[path.Join(directory, "implementation/tools/zhiyongli/rebuild", name)] != signature {
				return false
			}
			isTest := strings.HasPrefix(name, "test_") || strings.HasSuffix(name, ".test.cjs")
			if !allowed[name] && !isTest && next[name] != signature {
				return false
			}
		}
	} else if proof.Version != "zhiyongli-attribution-capacity-recovery-20261210.1" ||
		proof.Old != "zhiyongli-evidence-candidate-20261210.103" || proof.New != "zhiyongli-evidence-candidate-20261210.104" {
		return false
	}
	if err != nil || newSHA != implementation ||
		proof.Parent != directory || proof.Root != nextDirectory || proof.Case != caseID ||
		proof.Used != cumulative || cumulative <= 0 || cumulative >= 100 || proof.Limit != 100 ||
		proof.Total != total || total != 10 || proof.Corrected != corrected || corrected <= 0 || corrected > total ||
		proof.Effective != total-corrected || proof.Effective >= 10 || len(proof.Calls) != corrected ||
		proof.Adopted == nil || *proof.Adopted || proof.Import == nil || *proof.Import ||
		!hashValid(artifacts[path.Join(nextDirectory, proofFile)]) {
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
	if used != cumulative || errors != total || credits != corrected || len(proof.Segments) == 0 || proof.Segments[len(proof.Segments)-1].Directory != directory || !hint && !hashValid(proof.Files[path.Join(directory, "task-agent-staged.json")]) {
		return false
	}
	seen := map[string]bool{}
	for _, call := range proof.Calls {
		key := call.Context + ":" + call.ID
		if seen[key] || call.ID == "" || call.Request <= 0 || call.Request > contexts[call.Context] ||
			!hashValid(call.Arguments) || !hashValid(call.Delivered) || !hint && (call.Before != 100 || call.After <= 100) || hint && (call.Adopted == nil || *call.Adopted || call.Before != 0 || call.After != 0) {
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
