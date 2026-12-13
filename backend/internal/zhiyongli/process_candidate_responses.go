package zhiyongli

import (
	"encoding/json"
	"strconv"
	"strings"
)

func reviewedTaskResponsesRequired(version string) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261210" || parts[0] == "20261210" && revision >= 107)
}

// 对应答复只取得可核产物资格；不增加本人行为，也不作为独立外部来源。
func reviewedTaskResponses(b reviewedEvidence, task reviewedTask) map[string]bool {
	result := map[string]bool{}
	if !reviewedTaskResponsesRequired(b.CandidateVersion) {
		return result
	}
	requestOf := func(c reviewedCitation, side string) int64 {
		var location struct {
			Request int64  `json:"request_row"`
			Side    string `json:"side"`
		}
		if json.Unmarshal(c.Proof["source"], &location) != nil || location.Side != side || location.Request <= 0 {
			return 0
		}
		return location.Request
	}
	requests := map[int64]bool{}
	for _, fact := range task.Process {
		if fact.Subject != "person_instruction" || candidateMember(fact.Stage, "background", "unresolved") {
			continue
		}
		for _, ref := range fact.Refs {
			c, err := reviewedLocate(b, ref, true)
			if err != nil || !candidateMember(c.Attribution, "person_instruction", "mixed") || c.Role != "user" || c.Kind != "text" {
				continue
			}
			for _, input := range b.Analysis.Input {
				if candidateMember(input.Kind, "person_instruction", "mixed") &&
					(input.Event == reviewedString(c.Proof["event_id"]) || input.Event == reviewedString(c.Proof["record_alias"])) {
					if request := requestOf(c, "request"); request != 0 {
						requests[request] = true
					}
				}
			}
		}
	}
	for _, c := range b.Report.Citations {
		if c.Role == "assistant" && c.Kind == "text" && requests[requestOf(c, "response")] {
			result[reviewedString(c.Proof["record_alias"])] = true
		}
	}
	return result
}
