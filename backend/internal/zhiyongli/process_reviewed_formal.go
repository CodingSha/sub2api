package zhiyongli

import (
	"encoding/json"
	"reflect"
	"strconv"
	"strings"
)

type reviewedPublicationProof struct {
	Version   string          `json:"version"`
	Rule      string          `json:"rule_id"`
	Kind      string          `json:"kind"`
	Candidate json.RawMessage `json:"candidate_report"`
	Published json.RawMessage `json:"published_candidate_report"`
	Native    json.RawMessage `json:"native_evidence,omitempty"`
	Resolved  json.RawMessage `json:"resolved_evidence,omitempty"`
	Empty     *struct {
		Manifest       json.RawMessage `json:"manifest"`
		Submission     json.RawMessage `json:"candidate_submission"`
		Implementation json.RawMessage `json:"implementation_manifest"`
	} `json:"source_empty,omitempty"`
	Requests int    `json:"cumulative_requests"`
	SHA      string `json:"sha256"`
}

func verifyReviewedEmpty(proof reviewedPublicationProof, rule reviewedRegistration) error {
	if proof.Empty == nil || len(proof.Native) != 0 || len(proof.Resolved) != 0 || proof.Requests != 0 {
		return invalid("零来源证明不能包含模型执行或复核替身")
	}
	var manifest struct {
		Case     string            `json:"case_id"`
		User     string            `json:"user_id"`
		Records  []json.RawMessage `json:"records"`
		Complete *bool             `json:"source_complete"`
	}
	var body qualityProcessBody
	var execution struct {
		Proof struct {
			Runtime  string `json:"runtime"`
			Requests int    `json:"requests"`
		} `json:"execution_proof"`
		Semantic string `json:"semantic_validation"`
	}
	if json.Unmarshal(proof.Empty.Manifest, &manifest) != nil || json.Unmarshal(proof.Candidate, &body) != nil || json.Unmarshal(proof.Candidate, &execution) != nil ||
		manifest.Records == nil || len(manifest.Records) != 0 || manifest.Complete != nil && !*manifest.Complete ||
		execution.Proof.Runtime != "source_empty" || execution.Proof.Requests != 0 || execution.Semantic != "not_required_empty_source" ||
		body.Source.Case != manifest.Case || body.Source.UserID != manifest.User || !body.Coverage.Complete || body.Coverage.Frozen == nil || *body.Coverage.Frozen != 0 ||
		len(body.Tasks) != 0 || len(body.Citations) != 0 {
		return invalid("零来源报告、范围或人员身份不符")
	}
	identity, err := candidateMap(proof.Empty.Manifest)
	if err != nil {
		return err
	}
	delete(identity, "case_id")
	caseSHA, err := candidateHash(identity)
	if err != nil || caseSHA != manifest.Case {
		return invalid("零来源冻结范围摘要不符")
	}
	implementation, err := candidateMap(proof.Empty.Implementation)
	expected, expectedErr := reviewedJSONMap(map[string]any{"mode": "source_empty", "files": rule.EmptyFiles})
	implementationSHA, hashErr := candidateHash(implementation)
	submitted, submittedErr := candidateMap(proof.Empty.Submission)
	submittedSHA, submittedHashErr := candidateHash(submitted)
	if err != nil || expectedErr != nil || hashErr != nil || submittedErr != nil || submittedHashErr != nil ||
		!reflect.DeepEqual(implementation, expected) || implementationSHA != body.Source.Implementation || submittedSHA != body.Source.Candidate {
		return invalid("零来源程序、原提交或实现绑定不符")
	}
	for _, item := range body.Items {
		if item.State != "unobservable" || item.Gap || item.Blocking || len(item.Quality.Observations) != 0 || len(item.Cases) != 0 {
			return invalid("零来源不能包含能力判断或执行案例")
		}
	}
	return nil
}

func reviewedFormalMap(published map[string]any, rule reviewedRegistration, path, proofSHA string, requests int) (map[string]any, error) {
	result, err := reviewedJSONMap(published)
	if err != nil {
		return nil, err
	}
	ruleMap, ok := result["rule"].(map[string]any)
	period, periodOK := result["period"].(map[string]any)
	if !ok || !periodOK {
		return nil, invalid("复核报告缺少规则或周期")
	}
	ruleMap["rule_id"], ruleMap["status"], ruleMap["parent_rule_id"] = rule.ID, "registered_reviewed", rule.Parent
	ruleMap["candidate_version"], ruleMap["implementation_sha256"] = rule.Candidate, rule.Implementation
	ruleMap, err = reviewedSealMap(ruleMap)
	if err != nil {
		return nil, err
	}
	ruleJSON, _ := reviewedJSONMap(rule)
	registrationSHA, err := candidateHash(ruleJSON)
	if err != nil {
		return nil, err
	}
	runtime, version := "pi", "1.6.1"
	if requests == 0 {
		runtime, version = "source_empty", "1"
	}
	result["rule"] = ruleMap
	result["version"], result["status"], result["semantic_validation"] = ReviewedProcessReportVersion, "validated", "registered_native_review_v1"
	result["model_settings"] = map[string]any{"reasoning_effort": "high"}
	result["execution_proof"] = map[string]any{"runtime": runtime, "runtime_version": version, "requests": requests, "ledger_sha256": proofSHA}
	result["reviewed_execution"] = map[string]any{"version": reviewedPublicationProofVersion, "proof_path": path, "proof_sha256": proofSHA, "registration_sha256": registrationSHA}
	period["scope_kind"] = "production_period"
	return reviewedSealMap(result)
}

func (r *Result) validateReviewedProcess(report map[string]json.RawMessage) error {
	rule, err := registeredReviewedRule(r.PolicyVersions.Rules)
	if err != nil {
		return err
	}
	if r.PolicyVersions.Scale != ReviewedProcessReportVersion || r.PolicyVersions.Aggregation != QualityProcessRule ||
		r.PolicyVersions.Review != "registered_native_review_v1" || r.PolicyVersions.Rating != "pmje-exact-60-70-80-90" {
		return invalid("正式复核报告的版本身份不一致")
	}
	var locator struct {
		Version      string `json:"version"`
		Path         string `json:"proof_path"`
		SHA          string `json:"proof_sha256"`
		Registration string `json:"registration_sha256"`
	}
	if reviewedStrictJSON(report["reviewed_execution"], &locator) != nil || locator.Version != reviewedPublicationProofVersion || !hashValid(locator.SHA) || !hashValid(locator.Registration) {
		return invalid("正式复核报告缺少私有核验文件绑定")
	}
	filename, err := reviewedProofFile(locator.Path)
	if err != nil {
		return err
	}
	raw, err := readReviewedFile(filename, 64<<20)
	if err != nil || reviewedTextSHA(string(raw)) != locator.SHA {
		return invalid("私有核验文件摘要不符")
	}
	var proof reviewedPublicationProof
	value, mapErr := candidateMap(raw)
	sha, hashErr := candidateHash(value)
	if reviewedStrictJSON(raw, &proof) != nil || mapErr != nil || hashErr != nil || sha != proof.SHA || proof.Version != reviewedPublicationProofVersion || proof.Rule != rule.ID {
		return invalid("私有复核证明身份或正文摘要不符")
	}
	original, err := candidateMap(proof.Candidate)
	if err != nil || original["version"] != rule.Candidate {
		return invalid("原候选不是登记的冻结版本")
	}
	originalSHA, err := candidateHash(original)
	if err != nil || original["sha256"] != originalSHA {
		return invalid("原候选正文摘要不符")
	}
	originalRule, ok := original["rule"].(map[string]any)
	policy, policyOK := originalRule["decision_policy"].(map[string]any)
	policySHA, policyErr := candidateHash(policy)
	if !ok || !policyOK || policyErr != nil || policySHA != rule.PolicySHA || policy["version"] != rule.Policy {
		return invalid("原候选判定合同偏离显式登记")
	}
	switch proof.Kind {
	case "source_empty":
		if err := verifyReviewedEmpty(proof, rule); err != nil {
			return err
		}
	case "native_review":
		if proof.Empty != nil || len(proof.Resolved) != 0 || proof.Requests < 1 || proof.Requests > 100 || VerifyReviewedCandidateEvidence(proof.Native) != nil {
			return invalid("初评及独立复核尚未取得完整原生证明")
		}
		var native struct {
			Candidate      json.RawMessage `json:"candidate_report"`
			Version        string          `json:"candidate_version"`
			Implementation string          `json:"implementation_sha256"`
			Chain          []struct {
				Requests int `json:"cumulative_requests"`
			} `json:"execution_chain"`
		}
		if json.Unmarshal(proof.Native, &native) != nil || native.Version != rule.Candidate || native.Implementation != rule.Implementation || len(native.Chain) == 0 || native.Chain[len(native.Chain)-1].Requests != proof.Requests {
			return invalid("完整复核证明未绑定登记实现或累计用量")
		}
		parent, err := candidateMap(native.Candidate)
		if err != nil || !reflect.DeepEqual(parent, original) {
			return invalid("发布报告与原生复核不是同一候选")
		}
	case "native_resolution":
		if proof.Empty != nil || len(proof.Native) != 0 {
			return invalid("裁定证明不能混入其他封装类型")
		}
		if err := verifyReviewedResolution(proof.Resolved, proof.Candidate, rule, proof.Requests); err != nil {
			return err
		}
	default:
		return invalid("复核证明类型未登记")
	}
	declared, err := candidateMap(proof.Published)
	if err != nil {
		return err
	}
	published, err := reviewedPublishedReport(original, declared)
	if err != nil {
		return err
	}
	expected, err := reviewedFormalMap(published, rule, locator.Path, locator.SHA, proof.Requests)
	actual, actualErr := candidateMap(r.ProcessReport)
	if err != nil || actualErr != nil || !reflect.DeepEqual(expected, actual) {
		return invalid("正式发布副本偏离原生判断、脱敏副本或规则登记")
	}
	var body qualityProcessBody
	if json.Unmarshal(proof.Published, &body) != nil {
		return invalid("公开候选字段类型无效")
	}
	uid, idErr := strconv.ParseInt(body.Source.UserID, 10, 64)
	if idErr != nil || uid < 1 || strconv.FormatInt(uid, 10) != body.Source.UserID || r.ScoreReason != published["summary"] || len(strings.TrimSpace(r.ScoreReason)) == 0 || len(r.ScoreReason) > 20000 {
		return invalid("正式复核报告缺少来源人员或可读结论")
	}
	// 独立推导仍使用原候选的真实身份；不伪造旧正式报告或执行回执。
	calculation := *r
	calculation.ProcessReport = proof.Published
	calculation.PolicyVersions.Scale, calculation.PolicyVersions.Rules = rule.Candidate, rule.Candidate
	return calculation.VerifyCandidateCalculation()
}
