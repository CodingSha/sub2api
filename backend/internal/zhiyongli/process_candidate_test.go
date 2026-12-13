package zhiyongli

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestCandidateNewContractRejectsAuxiliaryCapabilityTrigger(t *testing.T) {
	for _, raw := range [][]byte{candidateDecisionPolicyV9, candidateDecisionPolicyV10} {
		policy, _ := candidateMap(raw)
		t.Run(policy["version"].(string), func(t *testing.T) {
			testCandidateRejectsAuxiliaryCapabilityTrigger(t, raw)
		})
	}
}

func testCandidateRejectsAuxiliaryCapabilityTrigger(t *testing.T, raw []byte) {
	t.Helper()
	r, body := candidateVerificationFixture(t)
	rule := body["rule"].(map[string]any)
	rule["decision_policy"], _ = candidateMap(raw)
	if rule["decision_policy"].(map[string]any)["version"] == "zhiyongli-decision-policy-20261208.10" {
		for _, item := range body["items"].([]any) {
			for _, observation := range item.(map[string]any)["quality_score"].(map[string]any)["observations"].([]any) {
				row := observation.(map[string]any)
				if row["facet_code"] == "E13" && row["state"] == "scored" {
					d := row["decision"].(map[string]any)
					conditions := d["requirements"].([]any)
					d["requirements"] = append(conditions, map[string]any{"condition": "合成任务需覆盖指定范围", "need_basis": "user_requirement", "assessment": "met", "support_refs": conditions[0].(map[string]any)["support_refs"], "explanation": "显式夹具条件，不代表真实员工表现"})
				}
			}
		}
	}
	rule["sha256"], _ = candidateHash(rule)
	sealFormal(t, &r, body)
	if err := r.VerifyCandidateCalculation(); err != nil {
		t.Fatal("注入故障前的完整候选必须可核验", err)
	}
	var source map[string]any
	for _, raw := range body["citations"].(map[string]any) {
		if citation := raw.(map[string]any); citation["attribution"] == "person_instruction" {
			source = citation
			break
		}
	}
	if source == nil {
		t.Fatal("夹具缺少本人来源")
	}
	aux := map[string]any{}
	for key, value := range source {
		aux[key] = value
	}
	aux["attribution"] = "agent_control"
	body["citations"].(map[string]any)["aux-trigger"] = aux
	task := body["tasks"].([]any)[0].(map[string]any)
	task["process"] = append(task["process"].([]any), map[string]any{"id": "t1:aux", "subject": "background", "evidence_stage": "background", "refs": []any{"aux-trigger"}})
	for _, raw := range body["items"].([]any) {
		item := raw.(map[string]any)
		if item["item_code"] == "E1" {
			item["efficiency_cases"].([]any)[0].(map[string]any)["trigger_refs"] = []any{"aux-trigger"}
		}
	}
	sealFormal(t, &r, body)
	err := r.VerifyCandidateCalculation()
	if err == nil || !strings.Contains(err.Error(), "辅助背景") {
		t.Fatal("辅助输入不应被当作本人触发", err)
	}
}

func candidateTestPolicy(t *testing.T) candidatePolicy {
	t.Helper()
	var policy candidatePolicy
	if err := json.Unmarshal(candidateDecisionPolicy, &policy); err != nil {
		t.Fatal(err)
	}
	return policy
}

func candidateTestDecision(policy candidatePolicy, code string) candidateDecision {
	return candidateDecision{Applicability: "applicable", ScopeReason: "合成合同验证，不是员工真值", ScopeRefs: []string{"c1"},
		Observed: "observed", Kind: policy.Gates[code].Kinds[0], Behavior: "已观察行为的合成说明", BehaviorRefs: []string{"c1"},
		Conditions: []candidateCondition{{Condition: policy.Core[code], Basis: "criterion", State: "met", Refs: []string{"c1"}, Reason: "合成条件说明"}}, Performance: "ordinary"}
}

func TestCandidateDecisionDerivesEveryFacetWithoutImputingMissing(t *testing.T) {
	policy := candidateTestPolicy(t)
	if len(policy.Gates) != 24 || len(policy.Core) != 24 {
		t.Fatal("须保留完整24判据")
	}
	for code := range policy.Gates {
		t.Run(code, func(t *testing.T) {
			d := candidateTestDecision(policy, code)
			state, level, err := deriveCandidateDecision(code, d, policy)
			if err != nil || state != "scored" || level == nil || *level != 3 {
				t.Fatal("当前普通条件全满足应为3", state, level, err)
			}
			d.Conditions[0].State = "observed_partial"
			state, level, err = deriveCandidateDecision(code, d, policy)
			if err != nil || state != "scored" || level == nil || *level != 2 {
				t.Fatal("已观察部分达成应为2", state, level, err)
			}
			d.Conditions[0].State, d.Conditions[0].Refs = "unknown", []string{}
			state, level, err = deriveCandidateDecision(code, d, policy)
			if err != nil || state != "unobservable" || level != nil {
				t.Fatal("未知不能补为基本档", state, level, err)
			}
			d.Applicability, d.Observed, d.Conditions = "not_applicable", "unobserved", []candidateCondition{}
			state, level, err = deriveCandidateDecision(code, d, policy)
			if err != nil || state != "not_applicable" || level != nil {
				t.Fatal("不适用须保留无分", state, level, err)
			}
			d.Applicability = "applicable"
			state, level, err = deriveCandidateDecision(code, d, policy)
			if err != nil || state != "unobservable" || level != nil {
				t.Fatal("行为未见不能改为不适用", state, level, err)
			}
		})
	}
}

func TestCandidatePolicyV11SeparatesP22MaterialNeedFromPersonalPreparation(t *testing.T) {
	raw, err := candidateRegisteredPolicy("zhiyongli-decision-policy-20261208.11")
	if err != nil {
		t.Fatal(err)
	}
	policy := candidatePolicy{}
	if json.Unmarshal(raw, &policy) != nil {
		t.Fatal("P22 v11合同无效")
	}
	d := candidateTestDecision(policy, "P22")
	d.MaterialNeed = &candidateMaterialNeed{Basis: "task_specific_content", Reason: "当前型号和数量依赖具体资料", Refs: []string{"c1"}}
	if state, level, err := deriveCandidateDecision("P22", d, policy); err != nil || state != "scored" || level == nil {
		t.Fatal("P22任务资料需要应独立可判定", state, level, err)
	}
	d.MaterialNeed.Basis = "no_existing_content_needed"
	if _, _, err := deriveCandidateDecision("P22", d, policy); err == nil {
		t.Fatal("具体型号资料任务不能声明无需既有内容")
	}
	d.MaterialNeed.Basis = "task_specific_content"
	d.Observed, d.BehaviorRefs, d.Conditions = "unobserved", []string{}, []candidateCondition{}
	if state, level, err := deriveCandidateDecision("P22", d, policy); err != nil || state != "unobservable" || level != nil {
		t.Fatal("资料需要不能替本人补造准备行为或得分", state, level, err)
	}
	d.MaterialNeed = nil
	if _, _, err := deriveCandidateDecision("P22", d, policy); err == nil {
		t.Fatal("新版P22缺独立资料需要时不得放行")
	}
}

func TestCandidateDecisionSpecialGradesCannotOverrideUnknownOrCore(t *testing.T) {
	policy := candidateTestPolicy(t)
	for _, wanted := range []int{0, 1, 4} {
		d := candidateTestDecision(policy, "P11")
		if wanted == 4 {
			d.Performance = "exceptional"
		} else {
			d.Performance, d.GapLevel, d.Conditions[0].State = "attributable_gap", &wanted, "observed_partial"
		}
		state, level, err := deriveCandidateDecision("P11", d, policy)
		if err != nil || state != "scored" || level == nil || *level != wanted {
			t.Fatal("合法特殊等级仍须保留，归责/改善原文另由公共证据合同核验", wanted, state, level, err)
		}
	}
	for _, performance := range []string{"exceptional", "attributable_gap"} {
		d := candidateTestDecision(policy, "P11")
		d.Performance, d.Conditions[0].State = performance, "unknown"
		if _, _, err := deriveCandidateDecision("P11", d, policy); err == nil {
			t.Fatal("特殊等级不能覆盖未知")
		}
	}
	d := candidateTestDecision(policy, "P22")
	d.Conditions[0].Condition = "只有路径可以定位"
	if _, _, err := deriveCandidateDecision("P22", d, policy); err == nil {
		t.Fatal("不能把材料实际可用缩为路径可定位")
	}
	d = candidateTestDecision(policy, "J11")
	d.Kind = "instruction"
	if _, _, err := deriveCandidateDecision("J11", d, policy); err == nil {
		t.Fatal("普通指派不能变为本人有据判断")
	}
}

func TestCandidateDecisionRejectsMissingFieldsAndNullRequirements(t *testing.T) {
	policy := candidateTestPolicy(t)
	raw, _ := json.Marshal(candidateTestDecision(policy, "P11"))
	var body map[string]any
	json.Unmarshal(raw, &body)
	delete(body, "gap_level")
	raw, _ = json.Marshal(body)
	if _, err := decodeCandidateDecision(raw); err == nil {
		t.Fatal("缺失字段不能静默补null")
	}
	body["gap_level"], body["requirements"] = nil, nil
	raw, _ = json.Marshal(body)
	if _, err := decodeCandidateDecision(raw); err == nil {
		t.Fatal("requirements的null不能冒充空条件列表")
	}
}

func candidateVerificationFixture(t *testing.T) (Result, map[string]any) {
	t.Helper()
	r, body := qualityResult(t)
	version := "zhiyongli-evidence-candidate-20261207.27"
	r.PolicyVersions.Scale, r.PolicyVersions.Rules, r.PolicyVersions.Aggregation = version, version, QualityProcessRule
	body["version"], body["status"] = version, "research_candidate"
	body["candidate_protocol"] = map[string]any{"version": version, "production_import_allowed": false}
	rule := body["rule"].(map[string]any)
	rule["rule_id"], rule["parent_rule_id"], rule["status"] = version, QualityProcessRule, "isolated_candidate"
	rule["decision_policy"], _ = candidateMap(candidateDecisionPolicy)
	rule["sha256"], _ = candidateHash(rule)
	policy := candidateTestPolicy(t)
	ref := ""
	for key, citation := range body["citations"].(map[string]any) {
		if citation.(map[string]any)["attribution"] == "person_instruction" {
			ref = key
		}
	}
	for _, item := range body["items"].([]any) {
		for _, observation := range item.(map[string]any)["quality_score"].(map[string]any)["observations"].([]any) {
			row := observation.(map[string]any)
			d := candidateTestDecision(policy, row["facet_code"].(string))
			d.ScopeRefs, d.BehaviorRefs, d.Conditions[0].Refs = []string{ref}, []string{ref}, []string{ref}
			if row["state"] == "not_applicable" {
				d.Applicability, d.Observed, d.BehaviorRefs, d.Conditions = "not_applicable", "unobserved", []string{}, []candidateCondition{}
			}
			raw, _ := json.Marshal(d)
			var value any
			json.Unmarshal(raw, &value)
			row["decision"] = value
		}
	}
	sealFormal(t, &r, body)
	return r, body
}

func TestCandidateCalculationIsIndependentAndStillCannotImport(t *testing.T) {
	r, _ := candidateVerificationFixture(t)
	before := string(r.ProcessReport)
	if err := r.VerifyCandidateCalculation(); err != nil {
		t.Fatal(err)
	}
	if before != string(r.ProcessReport) {
		t.Fatal("独立核验不能改写候选")
	}
	if r.Validate() == nil {
		t.Fatal("计算核验不能使候选获得生产导入资格")
	}
}

func TestCandidateCalculationRetainsFrozenDecisionContracts(t *testing.T) {
	for _, version := range []string{"zhiyongli-decision-policy-20261207.6", "zhiyongli-decision-policy-20261207.7", "zhiyongli-decision-policy-20261208.8", "zhiyongli-decision-policy-20261208.9", "zhiyongli-decision-policy-20261208.10", "zhiyongli-decision-policy-20261208.11", "zhiyongli-decision-policy-20261210.12"} {
		t.Run(version, func(t *testing.T) {
			r, body := candidateVerificationFixture(t)
			raw, err := candidateRegisteredPolicy(version)
			if err != nil {
				t.Fatal(err)
			}
			rule := body["rule"].(map[string]any)
			rule["decision_policy"], _ = candidateMap(raw)
			if candidateMember(version, "zhiyongli-decision-policy-20261208.10", "zhiyongli-decision-policy-20261208.11", "zhiyongli-decision-policy-20261210.12") {
				// 新合同的正例显式声明合成任务条件，不能把旧core-only夹具直接改版本。
				for _, item := range body["items"].([]any) {
					for _, observation := range item.(map[string]any)["quality_score"].(map[string]any)["observations"].([]any) {
						row := observation.(map[string]any)
						if candidateMember(version, "zhiyongli-decision-policy-20261208.11", "zhiyongli-decision-policy-20261210.12") && row["facet_code"] == "P22" {
							d := row["decision"].(map[string]any)
							d["material_need"] = map[string]any{"basis": "task_specific_content", "explanation": "合成任务依赖已给定材料", "refs": d["scope_refs"]}
						}
						if row["facet_code"] == "E13" && row["state"] == "scored" {
							d := row["decision"].(map[string]any)
							conditions := d["requirements"].([]any)
							d["requirements"] = append(conditions, map[string]any{"condition": "合成任务需要当前结果覆盖已指定的范围", "need_basis": "user_requirement", "assessment": "met", "support_refs": conditions[0].(map[string]any)["support_refs"], "explanation": "仅验证显式条件及计算合同，不代表真实员工语义"})
						}
					}
				}
			}
			rule["sha256"], _ = candidateHash(rule)
			sealFormal(t, &r, body)
			if err := r.VerifyCandidateCalculation(); err != nil {
				t.Fatal(err)
			}
			if r.Validate() == nil {
				t.Fatal("候选合同登记不能开启正式导入")
			}
			policy := rule["decision_policy"].(map[string]any)
			policy["rules"] = []any{"篡改规则后重新签名仍须拒绝"}
			rule["sha256"], _ = candidateHash(rule)
			sealFormal(t, &r, body)
			if r.VerifyCandidateCalculation() == nil {
				t.Fatal("已登记版本不能承载改写的语义合同")
			}
		})
	}
	if _, err := candidateRegisteredPolicy("zhiyongli-decision-policy-20261207.999"); err == nil {
		t.Fatal("未知版本不得套用当前合同")
	}
}

func TestCandidateE13KeyResultRequiresConcreteEvidenceOnlyInV10(t *testing.T) {
	for _, version := range []string{"zhiyongli-decision-policy-20261208.9", "zhiyongli-decision-policy-20261208.10"} {
		raw, err := candidateRegisteredPolicy(version)
		if err != nil {
			t.Fatal(err)
		}
		var policy candidatePolicy
		if err := json.Unmarshal(raw, &policy); err != nil {
			t.Fatal(err)
		}
		d := candidateTestDecision(policy, "E13")
		_, _, err = deriveCandidateDecision("E13", d, policy)
		if (err != nil) != (version == "zhiyongli-decision-policy-20261208.10") {
			t.Fatal("旧判断保持，新合同须核具体要求", version, err)
		}
		d.Conditions = append(d.Conditions, candidateCondition{Condition: "合成任务需要核实部件是否可替换", Basis: "user_requirement", State: "unknown", Refs: []string{}, Reason: "已有答复但关键机制未核实"})
		state, level, err := deriveCandidateDecision("E13", d, policy)
		if err != nil || state != "unobservable" || level != nil {
			t.Fatal("未知不能因已有答复补分", state, level, err)
		}
		d.Conditions[1].State, d.Conditions[1].Refs = "met", []string{"source"}
		state, level, err = deriveCandidateDecision("E13", d, policy)
		if err != nil || state != "scored" || level == nil || *level != 3 {
			t.Fatal("实际条件满足才充分", state, level, err)
		}
	}
}

func TestCandidateE23RequiresConcreteNeedOnlyForNewContract(t *testing.T) {
	for _, version := range []string{"zhiyongli-decision-policy-20261207.7", "zhiyongli-decision-policy-20261208.8", "zhiyongli-decision-policy-20261208.9", "zhiyongli-decision-policy-20261208.10"} {
		raw, err := candidateRegisteredPolicy(version)
		if err != nil {
			t.Fatal(err)
		}
		var policy candidatePolicy
		if err := json.Unmarshal(raw, &policy); err != nil {
			t.Fatal(err)
		}
		d := candidateTestDecision(policy, "E23")
		_, _, err = deriveCandidateDecision("E23", d, policy)
		if (err != nil) != candidateMember(version, "zhiyongli-decision-policy-20261208.8", "zhiyongli-decision-policy-20261208.9", "zhiyongli-decision-policy-20261208.10") {
			t.Fatal("旧合同保持，新合同不能仅重复通用条件", version, err)
		}
		copy := d.Conditions[0]
		copy.Basis = "observed_context"
		d.Conditions = append(d.Conditions, copy)
		if candidateMember(version, "zhiyongli-decision-policy-20261208.8", "zhiyongli-decision-policy-20261208.9", "zhiyongli-decision-policy-20261208.10") {
			if _, _, err := deriveCandidateDecision("E23", d, policy); err == nil {
				t.Fatal("改写need_basis不能冒充具体控制需要")
			}
		}
		d.Conditions[1].Condition = "合成任务要求写入前确认待写入范围"
		state, level, err := deriveCandidateDecision("E23", d, policy)
		if err != nil || state != "scored" || level == nil || *level != 3 {
			t.Fatal("实际需要和相称处理可评", state, level, err)
		}
		d.Conditions[1].State, d.Conditions[1].Refs = "unknown", []string{}
		state, level, err = deriveCandidateDecision("E23", d, policy)
		if err != nil || state != "unobservable" || level != nil {
			t.Fatal("具体需要的处理未知仍应无分", state, level, err)
		}
		d.Applicability, d.Observed, d.Conditions = "not_applicable", "unobserved", []candidateCondition{}
		state, level, err = deriveCandidateDecision("E23", d, policy)
		if err != nil || state != "not_applicable" || level != nil {
			t.Fatal("新合同不能强制存在流程控制需要", state, level, err)
		}
	}
}

func TestCandidateCalculationRejectsResealedTampering(t *testing.T) {
	changes := map[string]func(*Result, map[string]any){
		"等级与条件不符": func(r *Result, b map[string]any) {
			b["items"].([]any)[0].(map[string]any)["quality_score"].(map[string]any)["observations"].([]any)[0].(map[string]any)["level"] = json.Number("2")
		},
		"展示总分篡改": func(r *Result, b map[string]any) { r.Score = ptr("99.9") },
		"权重篡改": func(r *Result, b map[string]any) {
			b["rule"].(map[string]any)["weights"].(map[string]any)["P"] = "1/2"
		},
		"正式导入标记": func(r *Result, b map[string]any) {
			b["candidate_protocol"].(map[string]any)["production_import_allowed"] = true
		},
		"正文周期错位": func(r *Result, b map[string]any) {
			b["period"].(map[string]any)["start"] = "2026-11-23T00:00:00+08:00"
		},
		"AI冒充本人": func(r *Result, b map[string]any) {
			for _, citation := range b["citations"].(map[string]any) {
				citation.(map[string]any)["attribution"] = "agent_control"
			}
		},
	}
	for name, change := range changes {
		t.Run(name, func(t *testing.T) {
			r, body := candidateVerificationFixture(t)
			change(&r, body)
			sealFormal(t, &r, body)
			if r.VerifyCandidateCalculation() == nil {
				t.Fatal("重新签名也不能放行语义、计分或隔离标记篡改")
			}
		})
	}
}
