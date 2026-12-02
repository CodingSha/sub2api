package zhiyongli

import (
	"encoding/json"
	"reflect"
	"strings"
	"unicode/utf8"
)

type planReportItem struct {
	Code      string          `json:"item_code"`
	Dimension string          `json:"dimension_code"`
	State     string          `json:"state"`
	Score     json.RawMessage `json:"score"`
	Gap       bool            `json:"necessary_gap"`
	Blocking  bool            `json:"blocking"`
	Quality   struct {
		Score  *string                `json:"score"`
		Levels map[string]json.Number `json:"level_scores"`
		Facets []struct {
			qualityFacet
			Name      string `json:"name"`
			Criterion string `json:"criterion"`
		} `json:"facets"`
		Version      string               `json:"version"`
		Exact        *string              `json:"exact"`
		Observations []qualityObservation `json:"observations"`
	} `json:"quality_score"`
}
type planReport struct {
	Status string `json:"status"`
	SHA    string `json:"sha256"`
	Model  struct {
		Effort string `json:"reasoning_effort"`
	} `json:"model_settings"`
	Rule struct {
		ID   string          `json:"rule_id"`
		SHA  string          `json:"sha256"`
		Plan json.RawMessage `json:"plan"`
	} `json:"rule"`
	Scheme struct {
		ID      string `json:"id"`
		Version string `json:"version"`
		Name    string `json:"name"`
		SHA     string `json:"sha256"`
	} `json:"scheme"`
	Coverage struct {
		Complete bool `json:"source_complete"`
		Frozen   int  `json:"frozen_records"`
	} `json:"coverage"`
	Source struct {
		User           string `json:"user_id"`
		Case           string `json:"case_id"`
		Candidate      string `json:"candidate_sha256"`
		Implementation string `json:"implementation_manifest_sha256"`
	} `json:"source"`
	Execution struct {
		Runtime  string `json:"runtime"`
		Version  string `json:"runtime_version"`
		Requests int    `json:"requests"`
		Ledger   string `json:"ledger_sha256"`
	} `json:"execution_proof"`
	Items []planReportItem `json:"items"`
	Tasks []struct {
		ID      string        `json:"id"`
		Process []qualityFact `json:"process"`
	} `json:"tasks"`
	Citations map[string]struct {
		qualityCitation
		Attribution *string `json:"attribution"`
		Context     struct {
			Text  string `json:"text"`
			Start int    `json:"start"`
		} `json:"context"`
		Proof struct {
			Body  string `json:"body_sha256"`
			Start int    `json:"start"`
			End   int    `json:"end"`
		} `json:"proof"`
	} `json:"citations"`
	Names       map[string]string `json:"dimension_names"`
	Calculation struct {
		Version    string   `json:"version"`
		Covered    string   `json:"covered_weight"`
		Missing    []string `json:"missing_dimensions"`
		Status     string   `json:"status"`
		Exact      *string  `json:"exact"`
		Score      *string  `json:"score"`
		Rating     *string  `json:"rating"`
		Dimensions []struct {
			Code  string  `json:"code"`
			Count int     `json:"scored_items"`
			Gap   bool    `json:"necessary_gap"`
			Exact *string `json:"exact"`
			Score *string `json:"score"`
		} `json:"dimensions"`
	} `json:"calculation"`
}

func planTaskEvidence(b planReport) (map[string]map[string]qualityFact, error) {
	tasks := map[string]map[string]qualityFact{}
	for _, t := range b.Tasks {
		if t.ID == "" || tasks[t.ID] != nil {
			return nil, invalid("方案任务重复")
		}
		tasks[t.ID] = map[string]qualityFact{}
		for _, f := range t.Process {
			if f.ID == "" || tasks[t.ID][f.ID].ID != "" || len(f.Refs) == 0 {
				return nil, invalid("方案事实重复或缺少引用")
			}
			for _, ref := range f.Refs {
				c, ok := b.Citations[ref]
				if !ok || c.Quote == nil || !hashValid(c.Proof.Body) {
					return nil, invalid("方案事实引用无效")
				}
				start, end := c.Proof.Start-c.Context.Start, c.Proof.End-c.Context.Start
				content := []rune(c.Context.Text)
				if start < 0 || end < start || end > len(content) || string(content[start:end]) != *c.Quote {
					return nil, invalid("方案原文定位不符")
				}
				if f.Subject == "person_instruction" && (c.Attribution == nil || (*c.Attribution != "person_instruction" && *c.Attribution != "mixed") || c.Role == "assistant" || c.Role == "system" || c.Role == "developer") {
					return nil, invalid("本人事实归属不符")
				}
			}
			tasks[t.ID][f.ID] = f
		}
	}
	return tasks, nil
}
func validatePlanObservation(o qualityObservation, facts map[string]qualityFact, p reviewPlan) error {
	expected, actual := map[string]bool{}, map[string]bool{}
	primary := false
	for _, id := range o.Facts {
		f, ok := facts[id]
		if !ok {
			return invalid("方案本人事实不属于任务")
		}
		primary = primary || (f.Subject == "person_instruction" && f.Stage != "background" && f.Stage != "unresolved")
	}
	for _, id := range append(append([]string{}, o.Facts...), o.Contexts...) {
		f, ok := facts[id]
		if !ok {
			return invalid("方案情境不属于任务")
		}
		for _, ref := range f.Refs {
			expected[ref] = true
		}
	}
	for _, ref := range o.Refs {
		actual[ref] = true
	}
	if !reflect.DeepEqual(expected, actual) {
		return invalid("方案判断引用不符")
	}
	if o.Evidence != "sufficient" && o.Evidence != "partial" && o.Evidence != "insufficient" {
		return invalid("方案证据状态无效")
	}
	if o.State == "scored" && (!primary || o.Level == nil || o.Evidence == "insufficient") {
		return invalid("方案评分缺少本人依据")
	}
	if o.State != "scored" && (o.Score != nil || o.LevelName != nil) {
		return invalid("未评判断不能带分")
	}
	if o.Level != nil {
		valid := false
		for _, l := range p.Levels {
			valid = valid || (l.ID == *o.Level && o.Score != nil && *o.Score == l.Score && o.LevelName != nil && *o.LevelName == l.Name)
		}
		if !valid {
			return invalid("方案等级展示不符")
		}
	}
	return nil
}
func validatePlanEvidence(b planReport, p reviewPlan) error {
	tasks, err := planTaskEvidence(b)
	if err != nil {
		return err
	}
	definitions, facets, counts := planEvidenceDefinitions(p)
	seen := map[string]bool{}
	for _, i := range b.Items {
		definition, ok := definitions[i.Code]
		if !ok || seen[i.Code] || definition.Dimension != i.Dimension || i.Blocking || i.Quality.Version != b.Rule.ID {
			return invalid("方案分项未登记或重复")
		}
		seen[i.Code] = true
		if len(tasks) > 0 && len(i.Quality.Observations) == 0 {
			return invalid("已有任务不能跳过全部判据")
		}
		keys := map[string]bool{}
		rowCounts := map[string]int{}
		for _, o := range i.Quality.Observations {
			facts, ok := tasks[o.Task]
			key := o.Task + "\x00" + o.Facet
			if !ok || facets[o.Facet] != i.Code || keys[key] || strings.TrimSpace(o.Reason) == "" {
				return invalid("方案判据任务无效或重复")
			}
			keys[key] = true
			rowCounts[o.Task]++
			if err = validatePlanObservation(o, facts, p); err != nil {
				return err
			}
		}
		if len(rowCounts) > p.Review.MaxTasks {
			return invalid("代表任务超出方案上限")
		}
		for _, count := range rowCounts {
			if count != counts[i.Code] {
				return invalid("方案任务遗漏判据")
			}
		}
		if utf8.RuneCountInString(i.Code) > 40 {
			return invalid("方案编号过长")
		}
	}
	return nil
}

func planEvidenceDefinitions(p reviewPlan) (map[string]reviewPlanNode, map[string]string, map[string]int) {
	definitions := map[string]reviewPlanNode{}
	for _, i := range p.Items {
		definitions[i.Code] = i
	}
	facets := map[string]string{}
	counts := map[string]int{}
	for _, f := range p.Facets {
		facets[f.Code] = f.Item
		counts[f.Item]++
	}
	return definitions, facets, counts
}
