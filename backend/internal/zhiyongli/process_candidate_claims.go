package zhiyongli

import (
	"encoding/json"
	"fmt"
	"sort"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"
)

type reviewedClaimPart struct {
	ID       string `json:"id"`
	Kind     string `json:"kind"`
	Goal     string `json:"goal_relation"`
	Relation string `json:"relation"`
	Scope    string `json:"scope_status"`
}

type reviewedAlternativeCheck struct {
	Status           string            `json:"alternative_status"`
	Scenario         string            `json:"scenario"`
	Refs             []json.RawMessage `json:"refs"`
	SourceQuote      *string           `json:"source_property_quote"`
	PropertyRelation string            `json:"property_relation"`
}

func reviewedAlternativeCheckRequired(version string) bool {
	return reviewedClaimRevisionAtLeast(version, 73)
}

func reviewedLiteralAssertionRequired(version string) bool {
	return reviewedClaimRevisionAtLeast(version, 75)
}

func reviewedPropertyAlignmentRequired(version string) bool {
	return reviewedClaimRevisionAtLeast(version, 76)
}

func reviewedTaskSourceScopeRequired(version string) bool {
	return reviewedClaimRevisionAtLeast(version, 78)
}

func reviewedClaimRevisionAtLeast(version string, minimum int) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261208" || parts[0] == "20261208" && revision >= minimum)
}

type reviewedClaimGoal struct {
	Goal  string                   `json:"goal"`
	Kind  string                   `json:"required_kind"`
	Parts []reviewedClaimReference `json:"part_refs"`
}

type reviewedClaimReference struct {
	Claim string `json:"claim_id"`
	Part  string `json:"part_id"`
}

type reviewedClaimCompletion struct {
	Version        string              `json:"version"`
	ClaimsSHA      string              `json:"claims_sha256"`
	Summary        json.RawMessage     `json:"summary"`
	Coverage       []reviewedClaimGoal `json:"coverage"`
	InputSHA       string              `json:"input_sha256"`
	SourceScopeSHA string              `json:"source_scope_sha256"`
	ReviewScope    string              `json:"review_scope"`
}

// 范围摘要绑定冻结来源和任务；实际事前交付由原生请求证明核验，不把此摘要当语义真值。
func reviewedTaskSourceScopes(b reviewedEvidence, tasks map[string]reviewedTask, selected map[string]bool) (map[string]string, error) {
	result := map[string]string{}
	if !reviewedTaskSourceScopeRequired(b.CandidateVersion) {
		return result, nil
	}
	for id, raw := range b.Selection.SourceScopes {
		task, exists := tasks[id]
		if !exists || !selected[id] {
			return nil, invalid("任务材料范围属于未知或未选任务")
		}
		value, err := reviewedClaimFields(raw, "version", "manifest_sha256", "task_sha256", "records", "artifacts", "anchor_event_ids", "scope_kind", "limitation", "sha256")
		if err != nil {
			return nil, err
		}
		var scope struct {
			Version, Manifest, Task, Kind, Limitation, SHA string
			Records                                        []json.RawMessage
			Anchors                                        []string
		}
		scope.Version, scope.Manifest, scope.Task = reviewedString(value["version"]), reviewedString(value["manifest_sha256"]), reviewedString(value["task_sha256"])
		scope.Kind, scope.Limitation, scope.SHA = reviewedString(value["scope_kind"]), reviewedString(value["limitation"]), reviewedString(value["sha256"])
		taskSHA, _ := planJSONHash(task.Raw)
		unsigned := map[string]json.RawMessage{}
		for key, body := range value {
			if key != "sha256" {
				unsigned[key] = body
			}
		}
		if scope.Version != "zhiyongli-task-source-scope-20261209.2" || scope.Kind != "captured_request_tool_context_and_explicit_submissions" ||
			!hashValid(scope.Manifest) || scope.Manifest != b.Inventory.Manifest || scope.Task != taskSHA || !candidateText(scope.Limitation, 1000) ||
			!hashValid(scope.SHA) || scope.SHA != reviewedClaimHash(unsigned) || json.Unmarshal(value["records"], &scope.Records) != nil || scope.Records == nil ||
			json.Unmarshal(value["anchor_event_ids"], &scope.Anchors) != nil || len(scope.Anchors) == 0 {
			return nil, invalid("任务材料范围未绑定冻结清单和真实任务，或摘要被改写")
		}
		var original struct {
			Goals    []json.RawMessage `json:"goal_refs"`
			Outcomes []json.RawMessage `json:"outcome_refs"`
		}
		if json.Unmarshal(task.Raw, &original) != nil {
			return nil, invalid("任务材料锚点无法读取原任务")
		}
		refs := append(original.Goals, original.Outcomes...)
		for _, fact := range task.Process {
			refs = append(refs, fact.Refs...)
		}
		anchors := map[string]bool{}
		for _, ref := range refs {
			alias := ""
			for _, citation := range b.Report.Citations {
				if reviewedRefMatches(ref, citation) {
					alias = reviewedString(citation.Proof["record_alias"])
					break
				}
			}
			if alias == "" {
				return nil, invalid("任务材料锚点没有原始引用定位")
			}
			anchors[alias] = true
		}
		provided := map[string]bool{}
		for _, alias := range scope.Anchors {
			if !anchors[alias] || provided[alias] {
				return nil, invalid("任务材料锚点遗漏、重复或越过原任务")
			}
			provided[alias] = true
		}
		if len(provided) != len(anchors) {
			return nil, invalid("任务材料锚点遗漏原任务引用")
		}
		seen := map[string]bool{}
		for _, rawRecord := range scope.Records {
			record, err := reviewedClaimFields(rawRecord, "event_id", "body_sha256", "chars", "kind", "restricted", "context_only", "external_source_candidate", "basis")
			if err != nil {
				return nil, err
			}
			var chars int
			var restricted, historical, external bool
			for _, key := range []string{"chars", "restricted", "context_only", "external_source_candidate"} {
				if string(record[key]) == "null" {
					return nil, invalid("任务材料范围丢失空值或受限状态")
				}
			}
			alias, kind, basis := reviewedString(record["event_id"]), reviewedString(record["kind"]), reviewedString(record["basis"])
			if !candidateText(alias, 200) || seen[alias] || !hashValid(reviewedString(record["body_sha256"])) || !candidateText(kind, 100) ||
				json.Unmarshal(record["chars"], &chars) != nil || chars < 0 || json.Unmarshal(record["restricted"], &restricted) != nil ||
				json.Unmarshal(record["context_only"], &historical) != nil || json.Unmarshal(record["external_source_candidate"], &external) != nil ||
				!candidateMember(basis, "explicit_submission", "captured_same_request_tool_context") || external && (restricted || kind != "tool_result" && basis != "explicit_submission") {
				return nil, invalid("任务材料范围记录的身份、类型或状态无效")
			}
			seen[alias] = true
		}
		if err := reviewedTaskArtifactCoverage(b, id, original.Outcomes, value["artifacts"]); err != nil {
			return nil, err
		}
		result[id] = scope.SHA
	}
	for id, chosen := range selected {
		if chosen && result[id] == "" {
			return nil, invalid("新版选材缺少完整任务材料范围")
		}
	}
	return result, nil
}

// 产物范围来自冻结记录；组引用须覆盖全部非空白正文，不能以少量有据片段替代整份答复。
func reviewedTaskArtifactCoverage(b reviewedEvidence, taskID string, outcomes []json.RawMessage, raw json.RawMessage) error {
	expected := map[string]bool{}
	outcomeCitations := map[string]reviewedCitation{}
	for _, ref := range outcomes {
		for _, citation := range b.Report.Citations {
			if reviewedRefMatches(ref, citation) {
				alias := reviewedString(citation.Proof["record_alias"])
				expected[alias] = true
				outcomeCitations[alias] = citation
				break
			}
		}
	}
	var artifacts []json.RawMessage
	if json.Unmarshal(raw, &artifacts) != nil || artifacts == nil {
		return invalid("实际产物范围缺失")
	}
	var claimRow struct {
		Claims map[string]struct {
			Refs []json.RawMessage `json:"artifact_refs"`
		} `json:"claims"`
	}
	if body, exists := b.Report.Claims[taskID]; exists && json.Unmarshal(body, &claimRow) != nil {
		return invalid("产物覆盖的断言组无效")
	}
	seen := map[string]bool{}
	for _, body := range artifacts {
		_, err := reviewedClaimFields(body, "event_id", "body_sha256", "chars", "kind", "restricted", "artifact_candidate", "whitespace_windows")
		if err != nil {
			return err
		}
		var artifact struct {
			Event      string `json:"event_id"`
			SHA        string `json:"body_sha256"`
			Chars      *int   `json:"chars"`
			Kind       string `json:"kind"`
			Restricted *bool  `json:"restricted"`
			Candidate  *bool  `json:"artifact_candidate"`
			Whitespace []struct {
				Start int     `json:"start"`
				End   int     `json:"end"`
				Runs  [][]int `json:"runs"`
			} `json:"whitespace_windows"`
		}
		if json.Unmarshal(body, &artifact) != nil || !expected[artifact.Event] || seen[artifact.Event] || !hashValid(artifact.SHA) ||
			artifact.Chars == nil || *artifact.Chars < 0 || artifact.Restricted == nil || artifact.Candidate == nil || artifact.Whitespace == nil ||
			*artifact.Candidate && (*artifact.Restricted || candidateMember(artifact.Kind, "tool_call", "reasoning")) {
			return invalid("实际产物身份、状态或范围无效")
		}
		seen[artifact.Event] = true
		citation := outcomeCitations[artifact.Event]
		if citation.Kind != artifact.Kind {
			return invalid("产物类型与实际引用不符")
		}
		if quote := reviewedString(citation.Proof["quote"]); quote != "" {
			var end int
			if reviewedString(citation.Proof["body_sha256"]) != artifact.SHA || json.Unmarshal(citation.Proof["end"], &end) != nil || end > *artifact.Chars ||
				*artifact.Restricted || citation.Role == "assistant" && !candidateMember(citation.Kind, "tool_call", "reasoning") && !*artifact.Candidate {
				return invalid("可见产物不能伪装受限、缺失或更换正文身份")
			}
		}
		if !*artifact.Candidate || *artifact.Chars == 0 {
			continue
		}
		windows := [][2]int{}
		previous := 0
		for _, blank := range artifact.Whitespace {
			if blank.Start < previous || blank.End <= blank.Start || blank.End > *artifact.Chars || len(blank.Runs) == 0 {
				return invalid("产物空白窗口不合法")
			}
			count := 0
			for _, run := range blank.Runs {
				if len(run) != 2 || run[0] < 0 || run[0] > unicode.MaxRune || run[1] <= 0 || !unicode.IsSpace(rune(run[0])) && !(run[0] >= 28 && run[0] <= 31) {
					return invalid("产物缺口不是合法空白")
				}
				if run[1] > blank.End-blank.Start-count {
					return invalid("产物空白长度越界")
				}
				count += run[1]
			}
			if count != blank.End-blank.Start {
				return invalid("产物空白长度不符")
			}
			windows = append(windows, [2]int{blank.Start, blank.End})
			previous = blank.End
		}
		for _, claim := range claimRow.Claims {
			for _, ref := range claim.Refs {
				for _, citation := range b.Report.Citations {
					if !reviewedRefMatches(ref, citation) || reviewedString(citation.Proof["record_alias"]) != artifact.Event {
						continue
					}
					var start, end int
					if reviewedString(citation.Proof["body_sha256"]) != artifact.SHA || json.Unmarshal(citation.Proof["start"], &start) != nil || json.Unmarshal(citation.Proof["end"], &end) != nil ||
						start < 0 || end <= start || end > *artifact.Chars || utf8.RuneCountInString(reviewedString(citation.Proof["quote"])) != end-start {
						return invalid("产物覆盖窗口与正文定位不符")
					}
					windows = append(windows, [2]int{start, end})
					break
				}
			}
		}
		sort.Slice(windows, func(i, j int) bool { return windows[i][0] < windows[j][0] })
		reached := 0
		for _, window := range windows {
			if window[0] > reached {
				break
			}
			if window[1] > reached {
				reached = window[1]
			}
		}
		if reached < *artifact.Chars && !reviewedFocusedScope(b.CandidateVersion) {
			return invalid("实际产物仍有未核对正文，不能只保留容易支持的片段")
		}
	}
	if len(seen) != len(expected) {
		return invalid("产物范围遗漏原任务结果")
	}
	return nil
}

type reviewedTaskClaims struct {
	TaskSHA    string                     `json:"task_sha256"`
	Claims     map[string]json.RawMessage `json:"claims"`
	Completion *reviewedClaimCompletion   `json:"completion"`
}

func reviewedClaimFields(raw json.RawMessage, keys ...string) (map[string]json.RawMessage, error) {
	var value map[string]json.RawMessage
	if json.Unmarshal(raw, &value) != nil || len(value) != len(keys) {
		return nil, invalid("断言结构字段不符合合同")
	}
	for _, key := range keys {
		if _, ok := value[key]; !ok {
			return nil, invalid("断言结构缺少字段：" + key)
		}
	}
	return value, nil
}

// 目标可用标题摘录或同任务已核本人要求；实际所引窗口必须落在这些原窗口之内。
func reviewedTaskGoalReferenceAllowed(b reviewedEvidence, task reviewedTask, ref json.RawMessage) bool {
	locate := func(raw json.RawMessage) (reviewedCitation, bool) {
		for _, c := range b.Report.Citations {
			if reviewedRefMatches(raw, c) && strings.TrimSpace(reviewedString(c.Proof["quote"])) != "" {
				return c, true
			}
		}
		return reviewedCitation{}, false
	}
	wanted, ok := locate(ref)
	if !ok {
		return false
	}
	var header struct {
		Goals []json.RawMessage `json:"goal_refs"`
	}
	if json.Unmarshal(task.Raw, &header) != nil {
		return false
	}
	refs := append([]json.RawMessage{}, header.Goals...)
	for _, fact := range task.Process {
		if fact.Subject != "person_instruction" || candidateMember(fact.Stage, "background", "unresolved") {
			continue
		}
		for _, raw := range fact.Refs {
			c, found := locate(raw)
			if !found || !candidateMember(c.Attribution, "person_instruction", "mixed") || c.Role == "assistant" || candidateMember(c.Kind, "tool_call", "tool_result", "reasoning") {
				continue
			}
			for _, input := range b.Analysis.Input {
				if candidateMember(input.Kind, "person_instruction", "mixed") && (input.Event == reviewedString(c.Proof["event_id"]) || input.Event == reviewedString(c.Proof["record_alias"])) {
					refs = append(refs, raw)
					break
				}
			}
		}
	}
	var start, end int
	if json.Unmarshal(wanted.Proof["start"], &start) != nil || json.Unmarshal(wanted.Proof["end"], &end) != nil || start < 0 || end <= start {
		return false
	}
	windows := [][2]int{}
	for _, raw := range refs {
		c, found := locate(raw)
		var lo, hi int
		if found && reviewedString(c.Proof["event_id"]) == reviewedString(wanted.Proof["event_id"]) && json.Unmarshal(c.Proof["start"], &lo) == nil && json.Unmarshal(c.Proof["end"], &hi) == nil && lo >= 0 && hi > lo {
			windows = append(windows, [2]int{lo, hi})
		}
	}
	sort.Slice(windows, func(i, j int) bool { return windows[i][0] < windows[j][0] })
	cursor := start
	for _, window := range windows {
		if window[1] <= cursor {
			continue
		}
		if window[0] > cursor {
			break
		}
		cursor = window[1]
		if cursor >= end {
			return true
		}
	}
	return false
}

// 范围对象只由模型显式状态与引用恢复，不从空引用猜测判断。
func reviewedClaimScopeInput(version string, input map[string]any) (map[string]any, error) {
	flag, nested := input["scope_fields_nested"]
	if !nested {
		return input, nil
	}
	parts, ok := input["parts"].([]any)
	if !reviewedSelectionRevision(version, 112) || flag != true || input["content_kind"] != "assertion" || !ok || len(parts) == 0 || len(parts) > 4 {
		return nil, invalid("合并范围字段标记无效或属于旧合同")
	}
	restored := make([]any, 0, len(parts))
	for _, value := range parts {
		part, ok := value.(map[string]any)
		if !ok {
			return nil, invalid("合并范围部分无效")
		}
		status, statusOK := part["scope_status"].(string)
		refs, refsOK := part["scope_refs"].([]any)
		_, duplicate := part["scope"]
		if duplicate || !statusOK || !candidateMember(status, "matched", "mismatched", "unresolved") || !refsOK || len(refs) > 3 || status != "unresolved" && len(refs) == 0 {
			return nil, invalid("合并范围的状态与显式依据不一致")
		}
		copy := map[string]any{}
		for key, child := range part {
			if key != "scope_status" && key != "scope_refs" {
				copy[key] = child
			}
		}
		copy["scope"] = map[string]any{"status": status, "refs": refs}
		restored = append(restored, copy)
	}
	input["parts"] = restored
	delete(input, "scope_fields_nested")
	return input, nil
}

// 只恢复原始提交形状；派生组范围必须逐值等于各部分引用的并集。
func reviewedClaimInput(version string, claim map[string]any) (map[string]any, error) {
	input := map[string]any{}
	for key, value := range claim {
		if key != "input_sha256" && key != "judgment_context_id" {
			input[key] = value
		}
	}
	flag, derived := input["artifact_refs_derived"]
	if !derived {
		return reviewedClaimScopeInput(version, input)
	}
	if !reviewedSelectionRevision(version, 111) || flag != true || input["content_kind"] != "assertion" {
		return nil, invalid("旧合同或上下文不能声明派生产物范围")
	}
	parts, ok := input["parts"].([]any)
	if !ok || len(parts) == 0 || len(parts) > 4 {
		return nil, invalid("派生产物范围缺少明确部分")
	}
	refs := []any{}
	seen := map[string]bool{}
	for _, value := range parts {
		part, ok := value.(map[string]any)
		if !ok {
			return nil, invalid("派生产物部分无效")
		}
		items, ok := part["artifact_refs"].([]any)
		if !ok || len(items) == 0 || len(items) > 3 {
			return nil, invalid("派生产物部分缺少原文引用")
		}
		for _, ref := range items {
			sha := reviewedClaimHash(ref)
			if !seen[sha] {
				refs = append(refs, ref)
				seen[sha] = true
			}
		}
	}
	if reviewedClaimHash(input["artifact_refs"]) != reviewedClaimHash(refs) {
		return nil, invalid("派生产物范围被扩大、删减或重排")
	}
	delete(input, "artifact_refs")
	delete(input, "artifact_refs_derived")
	return reviewedClaimScopeInput(version, input)
}

func reviewedClaimReferences(b reviewedEvidence, task reviewedTask, raw json.RawMessage) error {
	rawFields, parseErr := candidateMap(raw)
	if parseErr != nil {
		return invalid("断言正文无效")
	}
	if _, err := reviewedClaimInput(b.CandidateVersion, rawFields); err != nil {
		return err
	}
	if reviewedAlternativeCheckRequired(b.CandidateVersion) {
		var original struct {
			Parts  []json.RawMessage `json:"parts"`
			Kind   string            `json:"content_kind"`
			Reason string            `json:"classification_reason"`
		}
		limit := 12
		if reviewedTaskSourceScopeRequired(b.CandidateVersion) {
			limit = 4
		}
		if json.Unmarshal(raw, &original) != nil || original.Parts == nil || len(original.Parts) > limit {
			return invalid("新版断言部分缺失或数量无效")
		}
		context := reviewedContextClaimRequired(b.CandidateVersion) && original.Kind == "context"
		if reviewedContextClaimRequired(b.CandidateVersion) && (!candidateMember(original.Kind, "assertion", "context") || !candidateText(original.Reason, 700)) ||
			context && len(original.Parts) != 0 || !context && len(original.Parts) == 0 {
			return invalid("输出分类缺失、上下文包含断言或实质断言为空")
		}
		for _, rawPart := range original.Parts {
			part, err := reviewedClaimFields(rawPart, "id", "assertion", "artifact_refs", "kind", "goal_relation", "goal_reason", "goal_refs", "relation", "source_refs", "scope_status", "scope_refs", "explanation", "support_check")
			if err != nil {
				return err
			}
			checkKeys := []string{"alternative_status", "scenario", "refs"}
			if reviewedPropertyAlignmentRequired(b.CandidateVersion) {
				checkKeys = append(checkKeys, "source_property_quote", "property_relation")
			}
			if _, err := reviewedClaimFields(part["support_check"], checkKeys...); err != nil {
				return err
			}
		}
	}
	var claim struct {
		Artifacts []json.RawMessage `json:"artifact_refs"`
		Parts     []struct {
			Assertion string                    `json:"assertion"`
			Kind      string                    `json:"kind"`
			Relation  string                    `json:"relation"`
			Scope     string                    `json:"scope_status"`
			Artifacts []json.RawMessage         `json:"artifact_refs"`
			Goals     []json.RawMessage         `json:"goal_refs"`
			Sources   []json.RawMessage         `json:"source_refs"`
			Scopes    []json.RawMessage         `json:"scope_refs"`
			Check     *reviewedAlternativeCheck `json:"support_check"`
		} `json:"parts"`
	}
	if json.Unmarshal(raw, &claim) != nil {
		return invalid("断言原文引用无效")
	}
	locate := func(ref json.RawMessage, requireText bool) (reviewedCitation, string, error) {
		for _, citation := range b.Report.Citations {
			if reviewedRefMatches(ref, citation) && (!requireText || strings.TrimSpace(reviewedString(citation.Proof["quote"])) != "") {
				return citation, reviewedString(citation.Proof["record_alias"]), nil
			}
		}
		return reviewedCitation{}, "", invalid("断言引用没有对应原报告的真实正文定位")
	}
	allowed, submitted := map[string]bool{}, map[string]bool{}
	for _, fact := range task.Process {
		for _, ref := range fact.Refs {
			_, alias, err := locate(ref, false)
			if err != nil {
				return err
			}
			allowed[alias] = true
			if fact.Subject == "submitted_material" {
				submitted[alias] = true
			}
		}
	}
	constructed, err := reviewedConstructionPayloads(b, task, raw)
	if err != nil {
		return err
	}
	for event := range constructed {
		allowed[event] = true
	}
	for event := range reviewedTaskResponses(b, task) {
		allowed[event] = true
	}
	artifacts := map[string]bool{}
	artifactLimit := 3
	if rawFields["artifact_refs_derived"] == true {
		artifactLimit = 12
	}
	if len(claim.Artifacts) == 0 || len(claim.Artifacts) > artifactLimit {
		return invalid("断言组缺少产物原文")
	}
	for _, ref := range claim.Artifacts {
		citation, alias, err := locate(ref, true)
		if err != nil || !allowed[alias] || citation.Role == "user" || citation.Kind == "reasoning" || citation.Kind == "tool_call" && !constructed[alias] {
			return invalid("断言产物不能使用本人要求、调用或内部推理")
		}
		artifacts[alias] = true
	}
	for _, part := range claim.Parts {
		if reviewedLiteralAssertionRequired(b.CandidateVersion) {
			assertion := part.Assertion
			if reviewedSelectionRevision(b.CandidateVersion, 111) && strings.HasPrefix(assertion, "@artifact:") {
				index, err := strconv.Atoi(strings.TrimPrefix(assertion, "@artifact:"))
				if err != nil || index < 0 || index >= len(part.Artifacts) || assertion != fmt.Sprintf("@artifact:%d", index) {
					return invalid("断言产物引用选择器无效")
				}
				citation, _, err := locate(part.Artifacts[index], true)
				if err != nil {
					return err
				}
				assertion = reviewedString(citation.Proof["quote"])
			}
			literal := false
			for _, ref := range part.Artifacts {
				citation, _, err := locate(ref, true)
				if err == nil && candidateText(assertion, 700) && strings.Contains(reviewedString(citation.Proof["quote"]), assertion) {
					literal = true
				}
			}
			if !literal {
				return invalid("被核断言须逐字来自该部分实际产物，不能转述扩大原句或借证明来源自证")
			}
		}
		if reviewedAlternativeCheckRequired(b.CandidateVersion) {
			check := part.Check
			if check == nil || !candidateText(check.Scenario, 500) || !candidateMember(check.Status, "excluded", "possible", "unknown") || check.Refs == nil || len(check.Refs) > 3 ||
				(check.Status == "excluded" && len(check.Refs) == 0) || (part.Relation != "unresolved" && check.Status != "excluded") {
				return invalid("断言支持缺少其他解释核对，或尚有可能解释却登记为支持/反证")
			}
			if reviewedPropertyAlignmentRequired(b.CandidateVersion) {
				if !candidateMember(check.PropertyRelation, "same_property", "entailed_property", "different_property", "uncertain") ||
					check.SourceQuote == nil && check.PropertyRelation != "uncertain" ||
					part.Relation == "direct" && check.PropertyRelation != "same_property" ||
					candidateMember(part.Relation, "entailed_inference", "contradiction") && !candidateMember(check.PropertyRelation, "same_property", "entailed_property") {
					return invalid("来源属性与被核断言尚未对应，不能登记支持或反证")
				}
				if check.SourceQuote != nil {
					quote := *check.SourceQuote
					if reviewedTaskResponsesRequired(b.CandidateVersion) && strings.HasPrefix(quote, "@source:") {
						index, err := strconv.Atoi(strings.TrimPrefix(quote, "@source:"))
						if err != nil || index < 0 || index >= len(part.Sources) || quote != "@source:"+strconv.Itoa(index) {
							return invalid("来源属性引用下标无效")
						}
						citation, _, err := locate(part.Sources[index], true)
						if err != nil {
							return err
						}
						quote = reviewedString(citation.Proof["quote"])
					} else if reviewedSelectionRevision(b.CandidateVersion, 114) && strings.HasPrefix(quote, "@artifact:") {
						index, err := strconv.Atoi(strings.TrimPrefix(quote, "@artifact:"))
						if err != nil || index < 0 || index >= len(part.Artifacts) || quote != "@artifact:"+strconv.Itoa(index) {
							return invalid("属性原句的产物引用下标无效")
						}
						citation, _, err := locate(part.Artifacts[index], true)
						if err != nil {
							return err
						}
						quote = reviewedString(citation.Proof["quote"])
					}
					grounded := false
					for _, ref := range part.Sources {
						citation, _, err := locate(ref, true)
						if err == nil && candidateText(quote, 700) && strings.Contains(reviewedString(citation.Proof["quote"]), quote) {
							grounded = true
						}
					}
					if !grounded {
						return invalid("来源属性须逐字来自本部分来源引用，不能借产物或其他引用窗口代替")
					}
				}
			}
			for _, ref := range check.Refs {
				citation, alias, err := locate(ref, true)
				if err != nil || !allowed[alias] || part.Kind == "external" && (artifacts[alias] || !submitted[alias] && citation.Kind != "tool_result") {
					return invalid("其他解释排除依据越出当前来源，不能用答复自证")
				}
			}
		}
		if len(part.Artifacts) == 0 || len(part.Goals) == 0 || part.Relation != "unresolved" && len(part.Sources) == 0 || part.Scope != "unresolved" && len(part.Scopes) == 0 {
			return invalid("断言支持或范围缺少实际原文")
		}
		toolResult := false
		for field, refs := range map[string][]json.RawMessage{"artifact": part.Artifacts, "goal": part.Goals, "source": part.Sources, "scope": part.Scopes} {
			if len(refs) > 3 {
				return invalid("断言引用超过三条")
			}
			for _, ref := range refs {
				citation, alias, err := locate(ref, true)
				if err != nil || !allowed[alias] {
					return invalid("断言依据越过当前任务原文")
				}
				if field == "goal" && reviewedTaskGoalReferences(b.CandidateVersion) && !reviewedTaskGoalReferenceAllowed(b, task, ref) {
					return invalid("断言目标越过本任务已核本人要求")
				}
				if field == "artifact" && !artifacts[alias] {
					return invalid("断言部分越过本组产物")
				}
				if field == "source" && part.Kind == "external" && (artifacts[alias] || !submitted[alias] && citation.Kind != "tool_result") {
					return invalid("外部结论不能以答复本身或非来源正文自证")
				}
				if field == "source" && citation.Kind == "tool_result" {
					toolResult = true
				}
			}
		}
		if part.Kind == "execution" && part.Relation != "unresolved" && !toolResult {
			return invalid("执行结论缺少真实工具回执")
		}
	}
	return nil
}

func reviewedClaimHash(value any) string {
	raw, err := json.Marshal(value)
	if err != nil {
		return ""
	}
	sha, err := planJSONHash(raw)
	if err != nil {
		return ""
	}
	return sha
}

// 汇总只计算声明之间的关系；来源语义仍须实际原文校准，不能由本函数宣称正确。
func reviewedClaimSummary(claims map[string]json.RawMessage, coverage []reviewedClaimGoal) (map[string]any, error) {
	parts := map[string]reviewedClaimPart{}
	unresolved, contradicted, neededUnknown, neededCounter := []string{}, []string{}, []string{}, []string{}
	assertionGroups := 0
	for key, raw := range claims {
		var claim struct {
			ID     string              `json:"id"`
			Parts  []reviewedClaimPart `json:"parts"`
			Kind   string              `json:"content_kind"`
			Reason string              `json:"classification_reason"`
		}
		if json.Unmarshal(raw, &claim) != nil || claim.ID != key || strings.Contains(key, "/") || claim.Parts == nil || len(claim.Parts) > 12 ||
			claim.Kind == "context" && (len(claim.Parts) != 0 || !candidateText(claim.Reason, 700)) || claim.Kind != "context" && len(claim.Parts) == 0 {
			return nil, invalid("断言组编号、部分或数量无效")
		}
		if claim.Kind != "context" {
			assertionGroups++
		}
		for _, part := range claim.Parts {
			id := key + "/" + part.ID
			if part.ID == "" || strings.Contains(part.ID, "/") || parts[id].ID != "" || !candidateMember(part.Kind, "artifact", "external", "execution") || !candidateMember(part.Goal, "necessary", "incidental", "uncertain") || !candidateMember(part.Relation, "direct", "entailed_inference", "contradiction", "unresolved") || !candidateMember(part.Scope, "matched", "mismatched", "unresolved") {
				return nil, invalid("断言部分重复或类型关系无效")
			}
			parts[id] = part
			unknown := part.Relation == "unresolved" || part.Scope != "matched"
			counter := part.Relation == "contradiction"
			if unknown {
				unresolved = append(unresolved, id)
			}
			if counter {
				contradicted = append(contradicted, id)
			}
			if part.Goal != "incidental" && (unknown || part.Goal == "uncertain") {
				neededUnknown = append(neededUnknown, id)
			}
			if part.Goal != "incidental" && counter {
				neededCounter = append(neededCounter, id)
			}
		}
	}
	covered := map[string]bool{}
	requirements := []any{}
	fully := len(parts) > 0 && len(coverage) > 0 && len(unresolved) == 0 && len(contradicted) == 0
	for index, goal := range coverage {
		if strings.TrimSpace(goal.Goal) == "" || !candidateMember(goal.Kind, "artifact", "external", "execution", "uncertain") {
			return nil, invalid("目标要求缺失或核查类型无效")
		}
		matching := []string{}
		seen := map[string]bool{}
		unknown, counter := false, false
		for _, ref := range goal.Parts {
			id := ref.Claim + "/" + ref.Part
			part, exists := parts[id]
			if !exists || seen[id] || claims[ref.Claim] == nil {
				return nil, invalid("目标绑定的断言部分不存在、重复或越组")
			}
			covered[ref.Claim] = true
			seen[id] = true
			if part.Kind == goal.Kind {
				matching = append(matching, id)
				unknown = unknown || part.Relation == "unresolved" || part.Scope != "matched"
				counter = counter || part.Relation == "contradiction"
			}
		}
		status := "supported"
		if goal.Kind == "uncertain" || len(matching) == 0 || unknown {
			status = "unknown"
		} else if counter {
			status = "contradicted"
		}
		id := fmt.Sprintf("goal:%d", index+1)
		if status == "unknown" {
			neededUnknown = append(neededUnknown, id)
		}
		if status == "contradicted" {
			neededCounter = append(neededCounter, id)
		}
		fully = fully && status == "supported"
		requirements = append(requirements, map[string]any{"id": id, "required_kind": goal.Kind, "matching_parts": matching, "status": status})
	}
	if len(covered) != assertionGroups {
		return nil, invalid("目标覆盖遗漏了已存断言组")
	}
	for _, values := range [][]string{unresolved, contradicted, neededUnknown, neededCounter} {
		sort.Strings(values)
	}
	return map[string]any{"parts": len(parts), "fully_supported": fully, "unresolved_parts": unresolved, "contradicted_parts": contradicted,
		"necessary_unresolved": neededUnknown, "necessary_contradicted": neededCounter, "goal_requirements": requirements}, nil
}

func reviewedGoalClaimsRequired(version string) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261208" || parts[0] == "20261208" && revision >= 56)
}

func reviewedStageContractRequired(version string) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261208" || parts[0] == "20261208" && revision >= 60)
}

func reviewedContextClaimRequired(version string) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261209" || parts[0] == "20261209" && revision >= 85)
}

func reviewedClaimTargets(b reviewedEvidence, tasks map[string]reviewedTask, selected map[string]bool, targets map[string]reviewedTarget) error {
	sourceScopes, err := reviewedTaskSourceScopes(b, tasks, selected)
	if err != nil {
		return err
	}
	summaries := map[string]map[string]any{}
	for taskID, raw := range b.Report.Claims {
		task, exists := tasks[taskID]
		var value reviewedTaskClaims
		version := "zhiyongli-task-claims-20261208.3"
		if reviewedAlternativeCheckRequired(b.CandidateVersion) {
			version = "zhiyongli-task-claims-20261208.4"
		}
		if reviewedLiteralAssertionRequired(b.CandidateVersion) {
			version = "zhiyongli-task-claims-20261208.5"
		}
		if reviewedPropertyAlignmentRequired(b.CandidateVersion) {
			version = "zhiyongli-task-claims-20261208.6"
		}
		if reviewedTaskSourceScopeRequired(b.CandidateVersion) {
			version = "zhiyongli-task-claims-20261209.7"
		}
		if reviewedContextClaimRequired(b.CandidateVersion) {
			version = "zhiyongli-task-claims-20261209.8"
		}
		if reviewedFocusedScope(b.CandidateVersion) {
			version = "zhiyongli-task-claims-20261209.9"
		}
		if reviewedConstructionRequired(b.CandidateVersion) {
			version = "zhiyongli-task-claims-20261209.10"
		}
		if !exists || !selected[taskID] || json.Unmarshal(raw, &value) != nil || value.Completion == nil || value.Completion.Version != version {
			return invalid("任务断言缺少完整目标绑定或属于未选任务")
		}
		root, err := reviewedClaimFields(raw, "task_sha256", "claims", "completion")
		if err != nil {
			return err
		}
		completionKeys := []string{"version", "claims_sha256", "summary", "coverage", "limitations", "input_sha256", "judgment_context_id"}
		if reviewedTaskSourceScopeRequired(b.CandidateVersion) {
			completionKeys = append(completionKeys, "source_scope_sha256")
		}
		if reviewedFocusedScope(b.CandidateVersion) {
			completionKeys = append(completionKeys, "review_scope")
			if value.Completion.ReviewScope != "scoring_relevant_goals" {
				return invalid("关键交付核查须明确评分相关范围")
			}
		}
		completion, err := reviewedClaimFields(root["completion"], completionKeys...)
		if err != nil {
			return err
		}
		if reviewedTaskSourceScopeRequired(b.CandidateVersion) && value.Completion.SourceScopeSHA != sourceScopes[taskID] {
			return invalid("断言收口没有绑定本任务的原冻结材料范围")
		}
		if !hashValid(reviewedString(completion["judgment_context_id"])) {
			return invalid("断言收口会话无效")
		}
		var goals []json.RawMessage
		if json.Unmarshal(completion["coverage"], &goals) != nil || len(goals) == 0 {
			return invalid("目标覆盖为空或无效")
		}
		for _, rawGoal := range goals {
			goal, err := reviewedClaimFields(rawGoal, "goal", "goal_refs", "required_kind", "part_refs", "reason")
			if err != nil {
				return err
			}
			if reviewedTaskGoalReferences(b.CandidateVersion) {
				var goalRefs []json.RawMessage
				if json.Unmarshal(goal["goal_refs"], &goalRefs) != nil || len(goalRefs) == 0 || len(goalRefs) > 3 {
					return invalid("目标覆盖缺少有效本人要求引用")
				}
				for _, ref := range goalRefs {
					if !reviewedTaskGoalReferenceAllowed(b, task, ref) {
						return invalid("目标覆盖越过本任务已核本人要求")
					}
				}
			}
			var refs []json.RawMessage
			if json.Unmarshal(goal["part_refs"], &refs) != nil || string(goal["part_refs"]) == "null" {
				return invalid("具体部分引用须为对象列表")
			}
			for _, ref := range refs {
				if _, err := reviewedClaimFields(ref, "claim_id", "part_id"); err != nil {
					return err
				}
			}
		}
		if len(value.Claims) == 0 {
			for _, fact := range task.Process {
				for _, ref := range fact.Refs {
					for _, citation := range b.Report.Citations {
						if reviewedRefMatches(ref, citation) && citation.Role != "user" && !candidateMember(citation.Kind, "tool_call", "reasoning") && strings.TrimSpace(reviewedString(citation.Proof["quote"])) != "" {
							return invalid("已有可见产物不能用空核查封口")
						}
					}
				}
			}
		}
		taskSHA, _ := planJSONHash(task.Raw)
		if value.TaskSHA != taskSHA || value.Completion.ClaimsSHA != reviewedClaimHash(value.Claims) {
			return invalid("任务断言与原始事实或已存组摘要不符")
		}
		for id, rawClaim := range value.Claims {
			claim, err := candidateMap(rawClaim)
			keys := []string{"id", "label", "artifact_refs", "parts", "limitations"}
			if reviewedContextClaimRequired(b.CandidateVersion) {
				keys = append(keys, "content_kind", "classification_reason")
			}
			if _, exists := claim["construction"]; exists {
				if !reviewedConstructionRequired(b.CandidateVersion) {
					return invalid("旧冻结断言不接受联合产物字段")
				}
				keys = append(keys, "construction")
			}
			if _, exists := claim["artifact_refs_derived"]; exists {
				keys = append(keys, "artifact_refs_derived")
			}
			if _, exists := claim["scope_fields_nested"]; exists {
				keys = append(keys, "scope_fields_nested")
			}
			if err != nil || len(claim) != len(keys)+2 || !hashValid(fmt.Sprint(claim["judgment_context_id"])) {
				return invalid("原始断言字段或判断会话无效")
			}
			sha := claim["input_sha256"]
			for _, key := range keys {
				if _, ok := claim[key]; !ok {
					return invalid("原始断言字段缺失")
				}
			}
			input, inputErr := reviewedClaimInput(b.CandidateVersion, claim)
			if inputErr != nil {
				return inputErr
			}
			if sha != reviewedClaimHash(input) {
				return invalid("原始断言参数被改写")
			}
			if err := reviewedClaimReferences(b, task, rawClaim); err != nil {
				return err
			}
			targets["claim:"+taskID+":"+id] = reviewedTarget{kind: "claim"}
		}
		encodedID, _ := json.Marshal(taskID)
		if value.Completion.InputSHA != reviewedClaimHash(map[string]json.RawMessage{"task_id": encodedID, "coverage": completion["coverage"], "limitations": completion["limitations"]}) {
			return invalid("目标核查收口参数被改写")
		}
		summary, err := reviewedClaimSummary(value.Claims, value.Completion.Coverage)
		if err != nil {
			return err
		}
		provided, err := candidateMap(value.Completion.Summary)
		if err != nil {
			return err
		}
		for _, key := range []string{"unresolved_parts", "contradicted_parts", "necessary_unresolved", "necessary_contradicted"} {
			items, ok := provided[key].([]any)
			if !ok {
				return invalid("断言汇总缺少部分清单")
			}
			ids := []string{}
			for _, item := range items {
				id, ok := item.(string)
				if !ok {
					return invalid("断言汇总部分编号无效")
				}
				ids = append(ids, id)
			}
			sort.Strings(ids)
			provided[key] = ids
		}
		if reviewedClaimHash(provided) != reviewedClaimHash(summary) {
			return invalid("断言整体支持与具体部分或目标类型不符")
		}
		summaries[taskID] = summary
	}
	for _, item := range b.Report.Items {
		for _, row := range item.Quality.Rows {
			if row.Facet != "E13" || row.State != "scored" {
				continue
			}
			summary := summaries[row.Task]
			if summary == nil {
				if reviewedGoalClaimsRequired(b.CandidateVersion) {
					return invalid("E13评分缺少完整目标断言核查")
				}
				continue
			}
			if len(summary["necessary_unresolved"].([]string)) != 0 {
				return invalid("必要外部结论或目标对应部分未知，E13不能补分")
			}
			if row.Level != nil && *row.Level >= 3 && len(summary["necessary_contradicted"].([]string)) != 0 {
				return invalid("必要结论存在反证，不能给充分或突出档")
			}
		}
	}
	return nil
}

// 复核只能受自身核查约束；不能复制初评标签来消除真实分歧。
func reviewedIndependentClaims(b reviewedEvidence, contexts map[string]bool) error {
	parts := strings.Split(strings.TrimPrefix(b.CandidateVersion, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return invalid("候选版本无效")
	}
	revision, err := strconv.Atoi(parts[1])
	if err != nil {
		return invalid("候选版本无效")
	}
	if parts[0] < "20261208" || parts[0] == "20261208" && revision < 59 {
		return nil
	}
	tasks, selected := map[string]reviewedTask{}, map[string]bool{}
	for _, task := range b.Analysis.Tasks {
		tasks[task.ID] = task
	}
	for _, task := range b.Selection.Tasks {
		selected[task.Task] = task.Selected
	}
	view := b
	view.Report.Claims = b.Review.Claims
	view.Report.Citations = map[string]reviewedCitation{}
	for key, citation := range b.Report.Citations {
		view.Report.Citations["initial:"+key] = citation
	}
	for key, citation := range b.ClaimCitations {
		view.Report.Citations["review:"+key] = citation
	}
	view.Report.Items = append(view.Report.Items[:0:0], b.Report.Items...)
	needed := map[string]bool{}
	for index, item := range b.Report.Items {
		view.Report.Items[index].Quality.Rows = nil
		for _, row := range item.Quality.Rows {
			if row.Facet != "E13" {
				continue
			}
			needed[row.Task] = true
			found := false
			for _, finding := range b.Review.Findings {
				if finding.Target == "observation:E1:"+row.Task+":E13" && finding.State != nil {
					own := row
					own.State, own.Level, own.Decision = *finding.State, finding.Level, finding.Decision
					view.Report.Items[index].Quality.Rows = append(view.Report.Items[index].Quality.Rows, own)
					found = true
					break
				}
			}
			if !found {
				return invalid("E13复核意见缺失")
			}
		}
	}
	if len(b.Review.Claims) != len(needed) {
		return invalid("复核自己的任务核查缺失或多余")
	}
	for taskID, raw := range b.Review.Claims {
		if !needed[taskID] {
			return invalid("复核核查越过实际E13任务")
		}
		var value struct {
			Claims map[string]struct {
				Context string `json:"judgment_context_id"`
			} `json:"claims"`
			Completion struct {
				Context string `json:"judgment_context_id"`
			} `json:"completion"`
		}
		if json.Unmarshal(raw, &value) != nil || !contexts[value.Completion.Context] {
			return invalid("复核收口不能继承初评会话")
		}
		for _, claim := range value.Claims {
			if !contexts[claim.Context] {
				return invalid("复核断言不能继承初评会话")
			}
		}
	}
	return reviewedClaimTargets(view, tasks, selected, map[string]reviewedTarget{})
}
