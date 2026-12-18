package zhiyongli

import (
	"encoding/json"
	"path"
	"reflect"
)

const resolvedEvidenceVersion = "zhiyongli-resolved-evidence-20261210.1"

// 将发布副本中的引用键与裁定的原始引用逐一对应，不凭相同文字改变来源。
func reviewedResolutionValue(original, published any, citations map[string]reviewedCitation) bool {
	if ref, ok := original.(map[string]any); ok {
		if key, ok := published.(string); ok && ref["event_id"] != nil {
			raw, _ := json.Marshal(ref)
			citation, found := citations[key]
			return found && reviewedRefMatches(raw, citation)
		}
		other, ok := published.(map[string]any)
		if !ok || len(ref) != len(other) {
			return false
		}
		for key, value := range ref {
			if _, exists := other[key]; !exists || !reviewedResolutionValue(value, other[key], citations) {
				return false
			}
		}
		return true
	}
	if list, ok := original.([]any); ok {
		other, ok := published.([]any)
		if !ok || len(list) != len(other) {
			return false
		}
		for index, value := range list {
			if !reviewedResolutionValue(value, other[index], citations) {
				return false
			}
		}
		return true
	}
	return reflect.DeepEqual(original, published)
}

func reviewedResolutionRows(report map[string]any) (map[string]map[string]any, error) {
	items, ok := report["items"].([]any)
	if !ok {
		return nil, invalid("裁定报告缺少子项")
	}
	rows := map[string]map[string]any{}
	for _, value := range items {
		item, ok := value.(map[string]any)
		if !ok {
			return nil, invalid("裁定子项无效")
		}
		quality, ok := item["quality_score"].(map[string]any)
		if !ok {
			return nil, invalid("裁定子项缺少质量判断")
		}
		observations, ok := quality["observations"].([]any)
		if !ok {
			return nil, invalid("裁定判据无效")
		}
		for _, value := range observations {
			row, ok := value.(map[string]any)
			if !ok {
				return nil, invalid("裁定判据类型无效")
			}
			facet, fok := row["facet_code"].(string)
			task, tok := row["task_id"].(string)
			if !fok || !tok || len(facet) != 3 || task == "" {
				return nil, invalid("裁定判据任务身份无效")
			}
			key := "observation:" + facet[:2] + ":" + task + ":" + facet
			if rows[key] != nil {
				return nil, invalid("裁定判据重复")
			}
			rows[key] = row
		}
	}
	return rows, nil
}

func reviewedResolutionScope(base reviewedEvidence, rows map[string]map[string]any) (map[string]bool, error) {
	chosen, groups := map[string]bool{}, map[string]bool{}
	for _, key := range base.Review.Conflicts {
		row := rows[key]
		if row == nil {
			return nil, invalid("来源或事实分歧不能通过裁定改档消除")
		}
		chosen[key] = true
		groups[row["task_id"].(string)+"\x00"+row["facet_code"].(string)[:1]] = true
	}
	// 旧完整复核按相关维度展开；风险复核只处理实际已复核的分歧。
	if base.Report.Sampling.Observations == nil {
		for key, row := range rows {
			if groups[row["task_id"].(string)+"\x00"+row["facet_code"].(string)[:1]] {
				chosen[key] = true
			}
		}
	}
	return chosen, nil
}

func verifyReviewedResolution(raw, candidate json.RawMessage, rule reviewedRegistration, requests int) error {
	if len(raw) > 64<<20 || !json.Valid(raw) {
		return invalid("裁定证明无效或超过容量")
	}
	value, err := candidateMap(raw)
	sha, hashErr := candidateHash(value)
	var proof struct {
		Version        string            `json:"version"`
		State          string            `json:"state"`
		Candidate      string            `json:"candidate_version"`
		Implementation string            `json:"implementation_sha256"`
		Base           json.RawMessage   `json:"independent_review_evidence"`
		Report         json.RawMessage   `json:"candidate_report"`
		Projection     json.RawMessage   `json:"calculation_projection"`
		Execution      []json.RawMessage `json:"execution_chain"`
		Artifacts      map[string]string `json:"execution_artifacts"`
		Requests       int               `json:"cumulative_requests"`
		Import         *bool             `json:"production_import_allowed"`
		Model          struct {
			SHA      string            `json:"resolution_sha256"`
			Count    int               `json:"targets"`
			Same     bool              `json:"same_implementation_chain"`
			Requests int               `json:"cumulative_requests"`
			Files    map[string]string `json:"files_sha256"`
		} `json:"resolution_model_evidence"`
		Packet struct {
			Version     string `json:"parent_version"`
			Parent      string `json:"report_sha256"`
			Review      string `json:"review_sha256"`
			Policy      string `json:"policy_sha256"`
			Used        int    `json:"inherited_requests"`
			SHA         string `json:"sha256"`
			Directory   string `json:"resolution_directory"`
			Reservation string `json:"reservation"`
			Targets     []struct {
				ID string `json:"id"`
			} `json:"targets"`
		} `json:"resolution_packet"`
		Reservation struct {
			Directory string `json:"directory"`
			SHA       string `json:"packet_sha256"`
		} `json:"resolution_reservation"`
		Proposal struct {
			Version    string            `json:"version"`
			Status     string            `json:"status"`
			Parent     string            `json:"parent_report_sha256"`
			Review     string            `json:"review_sha256"`
			Packet     string            `json:"packet_sha256"`
			Unresolved []string          `json:"unresolved"`
			Import     *bool             `json:"production_import_allowed"`
			Findings   []json.RawMessage `json:"findings"`
		} `json:"resolution_submission"`
	}
	if err != nil || hashErr != nil || value["sha256"] != sha || json.Unmarshal(raw, &proof) != nil ||
		proof.Version != resolvedEvidenceVersion || proof.State != "resolved_native_evidence_verified" || proof.Import == nil || *proof.Import ||
		proof.Candidate != rule.Candidate || proof.Implementation != rule.Implementation || proof.Requests != requests || requests < 1 || requests > 100 ||
		verifyCandidateReviewEvidence(proof.Base, true) != nil {
		return invalid("裁定完整证明身份、登记实现或原复核不符")
	}
	var base reviewedEvidence
	json.Unmarshal(proof.Base, &base)
	baseMap, _ := candidateMap(proof.Base)
	original, _ := candidateMap(baseMapRaw(baseMap["candidate_report"]))
	final, finalErr := candidateMap(proof.Report)
	declared, declaredErr := candidateMap(candidate)
	if finalErr != nil || declaredErr != nil || !reflect.DeepEqual(final, declared) || base.Implementation != rule.Implementation {
		return invalid("裁定报告未绑定当前封装或原生实现")
	}
	packet, packetOK := value["resolution_packet"].(map[string]any)
	if !packetOK || len(proof.Model.Files) == 0 {
		return invalid("裁定缺少完整材料与原始执行回执")
	}
	for name, sha := range proof.Model.Files {
		if !hashValid(sha) || proof.Artifacts[name] != sha {
			return invalid("裁定模型回执缺失或摘要不符")
		}
	}
	packetSHA, e1 := candidateHash(packet)
	reviewSHA, e2 := planJSONHash(baseMapRaw(baseMap["independent_review"]))
	policySHA, e3 := planJSONHash(base.Report.Rule.Policy)
	proposalSHA, e4 := planJSONHash(baseMapRaw(value["resolution_submission"]))
	if e1 != nil || e2 != nil || e3 != nil || e4 != nil || packetSHA != proof.Packet.SHA || proof.Packet.Parent != base.Report.SHA || proof.Packet.Review != reviewSHA ||
		proof.Packet.Version != rule.Candidate || proof.Packet.Policy != policySHA || proof.Packet.Used != base.Execution[len(base.Execution)-1].Cumulative ||
		proof.Packet.Directory == "" || proof.Packet.Reservation == "" || proof.Reservation.Directory != proof.Packet.Directory || proof.Reservation.SHA != packetSHA || !hashValid(proof.Artifacts[proof.Packet.Reservation]) ||
		proof.Proposal.Version != "zhiyongli-resolution-20261208.1" || proof.Proposal.Status != "resolution_proposal_complete" || len(proof.Proposal.Unresolved) != 0 || proof.Proposal.Import == nil || *proof.Proposal.Import ||
		proof.Proposal.Parent != base.Report.SHA || proof.Proposal.Review != reviewSHA || proof.Proposal.Packet != packetSHA || proof.Model.SHA != proposalSHA || !proof.Model.Same || proof.Model.Requests != requests {
		return invalid("裁定未绑定原两轮判断、唯一登记或完整模型提交")
	}
	if err := verifyReviewedResolutionChain(base, value, proof.Artifacts, requests); err != nil {
		return err
	}
	adjudicationContexts := map[string]bool{}
	for i, raw := range proof.Execution[len(base.Execution):] {
		var segment struct {
			Directory string `json:"directory"`
			Context   string `json:"context_id"`
		}
		json.Unmarshal(raw, &segment)
		if i == 0 && segment.Directory != proof.Packet.Directory {
			return invalid("裁定首段偏离唯一登记目录")
		}
		adjudicationContexts[segment.Context] = true
	}
	rows, err := reviewedResolutionRows(original)
	if err != nil {
		return err
	}
	chosen, err := reviewedResolutionScope(base, rows)
	if err != nil {
		return err
	}
	finalRows, err := reviewedResolutionRows(final)
	if err != nil || len(finalRows) != len(rows) || len(chosen) != len(proof.Proposal.Findings) || len(chosen) != len(proof.Packet.Targets) || proof.Model.Count != len(chosen) {
		return invalid("裁定删除、增加或遗漏了既定判据")
	}
	seen := map[string]bool{}
	for _, target := range proof.Packet.Targets {
		if !chosen[target.ID] || seen[target.ID] {
			return invalid("裁定范围偏离实际分歧")
		}
		seen[target.ID] = true
	}
	var published struct {
		Citations map[string]reviewedCitation `json:"citations"`
	}
	json.Unmarshal(proof.Report, &published)
	seen = map[string]bool{}
	for _, raw := range proof.Proposal.Findings {
		finding, err := candidateMap(raw)
		if err != nil {
			return invalid("裁定意见字段无效")
		}
		key, ok := finding["target_id"].(string)
		normalized, nok := finding["normalized_observation"].(map[string]any)
		context, contextOK := finding["judgment_context_id"].(string)
		if !ok || !nok || !chosen[key] || seen[key] || finding["verdict"] != "determined" || !hashValidString(finding["input_sha256"]) || !contextOK || !adjudicationContexts[context] {
			return invalid("裁定意见重复、未决或缺少原模型提交绑定")
		}
		seen[key] = true
		normalized["decision"] = finding["decision"]
		if normalized["state"] == "scored" {
			normalized["case_ids"] = rows[key]["case_ids"]
		} else {
			normalized["case_ids"] = []any{}
		}
		if finding["independent_state"] != normalized["state"] || !reflect.DeepEqual(finding["independent_level"], normalized["level"]) || !reviewedResolutionValue(normalized, finalRows[key], published.Citations) {
			return invalid("裁定后的判据偏离实际条件、原引用或展示判断")
		}
	}
	for key, row := range rows {
		if !chosen[key] && !reflect.DeepEqual(row, finalRows[key]) {
			return invalid("裁定改动了未纳入范围的原判断")
		}
	}
	oldCitations, oldOK := original["citations"].(map[string]any)
	newCitations, newOK := final["citations"].(map[string]any)
	if !oldOK || !newOK {
		return invalid("裁定报告缺少原文引用")
	}
	for key, citation := range oldCitations {
		if !reflect.DeepEqual(citation, newCitations[key]) {
			return invalid("裁定覆盖了原始引用")
		}
	}
	// 分数和子项状态另经正式入口的独立计算核验；来源、任务、规则及其余字段保持。
	if err := reviewedResolutionStructure(original, final); err != nil {
		return err
	}
	projection, projectionErr := candidateMap(proof.Projection)
	projectionSHA, projectionHashErr := candidateHash(projection)
	marker, markerOK := final["resolution_projection"].(map[string]any)
	if projectionErr != nil || projectionHashErr != nil || projection["sha256"] != projectionSHA || !markerOK || marker["projection_sha256"] != projectionSHA ||
		marker["parent_report_sha256"] != base.Report.SHA || marker["resolution_sha256"] != proposalSHA || marker["program_fixture"] != false ||
		projection["program_fixture"] != false || !reflect.DeepEqual(projection["calculation"], final["calculation"]) || !reflect.DeepEqual(projection["assessment_support"], final["assessment_support"]) {
		return invalid("裁定投影摘要、计算或来源绑定不符")
	}
	return nil
}

func baseMapRaw(value any) json.RawMessage { raw, _ := json.Marshal(value); return raw }
func hashValidString(value any) bool       { s, ok := value.(string); return ok && hashValid(s) }

func reviewedResolutionStructure(original, final map[string]any) error {
	a, _ := reviewedJSONMap(original)
	b, _ := reviewedJSONMap(final)
	for _, key := range []string{"sha256", "calculation", "assessment_support", "semantic_validation", "resolution_projection", "citations"} {
		delete(a, key)
		delete(b, key)
	}
	if final["semantic_validation"] != "resolution_proposal_pending_evidence_verification" {
		return invalid("裁定语义状态无效")
	}
	left, lok := a["items"].([]any)
	right, rok := b["items"].([]any)
	if !lok || !rok || len(left) != len(right) {
		return invalid("裁定子项数量改变")
	}
	for i := range left {
		x, xok := left[i].(map[string]any)
		y, yok := right[i].(map[string]any)
		if !xok || !yok {
			return invalid("裁定子项无效")
		}
		for _, key := range []string{"state", "score", "necessary_gap", "summary"} {
			delete(x, key)
			delete(y, key)
		}
		xq, xok := x["quality_score"].(map[string]any)
		yq, yok := y["quality_score"].(map[string]any)
		if !xok || !yok {
			return invalid("裁定质量计算无效")
		}
		for _, key := range []string{"exact", "facets", "observations"} {
			delete(xq, key)
			delete(yq, key)
		}
	}
	if !reflect.DeepEqual(a, b) {
		return invalid("裁定改变了原来源、事实、能力案例或规则")
	}
	return nil
}

func verifyReviewedResolutionChain(base reviewedEvidence, value map[string]any, artifacts map[string]string, requests int) error {
	full, ok := value["execution_chain"].([]any)
	// 用原JSON比较前缀，不能因Go展示结构未声明某字段而漏掉原证明。
	original := value["independent_review_evidence"].(map[string]any)["execution_chain"].([]any)
	if !ok || len(full) <= len(original) || !reflect.DeepEqual(full[:len(original)], original) {
		return invalid("裁定执行没有继承原完整复核链")
	}
	for name, sha := range base.Artifacts {
		if artifacts[name] != sha {
			return invalid("裁定遗漏或改变了原执行回执")
		}
	}
	used, errors := base.Execution[len(base.Execution)-1].Cumulative, 0
	visited := map[string]bool{}
	outputs := 0
	for _, row := range base.Execution {
		visited[row.Context] = true
		if row.State == "output_limit" {
			outputs++
		}
	}
	for i, raw := range full[len(original):] {
		var row struct {
			Directory       string                    `json:"directory"`
			Context         string                    `json:"context_id"`
			Phase           string                    `json:"phase"`
			State           string                    `json:"state"`
			Requests        int                       `json:"requests"`
			Inherited       int                       `json:"inherited_requests"`
			Cumulative      int                       `json:"cumulative_requests"`
			Ledger          string                    `json:"ledger_sha256"`
			Errors          *int                      `json:"tool_errors"`
			InheritedErrors *int                      `json:"inherited_tool_errors"`
			NewErrors       *int                      `json:"new_tool_errors"`
			Transport       *reviewedTransportFailure `json:"transport_failure"`
			Boundary        *reviewedTimeBoundary     `json:"checkpoint_boundary"`
			Pause           *reviewedWindowPause      `json:"window_pause"`
		}
		if json.Unmarshal(baseMapRaw(raw), &row) != nil {
			return invalid("裁定执行段无效")
		}
		context, _ := planJSONHash(baseMapRaw(row.Directory))
		nextContext, nextDirectory := "", ""
		if len(original)+i+1 < len(full) {
			next, ok := full[len(original)+i+1].(map[string]any)
			if !ok {
				return invalid("裁定后续执行段无效")
			}
			nextContext, _ = next["context_id"].(string)
			nextDirectory, _ = next["directory"].(string)
		}
		if row.State == "output_limit" {
			outputs++
		}
		pause := validReviewedWindowPause(row.Pause, base.CandidateVersion, row.State, row.Directory, nextContext, nextDirectory, row.Requests, row.Cumulative, artifacts)
		if row.Pause != nil && !pause || !pause && row.Requests < 1 {
			return invalid("裁定暂停缺少同阶段续接或原始证明")
		}
		if row.Phase != "candidate_adjudication" || row.Context != context || visited[context] || !hashValid(row.Ledger) || row.Inherited != used || row.Cumulative != used+row.Requests || row.Cumulative > 100 || outputs > 1 ||
			!pause && !candidateMember(row.State, "completed", "context_budget_exhausted", "time_budget_exhausted", "needs_receipt_review", "output_limit") || row.State == "completed" && len(original)+i+1 != len(full) ||
			!validReviewedTransportFailure(row.State, row.Directory, base.Report.Source.Case, nextContext, nextDirectory, row.Requests, row.Cumulative, row.Errors, row.Transport, artifacts) ||
			!validReviewedTimeBoundary(row.State, row.Boundary, row.Requests, row.Cumulative) || row.Errors == nil || row.InheritedErrors == nil || row.NewErrors == nil || *row.InheritedErrors != errors || *row.NewErrors < 0 || *row.Errors != errors+*row.NewErrors || *row.Errors >= 10 ||
			!hashValid(artifacts[path.Join(row.Directory, "execution-budget.json")]) {
			return invalid("裁定执行链的预算、终态或错误次数不符")
		}
		visited[context] = true
		used = row.Cumulative
		errors = *row.Errors
		if len(original)+i+1 == len(full) && row.State != "completed" {
			return invalid("裁定尚未完整完成")
		}
	}
	if used != requests {
		return invalid("裁定累计用量不符")
	}
	return nil
}
