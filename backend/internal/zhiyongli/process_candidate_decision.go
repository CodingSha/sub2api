package zhiyongli

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"strings"
	"unicode/utf8"
)

// 候选语义与数值计分分别核验；此文件不登记正式规则或启用生产入口。
//
//go:embed process-decision-policy-20261207.json
var candidateDecisionPolicy []byte

//go:embed process-decision-policy-20261207-v7.json
var candidateDecisionPolicyV7 []byte

//go:embed process-decision-policy-20261208-v8.json
var candidateDecisionPolicyV8 []byte

//go:embed process-decision-policy-20261208-v9.json
var candidateDecisionPolicyV9 []byte

//go:embed process-decision-policy-20261208-v10.json
var candidateDecisionPolicyV10 []byte

//go:embed process-decision-policy-20261208-v11.json
var candidateDecisionPolicyV11 []byte

//go:embed process-decision-policy-20261210-v12.json
var candidateDecisionPolicyV12 []byte

func candidateRegisteredPolicy(version string) ([]byte, error) {
	switch version {
	case "zhiyongli-decision-policy-20261207.6":
		return candidateDecisionPolicy, nil
	case "zhiyongli-decision-policy-20261207.7":
		return candidateDecisionPolicyV7, nil
	case "zhiyongli-decision-policy-20261208.8":
		return candidateDecisionPolicyV8, nil
	case "zhiyongli-decision-policy-20261208.9":
		return candidateDecisionPolicyV9, nil
	case "zhiyongli-decision-policy-20261208.10":
		return candidateDecisionPolicyV10, nil
	case "zhiyongli-decision-policy-20261208.11":
		return candidateDecisionPolicyV11, nil
	case "zhiyongli-decision-policy-20261210.12":
		return candidateDecisionPolicyV12, nil
	default:
		return nil, invalid("候选判定合同未登记")
	}
}

type candidateCondition struct {
	Condition string   `json:"condition"`
	Basis     string   `json:"need_basis"`
	State     string   `json:"assessment"`
	Refs      []string `json:"support_refs"`
	Reason    string   `json:"explanation"`
}

type candidateDecision struct {
	Applicability        string                 `json:"applicability"`
	ScopeReason          string                 `json:"applicability_reason"`
	ScopeRefs            []string               `json:"scope_refs"`
	Observed             string                 `json:"behavior_status"`
	Kind                 string                 `json:"behavior_kind"`
	Behavior             string                 `json:"behavior_description"`
	BehaviorRefs         []string               `json:"behavior_refs"`
	Conditions           []candidateCondition   `json:"requirements"`
	Performance          string                 `json:"performance"`
	GapLevel             *int                   `json:"gap_level"`
	MaterialNeed         *candidateMaterialNeed `json:"material_need,omitempty"`
	MaterialNeedDeclared bool                   `json:"-"`
}

type candidateMaterialNeed struct {
	Basis  string   `json:"basis"`
	Reason string   `json:"explanation"`
	Refs   []string `json:"refs"`
}

type candidatePolicy struct {
	Version string `json:"version"`
	Gates   map[string]struct {
		Kinds []string `json:"behavior_kinds"`
	} `json:"gates"`
	Core map[string]string `json:"required_core"`
}

func candidateStrictJSON(raw json.RawMessage, fields []string, value any) error {
	var keys map[string]json.RawMessage
	if json.Unmarshal(raw, &keys) != nil || len(keys) != len(fields) {
		return invalid("候选判断字段缺失或有多余字段")
	}
	for _, key := range fields {
		if _, ok := keys[key]; !ok {
			return invalid("候选判断缺少字段：" + key)
		}
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(value) != nil {
		return invalid("候选判断字段类型无效")
	}
	return nil
}

func candidateText(value string, maximum int) bool {
	return strings.TrimSpace(value) != "" && utf8.RuneCountInString(value) <= maximum
}

func candidateMember(value string, options ...string) bool {
	for _, option := range options {
		if value == option {
			return true
		}
	}
	return false
}

func decodeCandidateDecision(raw json.RawMessage) (candidateDecision, error) {
	var value candidateDecision
	var fields map[string]json.RawMessage
	json.Unmarshal(raw, &fields)
	keys := []string{"applicability", "applicability_reason", "scope_refs", "behavior_status", "behavior_kind", "behavior_description", "behavior_refs", "requirements", "performance", "gap_level"}
	_, value.MaterialNeedDeclared = fields["material_need"]
	if value.MaterialNeedDeclared {
		keys = append(keys, "material_need")
	}
	err := candidateStrictJSON(raw, keys, &value)
	if err != nil {
		return value, err
	}
	if value.MaterialNeedDeclared {
		if err = candidateStrictJSON(fields["material_need"], []string{"basis", "explanation", "refs"}, value.MaterialNeed); err != nil {
			return value, err
		}
	}
	var conditions []json.RawMessage
	if json.Unmarshal(fields["requirements"], &conditions) != nil || conditions == nil {
		return value, invalid("候选requirements必须是数组")
	}
	for _, condition := range conditions {
		var checked candidateCondition
		if err = candidateStrictJSON(condition, []string{"condition", "need_basis", "assessment", "support_refs", "explanation"}, &checked); err != nil {
			return value, err
		}
	}
	return value, nil
}

func deriveCandidateDecision(code string, d candidateDecision, policy candidatePolicy) (string, *int, error) {
	needRequired := code == "P22" && candidateMember(policy.Version, "zhiyongli-decision-policy-20261208.11", "zhiyongli-decision-policy-20261210.12")
	if needRequired {
		n := d.MaterialNeed
		states := map[string]string{"task_specific_content": "applicable", "provided_input_content": "applicable", "no_existing_content_needed": "not_applicable", "unclear": "unknown"}
		if n == nil || !candidateText(n.Reason, 500) || len(n.Refs) == 0 || len(n.Refs) > 3 || states[n.Basis] == "" || states[n.Basis] != d.Applicability {
			return "", nil, invalid("P22任务资料需要与适用性不一致或缺少独立依据；AI检索与本人未提供不能消除已确认需要")
		}
	} else if d.MaterialNeedDeclared || d.MaterialNeed != nil {
		return "", nil, invalid("当前合同或判据不接收material_need")
	}
	gate, exists := policy.Gates[code]
	if !exists || !candidateMember(d.Applicability, "applicable", "not_applicable", "unknown") ||
		!candidateText(d.ScopeReason, 500) || !candidateText(d.Behavior, 500) ||
		d.ScopeRefs == nil || len(d.ScopeRefs) == 0 || len(d.ScopeRefs) > 3 || d.BehaviorRefs == nil || len(d.BehaviorRefs) > 3 ||
		!candidateMember(d.Observed, "observed", "unobserved") || !candidateMember(d.Performance, "ordinary", "attributable_gap", "exceptional") ||
		d.Conditions == nil || len(d.Conditions) > 3 {
		return "", nil, invalid("候选适用性、行为或必要条件无效")
	}
	coreCount, partial, unknown := 0, false, false
	for _, c := range d.Conditions {
		if !candidateText(c.Condition, 300) || !candidateText(c.Reason, 500) ||
			!candidateMember(c.Basis, "criterion", "user_requirement", "observed_context") ||
			!candidateMember(c.State, "met", "observed_partial", "unknown") || c.Refs == nil || len(c.Refs) > 3 ||
			(c.State != "unknown" && len(c.Refs) == 0) {
			return "", nil, invalid("候选必要条件缺少有效状态或原文")
		}
		if c.Basis == "criterion" {
			coreCount++
			if d.Observed == "observed" && d.Applicability == "applicable" && c.Condition != policy.Core[code] {
				return "", nil, invalid("候选判据不能缩减完整核心条件")
			}
		}
		partial = partial || c.State == "observed_partial"
		unknown = unknown || c.State == "unknown"
	}
	if d.Observed == "observed" && d.Applicability == "applicable" && coreCount != 1 {
		return "", nil, invalid("候选已观察行为必须核对唯一完整核心条件")
	}
	state := "scored"
	if d.Applicability == "not_applicable" {
		if len(d.Conditions) != 0 {
			return "", nil, invalid("不适用不能同时声明当前必要条件")
		}
		state = "not_applicable"
	} else if d.Applicability == "unknown" || d.Observed == "unobserved" {
		state = "unobservable"
	} else {
		if !candidateMember(d.Kind, gate.Kinds...) || len(d.BehaviorRefs) == 0 || len(d.Conditions) == 0 {
			return "", nil, invalid("候选已观察行为缺少对应种类或依据")
		}
		if unknown {
			state = "unobservable"
		}
	}
	if state != "scored" {
		if d.Performance != "ordinary" || d.GapLevel != nil {
			return "", nil, invalid("缺证或不适用不能声明归责或突出改善")
		}
		return state, nil, nil
	}
	needsContext := code == "E23" && candidateMember(policy.Version, "zhiyongli-decision-policy-20261208.8", "zhiyongli-decision-policy-20261208.9", "zhiyongli-decision-policy-20261208.10", "zhiyongli-decision-policy-20261208.11", "zhiyongli-decision-policy-20261210.12") || code == "E13" && candidateMember(policy.Version, "zhiyongli-decision-policy-20261208.10", "zhiyongli-decision-policy-20261208.11", "zhiyongli-decision-policy-20261210.12")
	if needsContext {
		concreteNeed := false
		for _, c := range d.Conditions {
			if candidateMember(c.Basis, "user_requirement", "observed_context") && strings.TrimSpace(c.Condition) != policy.Core[code] {
				concreteNeed = true
			}
		}
		if !concreteNeed {
			return "", nil, invalid(code + "可评分时须另列本任务具体要求及原文，不能仅重复通用核心条件")
		}
	}
	level := 3
	if partial {
		level = 2
	}
	if d.Performance == "attributable_gap" {
		if level != 2 || d.GapLevel == nil || (*d.GapLevel != 0 && *d.GapLevel != 1) {
			return "", nil, invalid("归责不足须先有已观察部分达成及0或1等级")
		}
		level = *d.GapLevel
	} else if d.Performance == "exceptional" {
		if level != 3 || d.GapLevel != nil {
			return "", nil, invalid("突出改善不能覆盖未知或已观察不足")
		}
		level = 4
	} else if d.GapLevel != nil {
		return "", nil, invalid("普通质量不能填写归责等级")
	}
	return state, &level, nil
}
