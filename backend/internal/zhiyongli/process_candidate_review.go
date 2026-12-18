package zhiyongli

import (
	"bytes"
	"encoding/json"
	"fmt"
	"path"
	"reflect"
)

const ReviewedCandidateEvidenceVersion = "zhiyongli-reviewed-evidence-20261207.2"

type reviewedWindowPause struct {
	Sent         *bool  `json:"request_sent"`
	Requests     *int   `json:"requests"`
	Cumulative   *int   `json:"cumulative_requests"`
	StateSHA     string `json:"state_sha256"`
	DenialSHA    string `json:"denial_sha256"`
	EventsSHA    string `json:"events_sha256"`
	Continuation string `json:"continuation_context_id"`
}

// Pi 首次发送前拒绝时仍为 needs_review；零请求不能作为已完成的评审。
func validReviewedWindowPause(p *reviewedWindowPause, version, state, dir, next, nextDir string, requests, cumulative int, files map[string]string) bool {
	if p == nil || version != "zhiyongli-evidence-candidate-20261210.116" || !hashValid(next) || next != p.Continuation || dir == nextDir ||
		p.Sent == nil || *p.Sent || p.Requests == nil || *p.Requests != requests || p.Cumulative == nil || *p.Cumulative != cumulative ||
		requests < 0 || requests > cumulative || cumulative >= 100 || !hashValid(files[path.Join(nextDir, "resume-parent.json")]) {
		return false
	}
	if requests == 0 {
		if state != "needs_review" || !hashValid(files[path.Join(dir, "review-required.json")]) {
			return false
		}
	} else if state != "paused" {
		return false
	}
	for name, sha := range map[string]string{"run-state.json": p.StateSHA, "events.ndjson": p.EventsSHA, fmt.Sprintf("assistant-%d.json", requests+1): p.DenialSHA} {
		if !hashValid(sha) || files[path.Join(dir, name)] != sha {
			return false
		}
	}
	for _, prefix := range []string{"request", "response", "http"} {
		if _, exists := files[path.Join(dir, fmt.Sprintf("%s-%d.json", prefix, requests+1))]; exists {
			return false
		}
	}
	return true
}

type reviewedSourceRecord struct {
	Event       string `json:"event_id"`
	Kind        string `json:"kind"`
	ContextOnly bool   `json:"context_only"`
}

// 只展开既有无损编码的共享元数据；单条显式值优先，身份和坐标不得共享。
func reviewedSearchRecords(raw json.RawMessage) ([]reviewedSourceRecord, error) {
	var body map[string]json.RawMessage
	if json.Unmarshal(raw, &body) != nil {
		return nil, invalid("执行检索来源编码无效")
	}
	columns, encoded := body["span_columns"]
	if encoded {
		var fields []string
		if json.Unmarshal(columns, &fields) != nil || !reflect.DeepEqual(fields, []string{"span_id", "start", "end", "text"}) {
			return nil, invalid("执行检索原文列定义无效")
		}
	}
	defaults := map[string]json.RawMessage{}
	if value, shared := body["record_defaults"]; shared {
		if !encoded || json.Unmarshal(value, &defaults) != nil || defaults == nil {
			return nil, invalid("执行检索共享元数据缺少编码声明")
		}
		for key := range defaults {
			if !candidateMember(key, "protocol_role", "kind", "side", "requires_input_attribution", "chars", "truncated", "restricted", "context_group", "occurred_at", "source_issues", "offset_unit") {
				return nil, invalid("执行检索共享字段超出元数据范围")
			}
		}
	}
	var records []map[string]json.RawMessage
	if json.Unmarshal(body["records"], &records) != nil {
		return nil, invalid("执行检索记录无效")
	}
	result := make([]reviewedSourceRecord, 0, len(records))
	for _, record := range records {
		if record == nil {
			return nil, invalid("执行检索记录缺失")
		}
		for key, value := range defaults {
			if _, explicit := record[key]; !explicit {
				record[key] = value
			}
		}
		value, err := json.Marshal(record)
		var header reviewedSourceRecord
		if err != nil || json.Unmarshal(value, &header) != nil || !candidateText(header.Event, 200) {
			return nil, invalid("执行检索来源身份或类型无效")
		}
		result = append(result, header)
	}
	return result, nil
}

// 时限边界只允许在上次请求完整结束后形成，不把在途取消追认为已知完成。
type reviewedTimeBoundary struct {
	Version    string `json:"version"`
	Policy     string `json:"policy"`
	Sent       *bool  `json:"request_sent"`
	Limit      int    `json:"limit_ms"`
	Elapsed    int64  `json:"elapsed_ms"`
	Requests   int    `json:"requests"`
	Cumulative int    `json:"cumulative_requests"`
}

func validReviewedTimeBoundary(state string, boundary *reviewedTimeBoundary, requests, cumulative int) bool {
	if state != "time_budget_exhausted" {
		return boundary == nil
	}
	return boundary != nil && boundary.Version == "zhiyongli-request-boundary-20261207.1" &&
		boundary.Policy == "checkpoint_before_request" && boundary.Sent != nil && !*boundary.Sent &&
		boundary.Limit >= 1000 && boundary.Limit <= 1800000 && boundary.Elapsed >= int64(boundary.Limit) &&
		boundary.Requests == requests && requests > 0 && boundary.Cumulative == cumulative
}

// 传输失败仍保持未知与原用量；仅允许已核零本地提交并绑定下一同阶段会话的恢复。
type reviewedTransportFailure struct {
	Proof        json.RawMessage `json:"proof"`
	SHA          string          `json:"proof_sha256"`
	Continuation string          `json:"continuation_context_id"`
}

func validReviewedTransportFailure(state, directory, caseID, nextContext, nextDirectory string, requests, cumulative int, toolErrors *int, failure *reviewedTransportFailure, artifacts map[string]string) bool {
	if state != "needs_receipt_review" && state != "output_limit" {
		return failure == nil
	}
	if failure == nil || !hashValid(nextContext) || failure.Continuation != nextContext || toolErrors == nil {
		return false
	}
	var proof struct {
		Version     string            `json:"version"`
		Parent      string            `json:"parent"`
		Case        string            `json:"case_id"`
		Request     int               `json:"failed_request"`
		HTTP        int               `json:"http_status"`
		Cumulative  int               `json:"cumulative_requests"`
		Errors      int               `json:"tool_errors"`
		NoSubmit    *bool             `json:"local_tool_submission_absent"`
		Adopted     *bool             `json:"failed_output_adopted"`
		Outcome     string            `json:"upstream_generation_outcome"`
		CostCounted *bool             `json:"request_cost_conservatively_counted"`
		Import      *bool             `json:"production_import_allowed"`
		Files       map[string]string `json:"files"`
	}
	sha, err := planJSONHash(failure.Proof)
	if json.Unmarshal(failure.Proof, &proof) != nil || err != nil || sha != failure.SHA ||
		!((state == "needs_receipt_review" && proof.Version == "zhiyongli-no-local-submission-transport-recovery-20261210.1" &&
			(proof.HTTP == 502 || proof.HTTP == 503 || proof.HTTP == 504) && proof.Outcome == "unknown") ||
			(state == "output_limit" && proof.Version == "zhiyongli-no-local-submission-output-recovery-20261210.1" && proof.HTTP == 200 && proof.Outcome == "known_truncated")) ||
		proof.Parent != directory || proof.Case != caseID || proof.Request != requests || requests < 1 ||
		proof.Cumulative != cumulative || cumulative >= 100 ||
		proof.Errors != *toolErrors || proof.Errors < 0 || proof.Errors >= 10 ||
		proof.NoSubmit == nil || !*proof.NoSubmit || proof.Adopted == nil || *proof.Adopted ||
		proof.CostCounted == nil || !*proof.CostCounted || proof.Import == nil || *proof.Import ||
		!hashValid(artifacts[path.Join(nextDirectory, "transport-recovery.json")]) {
		return false
	}
	required := []string{"run-state.json", "manifest.json", "candidate-policy.json", "events.ndjson", "implementation-manifest.json"}
	for _, pattern := range []string{"request-%d.json", "response-%d.json", "assistant-%d.json", "http-%d.json", "http-body-%d.bin", "http-body-%d.json", "provider-tool-deltas-%d.ndjson", "provider-tool-deltas-%d.json"} {
		required = append(required, fmt.Sprintf(pattern, requests))
	}
	for _, name := range required {
		if !hashValid(proof.Files[name]) {
			return false
		}
	}
	for name, signature := range proof.Files {
		if name != path.Base(name) || !hashValid(signature) || artifacts[path.Join(directory, name)] != signature {
			return false
		}
	}
	return true
}

type reviewedStageBoundary struct {
	Version    string            `json:"version"`
	Sent       *bool             `json:"request_sent"`
	Before     map[string]string `json:"before"`
	After      map[string]string `json:"after"`
	Requests   int               `json:"requests"`
	Cumulative int               `json:"cumulative_requests"`
	Files      map[string]string `json:"files"`
}

func validReviewedStageBoundary(state, phase string, proof *reviewedStageBoundary, requests, cumulative int, candidateVersion ...string) bool {
	if state != "stage_checkpoint" {
		return proof == nil
	}
	review := phase == "candidate_independent_review"
	version := "zhiyongli-stage-checkpoint-20261208.1"
	required := []string{"candidate-selection.json", "task-agent-staged.json"}
	if review {
		version = "zhiyongli-review-checkpoint-20261209.1"
		required = []string{"candidate-review-input.json", "candidate-review-staged.json"}
	}
	valid := func(stage map[string]string) bool {
		name := stage["name"]
		if review {
			if name == "review_finish" {
				return len(stage) == 1
			}
			if name != "review_context" || len(stage) != 4 {
				return false
			}
			for _, key := range []string{"name", "kind", "task_id", "item_code"} {
				if _, ok := stage[key]; !ok {
					return false
				}
			}
			if stage["kind"] == "observation" {
				return stage["task_id"] != "" && candidateMember(stage["item_code"], "P1", "P2", "M1", "M2", "J1", "J2", "E1", "E2")
			}
			if candidateMember(stage["kind"], "task", "claim") {
				return stage["task_id"] != "" && stage["item_code"] == ""
			}
			return candidateMember(stage["kind"], "group", "challenge", "empty_item") && stage["task_id"] == "" && stage["item_code"] == ""
		}
		if candidateMember(name, "selection", "empty_items", "report") {
			return len(stage) == 1
		}
		if len(candidateVersion) == 1 && reviewedTaskContextReuse(candidateVersion[0]) {
			if reviewedTaskToolPhases(candidateVersion[0]) {
				return candidateMember(name, "task_grades", "task_claims") && len(stage) == 2 && stage["task_id"] != ""
			}
			return name == "task_assessment" && len(stage) == 2 && stage["task_id"] != ""
		}
		return candidateMember(name, "claims", "grades") && len(stage) == 2 && stage["task_id"] != ""
	}
	if proof == nil || !candidateMember(phase, "candidate_assessment", "candidate_independent_review") || proof.Version != version || proof.Sent == nil || *proof.Sent || requests < 1 || proof.Requests != requests || proof.Cumulative != cumulative || !valid(proof.Before) || !valid(proof.After) || reflect.DeepEqual(proof.Before, proof.After) {
		return false
	}
	for _, name := range required {
		if !hashValid(proof.Files[name]) {
			return false
		}
	}
	for name, sha := range proof.Files {
		if !candidateMember(name, required[0], required[1], "candidate-task-claims.json") || !hashValid(sha) {
			return false
		}
	}
	return true
}

type reviewedFact struct {
	ID      string            `json:"id"`
	Subject string            `json:"subject"`
	Stage   string            `json:"evidence_stage"`
	Refs    []json.RawMessage `json:"refs"`
}

type reviewedTask struct {
	ID      string          `json:"id"`
	Process []reviewedFact  `json:"process"`
	Raw     json.RawMessage `json:"-"`
}

func (t *reviewedTask) UnmarshalJSON(raw []byte) error {
	type plain reviewedTask
	var value plain
	if err := json.Unmarshal(raw, &value); err != nil {
		return err
	}
	*t = reviewedTask(value)
	t.Raw = append(json.RawMessage(nil), raw...)
	return nil
}

type reviewedObservation struct {
	Task     string          `json:"task_id"`
	Facet    string          `json:"facet_code"`
	State    string          `json:"state"`
	Level    *int            `json:"level"`
	Decision json.RawMessage `json:"decision"`
}

type reviewedCitation struct {
	Role        string                     `json:"protocol_role"`
	Kind        string                     `json:"kind"`
	Attribution string                     `json:"attribution"`
	Proof       map[string]json.RawMessage `json:"proof"`
}

type reviewedSelectionTask struct {
	Task       string   `json:"task_id"`
	Selected   bool     `json:"selected"`
	Scene      string   `json:"scene"`
	Stages     []string `json:"stages"`
	Reason     string   `json:"reason"`
	Candidates []string `json:"source_candidate_ids"`
}

type reviewedUnselectedCandidate struct {
	Candidates []string `json:"candidate_ids"`
	Reason     string   `json:"reason"`
}

type reviewedSourceSelection struct {
	Policy     string                         `json:"policy_id"`
	Bindings   map[string]map[string][]string `json:"bindings"`
	Tasks      []reviewedSelectionTask        `json:"tasks"`
	Unselected []reviewedUnselectedCandidate  `json:"unselected_candidates"`
	Limitation string                         `json:"limitation"`
}

type reviewedEvidence struct {
	Version          string `json:"version"`
	CandidateVersion string `json:"candidate_version"`
	State            string `json:"state"`
	ImportAllowed    *bool  `json:"production_import_allowed"`
	Implementation   string `json:"implementation_sha256"`
	Report           struct {
		Version string `json:"version"`
		SHA     string `json:"sha256"`
		Status  string `json:"status"`
		Model   string `json:"model"`
		Source  struct {
			Case string `json:"case_id"`
		} `json:"source"`
		Marker struct {
			Version      string `json:"version"`
			Selection    string `json:"selection_sha256"`
			Dispositions string `json:"source_dispositions_sha256"`
			Import       *bool  `json:"production_import_allowed"`
		} `json:"candidate_protocol"`
		Rule struct {
			Policy json.RawMessage `json:"decision_policy"`
		} `json:"rule"`
		Items []struct {
			Code    string `json:"item_code"`
			Quality struct {
				Rows []reviewedObservation `json:"observations"`
			} `json:"quality_score"`
		} `json:"items"`
		Tasks []struct {
			ID      string        `json:"id"`
			Process []qualityFact `json:"process"`
		} `json:"tasks"`
		Citations map[string]reviewedCitation `json:"citations"`
		Coverage  struct {
			SourceCandidates *reviewedSourceSelection `json:"source_candidate_selection"`
			ItemTasks        *struct {
				Policy     string              `json:"policy_id"`
				Tasks      map[string][]string `json:"tasks_by_item"`
				Limitation string              `json:"limitation"`
			} `json:"item_task_selection"`
		} `json:"coverage"`
		Claims   map[string]json.RawMessage `json:"claim_support"`
		Sampling struct {
			Observations *reviewedObservationPolicy `json:"observation_policy"`
		} `json:"review_sampling"`
	} `json:"candidate_report"`
	Analysis struct {
		Case  string         `json:"case_id"`
		Tasks []reviewedTask `json:"tasks"`
		Input []struct {
			Event string `json:"event_id"`
			Kind  string `json:"kind"`
		} `json:"input_attributions"`
	} `json:"initial_analysis"`
	Inventory struct {
		Version  string `json:"version"`
		SHA      string `json:"sha256"`
		Manifest string `json:"manifest_sha256"`
		Groups   map[string]struct {
			Occurrences []string `json:"occurrence_ids"`
		} `json:"groups"`
	} `json:"source_inventory"`
	Selection struct {
		SourceScopes         map[string]json.RawMessage     `json:"task_source_scopes"`
		Version              string                         `json:"version"`
		Analysis             string                         `json:"analysis_sha256"`
		Inventory            string                         `json:"inventory_sha256"`
		Unresolved           []string                       `json:"unresolved_navigation_groups"`
		Execution            []string                       `json:"unresolved_execution_tasks"`
		Tasks                []reviewedSelectionTask        `json:"tasks"`
		SourceBindings       map[string]map[string][]string `json:"source_candidate_bindings"`
		OccurrenceBindings   map[string][]string            `json:"source_occurrence_bindings"`
		UnselectedCandidates []reviewedUnselectedCandidate  `json:"unselected_candidates"`
		Challenges           struct {
			Samples []json.RawMessage `json:"samples"`
		} `json:"independent_challenges"`
		Checks []struct {
			Task         string   `json:"task_id"`
			Receipt      string   `json:"execution_search_receipt"`
			Relationship string   `json:"relationship"`
			Facts        []string `json:"fact_ids"`
		} `json:"execution_checks"`
		ItemChecks []struct {
			Code   string   `json:"item_code"`
			Tasks  []string `json:"task_ids"`
			Reason string   `json:"reason"`
		} `json:"counter_checks"`
	} `json:"selection"`
	Dispositions map[string]struct {
		Group       string `json:"group_id"`
		Disposition string `json:"disposition"`
		Task        string `json:"task_id"`
	} `json:"source_dispositions"`
	Searches map[string]struct {
		Input struct {
			Case      string `json:"case_id"`
			Operation string `json:"operation"`
			Args      struct {
				Kinds []string `json:"kinds"`
			} `json:"args"`
		} `json:"input"`
		Result json.RawMessage `json:"result"`
		SHA    string          `json:"result_sha256"`
	} `json:"execution_searches"`
	Review struct {
		Claims    map[string]json.RawMessage `json:"claim_support"`
		Version   string                     `json:"version"`
		ReportSHA string                     `json:"report_sha256"`
		Status    string                     `json:"status"`
		Conflicts []string                   `json:"conflicts"`
		Import    *bool                      `json:"production_import_allowed"`
		Findings  []struct {
			Target     string          `json:"target_id"`
			Verdict    string          `json:"verdict"`
			Decision   json.RawMessage `json:"decision"`
			State      *string         `json:"independent_state"`
			Level      *int            `json:"independent_level"`
			Comparison string          `json:"comparison_status"`
			Context    string          `json:"judgment_context_id"`
			InputSHA   string          `json:"input_sha256"`
		} `json:"findings"`
	} `json:"independent_review"`
	ClaimCitations map[string]reviewedCitation `json:"independent_claim_citations"`
	Targets        []struct {
		ID      string `json:"target_id"`
		Kind    string `json:"kind"`
		Context string `json:"judgment_context_id"`
	} `json:"target_evidence"`
	Execution []struct {
		Directory       string                    `json:"directory"`
		Context         string                    `json:"context_id"`
		Phase           string                    `json:"phase"`
		State           string                    `json:"state"`
		Requests        int                       `json:"requests"`
		Inherited       int                       `json:"inherited_requests"`
		Cumulative      int                       `json:"cumulative_requests"`
		Ledger          string                    `json:"ledger_sha256"`
		Boundary        *reviewedTimeBoundary     `json:"checkpoint_boundary"`
		Pause           *reviewedWindowPause      `json:"window_pause"`
		Stage           *reviewedStageBoundary    `json:"stage_checkpoint"`
		ToolErrors      *int                      `json:"tool_errors"`
		InheritedErrors *int                      `json:"inherited_tool_errors"`
		NewErrors       *int                      `json:"new_tool_errors"`
		Corrected       *int                      `json:"corrected_program_tool_errors"`
		Effective       *int                      `json:"effective_tool_errors"`
		Capacity        *reviewedCapacityRepair   `json:"program_capacity_repair"`
		Transport       *reviewedTransportFailure `json:"transport_failure"`
	} `json:"execution_chain"`
	Artifacts map[string]string `json:"execution_artifacts"`
}

type reviewedTarget struct {
	kind string
	row  *reviewedObservation
}

func reviewedString(raw json.RawMessage) string {
	var value string
	json.Unmarshal(raw, &value)
	return value
}

func reviewedRef(raw json.RawMessage) (map[string]any, error) {
	value, err := candidateMap(raw)
	if err != nil || !candidateText(fmt.Sprint(value["event_id"]), 200) {
		return nil, invalid("复核原始引用无效")
	}
	_, event := value["event_id"].(string)
	_, span := value["span_id"].(string)
	_, quote := value["quote"].(string)
	_, observation := value["observation"].(string)
	_, start := value["start"].(json.Number)
	_, end := value["end"].(json.Number)
	if !event || !(len(value) == 2 && (span || quote || observation) || len(value) == 4 && quote && start && end) {
		return nil, invalid("复核原始引用字段不符合合同")
	}
	return value, nil
}

func reviewedRefMatches(raw json.RawMessage, citation reviewedCitation) bool {
	ref, err := reviewedRef(raw)
	if err != nil {
		return false
	}
	event := fmt.Sprint(ref["event_id"])
	if event != reviewedString(citation.Proof["event_id"]) && event != reviewedString(citation.Proof["record_alias"]) {
		return false
	}
	for key, value := range ref {
		if key == "event_id" {
			continue
		}
		raw, err := json.Marshal(value)
		want, e1 := planJSONHash(citation.Proof[key])
		got, e2 := planJSONHash(raw)
		if err != nil || e1 != nil || e2 != nil || want != got {
			return false
		}
	}
	return true
}

// reviewedDecision只把已经保存的原始引用编码为确定的键；不生成或补齐条件。
func reviewedDecision(raw json.RawMessage, allowed, people map[string]bool, materials ...map[string]bool) (candidateDecision, error) {
	value, err := candidateMap(raw)
	if err != nil {
		return candidateDecision{}, err
	}
	personal := candidateMember(fmt.Sprint(value["behavior_kind"]), "instruction", "process_boundary", "method_choice", "valid_delegation", "responsibility_arrangement", "implementation_conditions", "dependency_arrangement", "feedback_adjustment", "reasoned_judgment", "result_disposition", "verification_design", "verification_action")
	humanSources := people
	if _, declared := value["material_need"]; declared {
		personal = true
		if len(materials) > 0 {
			humanSources = materials[0]
		}
	}
	refs := func(raw any, human bool) ([]string, error) {
		list, ok := raw.([]any)
		if !ok {
			return nil, invalid("复核引用必须为数组")
		}
		result := make([]string, 0, len(list))
		for _, element := range list {
			encoded, _ := json.Marshal(element)
			ref, err := reviewedRef(encoded)
			if err != nil || ref["observation"] != nil || !allowed[fmt.Sprint(ref["event_id"])] || human && !humanSources[fmt.Sprint(ref["event_id"])] {
				return nil, invalid("复核语义引用跨任务或本人行为缺少本人来源")
			}
			key, err := planJSONHash(encoded)
			if err != nil {
				return nil, err
			}
			result = append(result, key)
		}
		return result, nil
	}
	value["scope_refs"], err = refs(value["scope_refs"], false)
	if err != nil {
		return candidateDecision{}, err
	}
	if rawNeed, declared := value["material_need"]; declared {
		need, ok := rawNeed.(map[string]any)
		if !ok {
			return candidateDecision{}, invalid("P22任务资料需要无效")
		}
		need["refs"], err = refs(need["refs"], false)
		if err != nil {
			return candidateDecision{}, err
		}
	}
	value["behavior_refs"], err = refs(value["behavior_refs"], personal && value["behavior_status"] == "observed")
	if err != nil {
		return candidateDecision{}, err
	}
	conditions, ok := value["requirements"].([]any)
	if !ok {
		return candidateDecision{}, invalid("复核必要条件必须为数组")
	}
	for _, element := range conditions {
		condition, ok := element.(map[string]any)
		if !ok {
			return candidateDecision{}, invalid("复核必要条件类型无效")
		}
		condition["support_refs"], err = refs(condition["support_refs"], false)
		if err != nil {
			return candidateDecision{}, err
		}
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		return candidateDecision{}, err
	}
	return decodeCandidateDecision(encoded)
}

func reviewedTargets(b reviewedEvidence) (map[string]reviewedTarget, map[string]map[string]bool, map[string]bool, error) {
	targets := map[string]reviewedTarget{}
	aliases := map[string]string{}
	humanSource := map[string]bool{}
	for _, citation := range b.Report.Citations {
		event, alias := reviewedString(citation.Proof["event_id"]), reviewedString(citation.Proof["record_alias"])
		if event == "" || alias == "" {
			return nil, nil, nil, invalid("原报告引用缺少事件及冻结别名")
		}
		aliases[event], aliases[alias] = alias, alias
		if candidateMember(citation.Attribution, "person_instruction", "mixed") && citation.Role != "assistant" && !candidateMember(citation.Kind, "tool_call", "tool_result") {
			humanSource[event], humanSource[alias] = true, true
		}
	}
	people := map[string]bool{}
	for _, attribution := range b.Analysis.Input {
		if candidateMember(attribution.Kind, "person_instruction", "mixed") && humanSource[attribution.Event] {
			people[attribution.Event] = true
			people[aliases[attribution.Event]] = true
		}
	}
	tasks := map[string]reviewedTask{}
	allowed := map[string]map[string]bool{}
	used := map[string]bool{}
	for _, task := range b.Analysis.Tasks {
		if task.ID == "" || allowed[task.ID] != nil {
			return nil, nil, nil, invalid("原始任务缺失或重复")
		}
		tasks[task.ID] = task
		allowed[task.ID] = map[string]bool{}
		for _, fact := range task.Process {
			for _, raw := range fact.Refs {
				ref, err := reviewedRef(raw)
				if err != nil || aliases[fmt.Sprint(ref["event_id"])] == "" {
					return nil, nil, nil, invalid("任务事实与原报告的来源引用不对应")
				}
				event := fmt.Sprint(ref["event_id"])
				allowed[task.ID][event], allowed[task.ID][aliases[event]], used[aliases[event]] = true, true, true
			}
		}
		parts := (len(task.Process) + 5) / 6
		if parts == 0 {
			parts = 1
		}
		for part := 1; part <= parts; part++ {
			key := "task:" + task.ID
			if parts > 1 {
				key += fmt.Sprintf(":%d", part)
			}
			targets[key] = reviewedTarget{kind: "task"}
		}
	}
	if len(tasks) != len(b.Report.Tasks) {
		return nil, nil, nil, invalid("原始任务与报告任务数量不一致")
	}
	for _, projected := range b.Report.Tasks {
		task, exists := tasks[projected.ID]
		if !exists || len(task.Process) != len(projected.Process) {
			return nil, nil, nil, invalid("原始任务与报告任务不一致")
		}
		for index, fact := range task.Process {
			got := projected.Process[index]
			if fact.ID != got.ID || fact.Subject != got.Subject || fact.Stage != got.Stage || len(fact.Refs) != len(got.Refs) {
				return nil, nil, nil, invalid("原始任务事实与报告事实不一致")
			}
			matched := map[int]bool{}
			for _, raw := range fact.Refs {
				found := false
				for index, ref := range got.Refs {
					citation, exists := b.Report.Citations[ref]
					if exists && !matched[index] && reviewedRefMatches(raw, citation) {
						matched[index], found = true, true
						break
					}
				}
				if !found {
					return nil, nil, nil, invalid("原始事实引用与报告定位不一致")
				}
			}
		}
	}
	for event, alias := range aliases {
		for _, source := range allowed {
			if source[alias] {
				source[event] = true
			}
		}
		if people[alias] {
			people[event] = true
		}
	}
	if len(b.Dispositions) != len(b.Inventory.Groups) {
		return nil, nil, nil, invalid("导航处置未覆盖全部冻结来源组")
	}
	for group, source := range b.Inventory.Groups {
		disposition, exists := b.Dispositions[group]
		if !exists || disposition.Group != group || !candidateMember(disposition.Disposition, "task", "background", "control") {
			return nil, nil, nil, invalid("冻结来源组处置缺失或仍待核")
		}
		for _, alias := range source.Occurrences {
			if used[alias] {
				targets["group:"+group] = reviewedTarget{kind: "group"}
				break
			}
		}
	}
	for index := range b.Selection.Challenges.Samples {
		targets[fmt.Sprintf("challenge:%d", index+1)] = reviewedTarget{kind: "challenge"}
	}
	selected, checked := map[string]bool{}, map[string]bool{}
	for _, task := range b.Selection.Tasks {
		if _, exists := tasks[task.Task]; !exists {
			return nil, nil, nil, invalid("选材包含不存在的已取证任务")
		}
		if _, exists := selected[task.Task]; exists {
			return nil, nil, nil, invalid("选材重复声明任务")
		}
		selected[task.Task] = task.Selected
	}
	if len(selected) != len(tasks) {
		return nil, nil, nil, invalid("选材没有处置全部已取证任务")
	}
	if err := reviewedSourceCandidateBindings(b, tasks, aliases); err != nil {
		return nil, nil, nil, err
	}
	for _, check := range b.Selection.Checks {
		proof, exists := b.Searches[check.Receipt]
		sha, err := planJSONHash(proof.Result)
		if !exists || err != nil || sha != proof.SHA || proof.Input.Case != b.Report.Source.Case || proof.Input.Operation != "search" || !reflect.DeepEqual(proof.Input.Args.Kinds, []string{"tool_result"}) || !selected[check.Task] || checked[check.Task] {
			return nil, nil, nil, invalid("实际执行检查缺失、重复或来源签名不符")
		}
		records, recordErr := reviewedSearchRecords(proof.Result)
		if recordErr != nil || !candidateMember(check.Relationship, "related", "unrelated", "no_match") || (len(records) == 0) != (check.Relationship == "no_match") {
			return nil, nil, nil, invalid("执行检查关系与真实查询不一致")
		}
		if check.Relationship == "related" {
			if len(check.Facts) == 0 {
				return nil, nil, nil, invalid("相关执行检查缺少本任务实际事实")
			}
			hits := map[string]bool{}
			for _, record := range records {
				if record.Kind == "tool_result" && !record.ContextOnly {
					hits[record.Event] = true
				}
			}
			for _, id := range check.Facts {
				linked := false
				for _, fact := range tasks[check.Task].Process {
					if fact.ID != id || fact.Subject != "tool_feedback" || fact.Stage != "agent_execution" {
						continue
					}
					for _, raw := range fact.Refs {
						ref, err := reviewedRef(raw)
						if err == nil && (hits[fmt.Sprint(ref["event_id"])] || hits[aliases[fmt.Sprint(ref["event_id"])]]) {
							linked = true
						}
					}
				}
				if !linked {
					return nil, nil, nil, invalid("相关执行检查没有关联本任务实际工具回执事实")
				}
			}
		} else if len(check.Facts) != 0 {
			return nil, nil, nil, invalid("非相关执行检查不能声称已有事实关联")
		}
		checked[check.Task] = true
		if len(records) > 0 {
			targets["execution:"+check.Task] = reviewedTarget{kind: "challenge"}
		}
	}
	for task, enabled := range selected {
		if enabled && !checked[task] && !reviewedSelectionRevision(b.CandidateVersion, 112) {
			return nil, nil, nil, invalid("已选任务缺少实际执行检查")
		}
	}
	itemTasks, err := reviewedItemTaskSelection(b, selected)
	if err != nil {
		return nil, nil, nil, err
	}
	if reviewedItemSelectionRequired(b.CandidateVersion) {
		coverage := b.Report.Coverage.ItemTasks
		if coverage == nil || coverage.Policy != "zhiyongli-item-task-selection-20261210.1" ||
			!candidateText(coverage.Limitation, 700) || len(coverage.Tasks) != len(itemTasks) {
			return nil, nil, nil, invalid("报告未如实声明各子项采用的取证任务")
		}
		for code, tasks := range itemTasks {
			ids, exists := coverage.Tasks[code]
			if !exists || ids == nil || len(ids) != len(tasks) {
				return nil, nil, nil, invalid("报告子项取证范围与冻结选择不符")
			}
			seen := map[string]bool{}
			for _, id := range ids {
				if !tasks[id] || seen[id] {
					return nil, nil, nil, invalid("报告子项取证范围被改写或重复")
				}
				seen[id] = true
			}
		}
	}
	items, observations := map[string]bool{}, map[string]bool{}
	for _, item := range b.Report.Items {
		if !candidateMember(item.Code, processCodes...) || items[item.Code] {
			return nil, nil, nil, invalid("初评子项未完整声明或重复")
		}
		items[item.Code] = true
		if len(item.Quality.Rows) == 0 {
			targets["empty_item:"+item.Code] = reviewedTarget{kind: "empty_item"}
		}
		for _, row := range item.Quality.Rows {
			key := "observation:" + item.Code + ":" + row.Task + ":" + row.Facet
			if !itemTasks[item.Code][row.Task] || !candidateMember(row.Facet, item.Code+"1", item.Code+"2", item.Code+"3") || observations[key] {
				return nil, nil, nil, invalid("初评判据重复、错配或混入未选任务")
			}
			observations[key] = true
			copy := row
			targets[key] = reviewedTarget{kind: "observation", row: &copy}
		}
	}
	if len(items) != len(processCodes) {
		return nil, nil, nil, invalid("初评八子项不完整")
	}
	for code, tasks := range itemTasks {
		for task := range tasks {
			for facet := 1; facet <= 3; facet++ {
				if !observations[fmt.Sprintf("observation:%s:%s:%s%d", code, task, code, facet)] {
					return nil, nil, nil, invalid("子项声明采用的任务未完成三个判据")
				}
			}
		}
	}
	if err := reviewedClaimTargets(b, tasks, selected, targets); err != nil {
		return nil, nil, nil, err
	}
	if reviewedFocusedScope(b.CandidateVersion) {
		if err := reviewedRiskScope(b, targets); err != nil {
			return nil, nil, nil, err
		}
	}
	return targets, allowed, people, nil
}

// VerifyReviewedCandidateEvidence独立派生全部复核目标和状态等级。
// 它不回放原始模型请求、不确认语义真值，也不授予正式导入资格。
func VerifyReviewedCandidateEvidence(raw []byte) error {
	return verifyCandidateReviewEvidence(raw, false)
}

// 分歧证明只能作为一次裁定的前置，不能被原无分歧准入入口接受。
func verifyCandidateReviewEvidence(raw []byte, allowDisagreements bool) error {
	if len(raw) > 32<<20 || !json.Valid(raw) {
		return invalid("完整复核证据包无效或超过容量")
	}
	value, err := candidateMap(raw)
	sha, hashErr := candidateHash(value)
	var b reviewedEvidence
	expectedState, expectedReview := "reviewed_evidence_verified", "sampled_separate_session_model_agreement"
	if allowDisagreements {
		expectedState, expectedReview = "reviewed_disagreements_verified", "needs_review"
	}
	if err != nil || hashErr != nil || value["sha256"] != sha || json.Unmarshal(raw, &b) != nil || b.Version != ReviewedCandidateEvidenceVersion || b.State != expectedState || b.ImportAllowed == nil || *b.ImportAllowed || !candidateProcessVersion.MatchString(b.CandidateVersion) {
		return invalid("完整复核证据包身份或摘要不符")
	}
	var fields map[string]json.RawMessage
	json.Unmarshal(raw, &fields)
	report, err := candidateMap(fields["candidate_report"])
	reportSHA, hashErr := candidateHash(report)
	selectionSHA, e1 := planJSONHash(fields["selection"])
	dispositionsSHA, e2 := planJSONHash(fields["source_dispositions"])
	analysisSHA, e3 := planJSONHash(fields["initial_analysis"])
	inventory, e4 := candidateMap(fields["source_inventory"])
	inventorySHA, e5 := candidateHash(inventory)
	implementationSHA, e6 := planJSONHash(fields["implementation_files"])
	if err != nil || hashErr != nil || e1 != nil || e2 != nil || e3 != nil || e4 != nil || e5 != nil || e6 != nil || b.Report.SHA != reportSHA || b.Report.Version != b.CandidateVersion || b.Selection.Version != b.CandidateVersion || b.Report.Status != "research_candidate" || b.Report.Model != "deepseek-v4.1-flash-local" || b.Report.Marker.Version != b.CandidateVersion || b.Report.Marker.Import == nil || *b.Report.Marker.Import || b.Report.Marker.Selection != selectionSHA || b.Report.Marker.Dispositions != dispositionsSHA || b.Selection.Analysis != analysisSHA || b.Selection.Inventory != inventorySHA || b.Inventory.SHA != inventorySHA || b.Inventory.Version != "zhiyongli-source-routing-20261206.4" || b.Implementation != implementationSHA || b.Analysis.Case != b.Report.Source.Case || !hashValid(b.Report.Source.Case) || len(b.Selection.Unresolved)+len(b.Selection.Execution) != 0 {
		return invalid("初评、选材、来源、事实或实现快照绑定不符")
	}
	var policy candidatePolicy
	if json.Unmarshal(b.Report.Rule.Policy, &policy) != nil {
		return invalid("独立复核判定合同无效")
	}
	registered, err := candidateRegisteredPolicy(policy.Version)
	actualPolicy, e1 := planJSONHash(b.Report.Rule.Policy)
	expectedPolicy, e2 := planJSONHash(registered)
	if err != nil || e1 != nil || e2 != nil || actualPolicy != expectedPolicy {
		return invalid("独立复核判定合同未登记或被改写")
	}
	targets, allowed, people, err := reviewedTargets(b)
	if err != nil {
		return err
	}
	contexts, visited := map[string]bool{}, map[string]bool{}
	used, reviewing, initialComplete := 0, false, false
	outputRecoveries := 0
	lastPhase, previousErrors, previousCorrected := "", 0, 0
	capacityRecoveries := 0
	for index, segment := range b.Execution {
		directory, _ := json.Marshal(segment.Directory)
		context, _ := planJSONHash(directory)
		nextContext, nextDirectory := "", ""
		if index+1 < len(b.Execution) && b.Execution[index+1].Phase == segment.Phase {
			nextContext, nextDirectory = b.Execution[index+1].Context, b.Execution[index+1].Directory
		}
		if segment.State == "output_limit" {
			outputRecoveries++
		}
		capacity := segment.State == "needs_review" && segment.Phase == "candidate_assessment" && segment.ToolErrors != nil && segment.Corrected != nil &&
			validReviewedCapacityRepair(segment.Capacity, segment.Directory, b.Report.Source.Case, nextContext, nextDirectory, b.Implementation, segment.Cumulative, *segment.ToolErrors, *segment.Corrected, b.Artifacts)
		if capacity {
			capacityRecoveries++
		}
		pause := validReviewedWindowPause(segment.Pause, b.CandidateVersion, segment.State, segment.Directory, nextContext, nextDirectory, segment.Requests, segment.Cumulative, b.Artifacts)
		if segment.Pause != nil && (!pause || segment.Capacity != nil) || !pause && segment.Requests < 1 {
			return invalid("窗口暂停缺少同阶段续接或原始证明")
		}
		if capacityRecoveries > 1 || segment.Capacity != nil && !capacity || outputRecoveries > 1 || context != segment.Context || visited[context] || !hashValid(segment.Ledger) || segment.Inherited != used || segment.Cumulative != used+segment.Requests || segment.Cumulative > 100 || !(pause || capacity || candidateMember(segment.State, "completed", "context_budget_exhausted", "time_budget_exhausted", "stage_checkpoint", "needs_receipt_review", "output_limit")) || !validReviewedTransportFailure(segment.State, segment.Directory, b.Report.Source.Case, nextContext, nextDirectory, segment.Requests, segment.Cumulative, segment.ToolErrors, segment.Transport, b.Artifacts) || !validReviewedTimeBoundary(segment.State, segment.Boundary, segment.Requests, segment.Cumulative) || !validReviewedStageBoundary(segment.State, segment.Phase, segment.Stage, segment.Requests, segment.Cumulative, b.CandidateVersion) {
			return invalid("完整执行链的会话、预算或终态不符")
		}
		visited[context] = true
		if reviewedStageContractRequired(b.CandidateVersion) || segment.ToolErrors != nil || segment.InheritedErrors != nil || segment.NewErrors != nil {
			inherited := 0
			corrected := 0
			if lastPhase == segment.Phase {
				inherited = previousErrors
				corrected = previousCorrected
			}
			if capacity {
				corrected = *segment.Corrected
			}
			if corrected > 0 {
				if segment.Corrected == nil || *segment.Corrected != corrected || segment.Effective == nil || segment.ToolErrors == nil || *segment.Effective != *segment.ToolErrors-corrected {
					return invalid("容量故障归因被重置或重复增加")
				}
			} else if segment.Corrected != nil || segment.Effective != nil {
				return invalid("未经验证的容量故障归因")
			}
			if segment.ToolErrors == nil || segment.InheritedErrors == nil || segment.NewErrors == nil || *segment.InheritedErrors != inherited || *segment.NewErrors < 0 || *segment.ToolErrors != inherited+*segment.NewErrors || *segment.ToolErrors-corrected >= 10 || *segment.ToolErrors < corrected {
				return invalid("执行链通过换上下文重置工具错误或已达止损")
			}
			previousErrors = *segment.ToolErrors
			previousCorrected = corrected
		}
		lastPhase = segment.Phase
		if index > 0 && b.Execution[index-1].Phase == segment.Phase && b.Execution[index-1].State == "completed" {
			return invalid("已完成阶段不能再次声明恢复执行")
		}
		if segment.Phase == "candidate_independent_review" {
			if !initialComplete {
				return invalid("独立复核没有完整初评作为前置")
			}
			reviewing, contexts[context] = true, segment.Requests > 0
		} else if segment.Phase != "candidate_assessment" || reviewing {
			return invalid("初评与独立复核执行顺序不符")
		} else {
			initialComplete = segment.State == "completed"
		}
		used = segment.Cumulative
	}
	if !reviewing || len(b.Execution) == 0 || b.Execution[len(b.Execution)-1].State != "completed" || b.Review.Version != b.CandidateVersion || b.Review.ReportSHA != b.Report.SHA || b.Review.Status != expectedReview || b.Review.Import == nil || *b.Review.Import || (len(b.Review.Conflicts) > 0) != allowDisagreements || len(b.Review.Findings) != len(targets) || len(b.Targets) != len(targets) {
		return invalid("独立复核未完整结束或仍有分歧")
	}
	if err := reviewedIndependentClaims(b, contexts); err != nil {
		return err
	}
	proofs := map[string]string{}
	for _, target := range b.Targets {
		expected, exists := targets[target.ID]
		if !exists || proofs[target.ID] != "" || target.Kind != expected.kind || !contexts[target.Context] {
			return invalid("复核材料目标缺失、重复或会话不符")
		}
		proofs[target.ID] = target.Context
	}
	seen := map[string]bool{}
	conflicts := map[string]bool{}
	for _, finding := range b.Review.Findings {
		target, exists := targets[finding.Target]
		if !exists || seen[finding.Target] || !candidateMember(finding.Verdict, "supported", "contradicted", "uncertain") || (!allowDisagreements || target.row == nil) && finding.Verdict != "supported" || proofs[finding.Target] != finding.Context || !hashValid(finding.InputSHA) {
			return invalid("复核意见缺失、重复、不支持或绑定错位")
		}
		seen[finding.Target] = true
		if target.row == nil {
			if !bytes.Equal(bytes.TrimSpace(finding.Decision), []byte("null")) || finding.State != nil || finding.Level != nil || finding.Comparison != "not_applicable" {
				return invalid("非判据复核混入能力评分")
			}
			continue
		}
		initial, err := decodeCandidateDecision(target.row.Decision)
		if err != nil {
			return err
		}
		initialState, initialLevel, err := deriveCandidateDecision(target.row.Facet, initial, policy)
		if err != nil || initialState != target.row.State || !reflect.DeepEqual(initialLevel, target.row.Level) {
			return invalid("初评状态或等级未通过独立条件推导")
		}
		materials := map[string]bool{}
		for _, citation := range b.Report.Citations {
			event, alias := reviewedString(citation.Proof["event_id"]), reviewedString(citation.Proof["record_alias"])
			for _, input := range b.Analysis.Input {
				if (input.Event == event || input.Event == alias) && candidateMember(input.Kind, "person_instruction", "mixed", "provided_material") && candidateMember(citation.Attribution, "person_instruction", "mixed", "provided_material") && citation.Role != "assistant" && !candidateMember(citation.Kind, "tool_call", "tool_result") {
					materials[event], materials[alias] = true, true
				}
			}
		}
		decisionSources := allowed[target.row.Task]
		if target.row.Facet == "E13" {
			// 第二轮使用自身核查，不把初评的支持判断复制过来。
			view := b
			view.Report.Claims = b.Review.Claims
			view.Report.Citations = map[string]reviewedCitation{}
			for key, citation := range b.Report.Citations {
				view.Report.Citations[key] = citation
			}
			for key, citation := range b.ClaimCitations {
				view.Report.Citations["review:"+key] = citation
			}
			var task reviewedTask
			for _, original := range b.Analysis.Tasks {
				if original.ID == target.row.Task {
					task = original
				}
			}
			constructed, err := reviewedTaskConstructionEvents(view, task)
			if err != nil {
				return err
			}
			decisionSources = map[string]bool{}
			for event := range allowed[target.row.Task] {
				decisionSources[event] = true
			}
			for event := range constructed {
				decisionSources[event] = true
			}
		}
		decision, err := reviewedDecision(finding.Decision, decisionSources, people, materials)
		if err != nil {
			return err
		}
		state, level, err := deriveCandidateDecision(target.row.Facet, decision, policy)
		matched := state == initialState && reflect.DeepEqual(level, initialLevel)
		comparison := "disagreed"
		if matched {
			comparison = "matched"
		}
		if err != nil || finding.State == nil || *finding.State != state || !reflect.DeepEqual(finding.Level, level) || finding.Comparison != comparison || !matched && !allowDisagreements {
			return invalid("复核适用性或等级存在分歧或未经独立推导")
		}
		if !matched || finding.Verdict != "supported" {
			conflicts[finding.Target] = true
		}
	}
	for _, key := range b.Review.Conflicts {
		if !conflicts[key] {
			return invalid("分歧目标重复、遗漏或不是实际判据分歧")
		}
		delete(conflicts, key)
	}
	if len(conflicts) != 0 {
		return invalid("实际判据分歧未完整登记")
	}
	return nil
}
