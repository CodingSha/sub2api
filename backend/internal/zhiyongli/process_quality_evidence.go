package zhiyongli

import "encoding/json"

type qualityCase struct {
	ID             string   `json:"id"`
	Task           string   `json:"task_id"`
	Kind           string   `json:"capability_kind"`
	Origin         string   `json:"workflow_origin"`
	Trigger        string   `json:"trigger_mode"`
	State          string   `json:"execution_state"`
	TriggerRefs    []string `json:"trigger_refs"`
	DefinitionRefs []string `json:"definition_refs"`
	ExecutionRefs  []string `json:"execution_refs"`
	Steps          []struct {
		State string   `json:"state"`
		Refs  []string `json:"refs"`
	} `json:"steps"`
}

func qualityRefsInFacts(refs []string, facts map[string]qualityFact, ids []string) bool {
	allowed := map[string]bool{}
	if ids == nil {
		for id := range facts {
			ids = append(ids, id)
		}
	}
	for _, id := range ids {
		for _, ref := range facts[id].Refs {
			allowed[ref] = true
		}
	}
	for _, ref := range refs {
		if !allowed[ref] {
			return false
		}
	}
	return len(refs) > 0
}

func qualityStageAllowed(code, stage string) bool {
	var rule struct {
		Items []struct {
			Code   string `json:"item_code"`
			Facets []struct {
				Stages []string `json:"eligible_stages"`
			} `json:"observation_facets"`
		} `json:"items"`
	}
	if json.Unmarshal(qualityProcessRule, &rule) != nil {
		return false
	}
	for _, item := range rule.Items {
		if item.Code == code {
			for _, f := range item.Facets {
				for _, s := range f.Stages {
					if s == stage {
						return true
					}
				}
			}
		}
	}
	return false
}

// 能力案例只认可当前任务的实际调用；计划、目录与AI自报不代替执行回执。
func validateQualityCases(cases []qualityCase, tasks map[string]map[string]qualityFact, citations map[string]qualityCitation) (map[string]string, map[string]bool, error) {
	applied := map[string]string{}
	flows := map[string]bool{}
	seen := map[string]bool{}
	for _, c := range cases {
		facts, ok := tasks[c.Task]
		if !ok || c.ID == "" || seen[c.ID] {
			return nil, nil, invalid("能力案例任务无效或编号重复")
		}
		seen[c.ID] = true
		if !qualityRefsInFacts(c.TriggerRefs, facts, nil) || !qualityRefsInFacts(c.ExecutionRefs, facts, nil) {
			return nil, nil, invalid("能力触发或执行引用不属于本任务")
		}
		if (c.Origin == "personal_preset" || c.Trigger == "standing_delegation") && !qualityRefsInFacts(c.DefinitionRefs, facts, nil) {
			return nil, nil, invalid("预设流程或持续委托缺少定义依据")
		}
		for _, ref := range c.TriggerRefs {
			p, exists := citations[ref]
			if !exists || p.Role == "assistant" || p.Kind == "tool_call" || p.Kind == "tool_result" {
				return nil, nil, invalid("能力触发不能冒用AI或工具活动")
			}
		}
		tool, result := false, false
		for _, ref := range c.ExecutionRefs {
			p, exists := citations[ref]
			if !exists {
				return nil, nil, invalid("能力执行引用不存在")
			}
			tool = tool || p.Kind == "tool_call" || p.Kind == "tool_result"
			result = result || p.Kind == "tool_result"
		}
		if c.Kind != "direct_model" && (!tool || c.State == "completed" && !result) {
			return nil, nil, invalid("能力执行缺少实际调用或结果")
		}
		actualSteps := 0
		for _, step := range c.Steps {
			if step.State != "planned" && step.State != "not_recorded" {
				if !qualityRefsInFacts(step.Refs, facts, nil) {
					return nil, nil, invalid("流程实际步骤缺少原文")
				}
				actualSteps++
			}
		}
		if c.State == "invoked" || c.State == "partial" || c.State == "completed" || c.State == "failed" {
			applied[c.ID] = c.Task
			flows[c.ID] = c.Origin != "none" && actualSteps >= 2
		}
	}
	return applied, flows, nil
}
