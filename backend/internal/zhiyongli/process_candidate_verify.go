package zhiyongli

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"reflect"
	"regexp"
	"strings"
	"time"
)

var candidateProcessVersion = regexp.MustCompile(`^zhiyongli-evidence-candidate-[0-9]{8}\.[0-9]+$`)

func candidateMap(raw []byte) (map[string]any, error) {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	var value map[string]any
	if decoder.Decode(&value) != nil || value == nil {
		return nil, invalid("候选报告必须是JSON对象")
	}
	return value, nil
}

func candidateHash(value map[string]any) (string, error) {
	plain := make(map[string]any, len(value))
	for key, child := range value {
		if key != "sha256" {
			plain[key] = child
		}
	}
	raw, err := canonicalProcessJSON(plain)
	if err != nil {
		return "", err
	}
	sha := sha256.Sum256(raw)
	return hex.EncodeToString(sha[:]), nil
}

// VerifyCandidateCalculation仅供隔离校验。通过不构成正式导入或语义正确性证明。
// 正常Result.Validate仍拒绝候选版本；不为复用计分器编造正式执行回执。
func (r *Result) VerifyCandidateCalculation() error {
	if len(r.ProcessReport) > 8<<20 || !json.Valid(r.ProcessReport) || credentialPattern.Match(r.ProcessReport) {
		return invalid("候选报告无效、过大或含未隐藏凭证")
	}
	value, err := candidateMap(r.ProcessReport)
	if err != nil {
		return err
	}
	version, _ := value["version"].(string)
	marker, _ := value["candidate_protocol"].(map[string]any)
	if !candidateProcessVersion.MatchString(version) || value["status"] != "research_candidate" ||
		value["model"] != "deepseek-v4.1-flash-local" || marker == nil || marker["version"] != version || marker["production_import_allowed"] != false ||
		r.PolicyVersions.Scale != version || r.PolicyVersions.Rules != version || r.PolicyVersions.Aggregation != QualityProcessRule {
		return invalid("候选身份或隔离标记无效")
	}
	actualHash, err := candidateHash(value)
	if err != nil || value["sha256"] != actualHash {
		return invalid("候选报告正文摘要不符")
	}
	rule, _ := value["rule"].(map[string]any)
	expected, err := candidateMap(qualityProcessRule)
	if err != nil {
		return err
	}
	declaredPolicy, _ := rule["decision_policy"].(map[string]any)
	policyVersion, _ := declaredPolicy["version"].(string)
	policyRaw, err := candidateRegisteredPolicy(policyVersion)
	if err != nil {
		return err
	}
	policyMap, err := candidateMap(policyRaw)
	if err != nil {
		return err
	}
	expected["rule_id"], expected["status"] = version, "isolated_candidate"
	expected["parent_rule_id"], expected["decision_policy"] = QualityProcessRule, policyMap
	expected["sha256"], err = candidateHash(expected)
	if err != nil || !reflect.DeepEqual(expected, rule) {
		return invalid("候选规则、权重、判据或判定合同未登记或被改写")
	}
	var policy candidatePolicy
	if json.Unmarshal(policyRaw, &policy) != nil {
		return invalid("候选判定合同无效")
	}
	var body qualityProcessBody
	var decisions struct {
		Items []struct {
			Code    string        `json:"item_code"`
			Cases   []qualityCase `json:"efficiency_cases"`
			Quality struct {
				Rows []struct {
					Task     string          `json:"task_id"`
					Facet    string          `json:"facet_code"`
					State    string          `json:"state"`
					Level    *int            `json:"level"`
					Decision json.RawMessage `json:"decision"`
				} `json:"observations"`
			} `json:"quality_score"`
		} `json:"items"`
		Citations map[string]struct {
			Quote       *string `json:"quote"`
			Role        string  `json:"protocol_role"`
			Kind        string  `json:"kind"`
			Attribution string  `json:"attribution"`
			Proof       struct {
				Event string `json:"event_id"`
			} `json:"proof"`
		} `json:"citations"`
	}
	if json.Unmarshal(r.ProcessReport, &body) != nil || json.Unmarshal(r.ProcessReport, &decisions) != nil {
		return invalid("候选报告字段类型无效")
	}
	if body.Source.Case != r.SourceDigest || !hashValid(r.SourceDigest) || !body.Coverage.Complete || body.Calculation.Version != QualityProcessRule {
		return invalid("候选来源身份、完整范围或计算版本不符")
	}
	period, _ := value["period"].(map[string]any)
	start, _ := period["start"].(string)
	end, _ := period["end"].(string)
	if !strings.HasPrefix(start, r.PeriodStart+"T") || !strings.HasPrefix(end, r.PeriodEnd+"T") || period["timestamp_basis"] != "audit_capture" {
		return invalid("候选内外周期或时间依据不一致")
	}
	a, ea := date(r.PeriodStart)
	b, eb := date(r.PeriodEnd)
	if ea != nil || eb != nil || !candidateMember(r.PeriodType, "week", "month") ||
		(r.PeriodType == "week" && (a.Weekday() != time.Monday || !b.Equal(a.AddDate(0, 0, 7)))) ||
		(r.PeriodType == "month" && (a.Day() != 1 || !b.Equal(a.AddDate(0, 1, 0)))) {
		return invalid("候选周月周期无效")
	}
	periodRaw, err := json.Marshal(value["period"])
	if err != nil {
		return err
	}
	if err = validateProcessWorktime(periodRaw, r.PeriodStart, r.PeriodEnd); err != nil {
		return err
	}
	allowed := map[string]map[string]bool{}
	constructed, err := reviewedReportConstruction(r.ProcessReport, version)
	if err != nil {
		return err
	}
	for _, task := range body.Tasks {
		allowed[task.ID] = map[string]bool{}
		for _, fact := range task.Process {
			for _, ref := range fact.Refs {
				citation, exists := decisions.Citations[ref]
				if !exists || citation.Proof.Event == "" {
					return invalid("候选任务事实缺少真实来源定位")
				}
				allowed[task.ID][citation.Proof.Event] = true
			}
		}
	}
	personal := []string{"instruction", "process_boundary", "method_choice", "valid_delegation", "responsibility_arrangement", "implementation_conditions", "dependency_arrangement", "feedback_adjustment", "reasoned_judgment", "result_disposition", "verification_design", "verification_action"}
	for _, item := range decisions.Items {
		if candidateMember(policy.Version, "zhiyongli-decision-policy-20261208.9", "zhiyongli-decision-policy-20261208.10", "zhiyongli-decision-policy-20261208.11", "zhiyongli-decision-policy-20261210.12") {
			for _, application := range item.Cases {
				if len(application.TriggerRefs) == 0 {
					return invalid("候选能力触发缺少实际本人输入")
				}
				for _, ref := range application.TriggerRefs {
					citation, exists := decisions.Citations[ref]
					if !exists || !candidateMember(citation.Attribution, "person_instruction", "mixed", "provided_material") || citation.Role == "assistant" || candidateMember(citation.Kind, "tool_call", "tool_result") {
						return invalid("辅助背景或未知主体不能替代候选能力触发")
					}
				}
			}
		}
		if len(body.Tasks) > 0 && len(item.Quality.Rows) == 0 {
			return invalid("已有任务的候选子项不能省略全部判据")
		}
		for _, row := range item.Quality.Rows {
			decision, err := decodeCandidateDecision(row.Decision)
			if err != nil {
				return err
			}
			state, level, err := deriveCandidateDecision(row.Facet, decision, policy)
			if err != nil {
				return err
			}
			if row.State != state || !reflect.DeepEqual(level, row.Level) {
				return invalid("候选状态或等级与独立条件推导不一致")
			}
			refs := append(append([]string{}, decision.ScopeRefs...), decision.BehaviorRefs...)
			if decision.MaterialNeed != nil {
				refs = append(refs, decision.MaterialNeed.Refs...)
			}
			for _, condition := range decision.Conditions {
				refs = append(refs, condition.Refs...)
			}
			for _, ref := range refs {
				citation, exists := decisions.Citations[ref]
				if !exists || citation.Quote == nil || !candidateText(*citation.Quote, 1<<20) ||
					!allowed[row.Task][citation.Proof.Event] && !(row.Facet == "E13" && constructed[row.Task][citation.Proof.Event]) {
					return invalid("候选语义引用为空或跨出任务来源")
				}
			}
			if decision.Observed == "observed" && candidateMember(decision.Kind, personal...) {
				for _, ref := range decision.BehaviorRefs {
					citation := decisions.Citations[ref]
					if !candidateMember(citation.Attribution, "person_instruction", "mixed") || citation.Role == "assistant" || candidateMember(citation.Kind, "tool_call", "tool_result") {
						return invalid("候选本人行为不能由AI或工具原文替代")
					}
				}
			}
			if decision.MaterialNeed != nil && decision.Observed == "observed" {
				for _, ref := range decision.BehaviorRefs {
					citation, exists := decisions.Citations[ref]
					if !exists || !candidateMember(citation.Attribution, "person_instruction", "mixed", "provided_material") || citation.Role == "assistant" || candidateMember(citation.Kind, "tool_call", "tool_result") {
						return invalid("P22本人材料行为不能由AI检索或辅助背景替代")
					}
				}
			}
		}
	}
	// 此公共计算段不检查或制造正式执行证明；正式准入仍走原有独立入口。
	return r.validateQualityCalculation(body)
}
