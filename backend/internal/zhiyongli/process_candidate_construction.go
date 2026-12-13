package zhiyongli

import (
	"encoding/json"
	"strconv"
	"strings"
)

func reviewedConstructionRequired(version string) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261209" || parts[0] == "20261209" && revision >= 97)
}

func reviewedLocate(b reviewedEvidence, ref json.RawMessage, text bool) (reviewedCitation, error) {
	for _, citation := range b.Report.Citations {
		if reviewedRefMatches(ref, citation) && (!text || strings.TrimSpace(reviewedString(citation.Proof["quote"])) != "") {
			return citation, nil
		}
	}
	return reviewedCitation{}, invalid("联合产物引用缺少真实定位")
}

// 只核显式来源关系；正文性质和执行结果仍是待复核的模型判断。
func reviewedConstructionPayloads(b reviewedEvidence, task reviewedTask, raw json.RawMessage) (map[string]bool, error) {
	var claim struct {
		Construction json.RawMessage     `json:"construction"`
		Artifacts    []json.RawMessage   `json:"artifact_refs"`
		Kind         string              `json:"content_kind"`
		Parts        []reviewedClaimPart `json:"parts"`
	}
	if json.Unmarshal(raw, &claim) != nil {
		return nil, invalid("联合产物断言无效")
	}
	result := map[string]bool{}
	if claim.Construction == nil {
		return result, nil
	}
	if !reviewedConstructionRequired(b.CandidateVersion) {
		return nil, invalid("旧冻结合同不接受联合产物字段")
	}
	if _, err := reviewedClaimFields(claim.Construction, "receipt_refs", "metadata_refs", "payload_status", "execution_status", "explanation"); err != nil {
		return nil, err
	}
	var construction struct {
		Receipts    []json.RawMessage `json:"receipt_refs"`
		Metadata    []json.RawMessage `json:"metadata_refs"`
		Payload     string            `json:"payload_status"`
		Execution   string            `json:"execution_status"`
		Explanation string            `json:"explanation"`
	}
	if json.Unmarshal(claim.Construction, &construction) != nil || !candidateText(construction.Explanation, 700) ||
		!candidateMember(construction.Payload, "literal_artifact_content", "instructions_or_unknown") ||
		!candidateMember(construction.Execution, "confirmed_success", "failed_or_unknown") ||
		claim.Kind != "assertion" || len(claim.Parts) == 0 || len(claim.Artifacts) < 1 || len(claim.Artifacts) > 3 ||
		len(construction.Receipts) < 1 || len(construction.Receipts) > 3 || len(construction.Metadata) < 2 || len(construction.Metadata) > 6 {
		return nil, invalid("联合产物分类、来源或状态无效")
	}
	confirmed := construction.Payload == "literal_artifact_content" && construction.Execution == "confirmed_success"
	for _, part := range claim.Parts {
		if part.Kind != "artifact" || !confirmed && part.Relation != "unresolved" {
			return nil, invalid("联合产物只核正文属性，失败或未知不得支持结论")
		}
	}
	taskEvents := map[string]bool{}
	for _, fact := range task.Process {
		for _, ref := range fact.Refs {
			citation, err := reviewedLocate(b, ref, false)
			if err != nil {
				return nil, err
			}
			taskEvents[reviewedString(citation.Proof["event_id"])] = true
		}
	}
	metadata := map[string]map[string]json.RawMessage{}
	for _, ref := range construction.Metadata {
		value, err := reviewedRef(ref)
		citation, locateErr := reviewedLocate(b, ref, false)
		event := reviewedString(citation.Proof["event_id"])
		var header map[string]json.RawMessage
		if err != nil || len(value) != 2 || value["observation"] != "occurrence" || locateErr != nil || metadata[event] != nil ||
			json.Unmarshal(citation.Proof["metadata"], &header) != nil || header == nil ||
			reviewedString(header["event_id"]) != reviewedString(citation.Proof["record_alias"]) ||
			reviewedString(header["kind"]) != citation.Kind || reviewedString(header["protocol_role"]) != citation.Role ||
			string(header["restricted"]) != "false" || string(header["requires_input_attribution"]) != "false" || string(header["context_only"]) == "true" ||
			citation.Role == "user" || reviewedString(header["call_id"]) == "" {
			return nil, invalid("联合产物元数据不符、重复或含受限背景来源")
		}
		metadata[event] = header
	}
	type source struct{ event, call, session, request string }
	read := func(refs []json.RawMessage, kind string) ([]source, error) {
		rows := []source{}
		for _, ref := range refs {
			citation, err := reviewedLocate(b, ref, true)
			event := reviewedString(citation.Proof["event_id"])
			meta := metadata[event]
			var location map[string]json.RawMessage
			if err != nil || citation.Kind != kind || meta == nil || kind == "tool_result" && !taskEvents[event] ||
				json.Unmarshal(citation.Proof["source"], &location) != nil || location["request_row"] == nil || string(location["request_row"]) == "null" {
				return nil, invalid("联合产物缺少对应正文元数据或回执未绑定当前任务")
			}
			rows = append(rows, source{event, reviewedString(meta["call_id"]), reviewedString(meta["session_id"]), string(location["request_row"])})
			if kind == "tool_call" {
				result[event], result[reviewedString(citation.Proof["record_alias"])] = true, true
			}
		}
		return rows, nil
	}
	payloads, err := read(claim.Artifacts, "tool_call")
	if err != nil {
		return nil, err
	}
	receipts, err := read(construction.Receipts, "tool_result")
	if err != nil {
		return nil, err
	}
	used, expected := map[string]bool{}, map[string]bool{}
	for _, payload := range payloads {
		matched := false
		expected[payload.event] = true
		for _, receipt := range receipts {
			expected[receipt.event] = true
			if payload.call == receipt.call && (payload.request == receipt.request || payload.session != "" && payload.session == receipt.session) {
				matched, used[receipt.event] = true, true
			}
		}
		if !matched {
			return nil, invalid("产物载荷与回执的Call ID或请求/会话不对应")
		}
	}
	for _, receipt := range receipts {
		if !used[receipt.event] {
			return nil, invalid("联合产物混入无关回执")
		}
	}
	if len(metadata) != len(expected) {
		return nil, invalid("联合产物元数据越出当前引用")
	}
	return result, nil
}

func reviewedTaskConstructionEvents(b reviewedEvidence, task reviewedTask) (map[string]bool, error) {
	var value reviewedTaskClaims
	result := map[string]bool{}
	if raw, exists := b.Report.Claims[task.ID]; exists {
		if json.Unmarshal(raw, &value) != nil {
			return nil, invalid("任务联合产物无效")
		}
		for _, raw := range value.Claims {
			events, err := reviewedConstructionPayloads(b, task, raw)
			if err != nil {
				return nil, err
			}
			for event := range events {
				result[event] = true
			}
		}
	}
	return result, nil
}

// 报告中的事实引用已经转换为键；这里只恢复真实定位，不改动保存的事实。
func reviewedReportConstruction(raw json.RawMessage, version string) (map[string]map[string]bool, error) {
	b := reviewedEvidence{CandidateVersion: version}
	if json.Unmarshal(raw, &b.Report) != nil {
		return nil, invalid("产物报告无效")
	}
	result := map[string]map[string]bool{}
	for _, projected := range b.Report.Tasks {
		task := reviewedTask{ID: projected.ID}
		for _, fact := range projected.Process {
			var refs []json.RawMessage
			for _, key := range fact.Refs {
				citation, exists := b.Report.Citations[key]
				if !exists {
					return nil, invalid("产物任务事实缺少引用")
				}
				ref := map[string]json.RawMessage{"event_id": citation.Proof["event_id"]}
				if citation.Proof["span_id"] != nil {
					ref["span_id"] = citation.Proof["span_id"]
				} else if citation.Proof["observation"] != nil {
					ref["observation"] = citation.Proof["observation"]
				} else {
					for _, field := range []string{"start", "end", "quote"} {
						ref[field] = citation.Proof[field]
					}
				}
				encoded, _ := json.Marshal(ref)
				refs = append(refs, encoded)
			}
			// 该视图仅用于检验回执确实属于原任务。
			task.Process = append(task.Process, reviewedFact{Refs: refs})
		}
		events, err := reviewedTaskConstructionEvents(b, task)
		if err != nil {
			return nil, err
		}
		result[task.ID] = events
	}
	return result, nil
}
