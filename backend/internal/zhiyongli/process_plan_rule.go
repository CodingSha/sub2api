package zhiyongli

import (
	"encoding/json"
	"math/big"
	"reflect"
	"strconv"
)

func validatePlanRule(raw json.RawMessage, b planReport, p reviewPlan) error {
	weights := map[string]string{}
	for _, d := range p.Dimensions {
		weights[d.Code] = d.Weight
	}
	items := []any{}
	facets := map[string]any{}
	for _, i := range p.Items {
		items = append(items, map[string]any{"item_code": i.Code, "dimension_code": i.Dimension, "name": i.Name, "criterion": i.Criterion})
	}
	for _, f := range p.Facets {
		facets[f.Code] = map[string]any{"item_code": f.Item, "name": f.Name, "criterion": f.Criterion, "anchors": f.Anchors}
	}
	var plan any
	json.Unmarshal(b.Rule.Plan, &plan)
	expected := map[string]any{"rule_id": b.Rule.ID, "sha256": b.Rule.SHA, "name": p.Name, "version": p.Version, "weights": weights, "items": items, "quality_facets": facets, "plan": plan}
	encoded, _ := json.Marshal(expected)
	var normalized, actual any
	json.Unmarshal(encoded, &normalized)
	json.Unmarshal(raw, &actual)
	if !reflect.DeepEqual(normalized, actual) {
		return invalid("方案报告展示规则与登记正文不符")
	}
	return nil
}
func validatePlanItemPresentation(p reviewPlan, items []planReportItem) error {
	levels := map[int]*big.Rat{}
	critical := map[int]bool{}
	for _, l := range p.Levels {
		levels[l.ID] = planRat(l.Score)
	}
	for _, id := range p.Scoring.Critical {
		critical[id] = true
	}
	for _, i := range items {
		definitions := map[string]reviewPlanNode{}
		for _, f := range p.Facets {
			if f.Item == i.Code {
				definitions[f.Code] = f
			}
		}
		if len(i.Quality.Facets) != len(definitions) || len(i.Quality.Levels) != len(levels) {
			return invalid("方案展示判据或等级不完整")
		}
		if !planLevelScaleMatches(p, i.Quality.Levels) {
			return invalid("方案等级刻度被改写")
		}

		seen := map[string]bool{}
		gaps := false
		hasScore := false
		for _, f := range i.Quality.Facets {
			definition, ok := definitions[f.Code]
			if !ok || seen[f.Code] || f.Name != definition.Name || f.Criterion != definition.Criterion {
				return invalid("方案判据说明不符")
			}
			seen[f.Code] = true
			gap, scored, err := validatePlanFacetPresentation(f.qualityFacet, i.Quality.Observations, levels, critical, p.Scoring.Task)
			if err != nil {
				return err
			}
			gaps = gaps || gap
			hasScore = hasScore || scored
		}
		state := "unobservable"
		if hasScore {
			state = "scored"
		}
		if i.State != state || i.Gap != gaps || !reflect.DeepEqual(i.Quality.Score, display(planItemValue(p, i))) {
			return invalid("方案子项展示状态不符")
		}
	}
	return nil
}
func planItemValue(p reviewPlan, i planReportItem) *big.Rat {
	result, err := calculateReviewPlan(p, []planReportItem{i}, false)
	if err != nil {
		return nil
	}
	return result.Items[i.Code]
}
func validatePlanFacetPresentation(f qualityFacet, observations []qualityObservation, levels map[int]*big.Rat, critical map[int]bool, method string) (bool, bool, error) {
	values := []planNumber{}
	eligible, missing, na := 0, 0, 0
	gap := false
	for _, o := range observations {
		if o.Facet != f.Code {
			continue
		}
		eligible++
		if o.State == "scored" {
			gap = gap || critical[*o.Level]
			values = append(values, planNumber{levels[*o.Level], big.NewRat(1, 1), critical[*o.Level]})
		} else if o.State == "unobservable" {
			missing++
		} else {
			na++
		}
	}
	n := planReduce(values, method)
	if !reflect.DeepEqual(f.Exact, exact(n)) || !reflect.DeepEqual(f.Score, display(n)) || f.Gap != gap || f.Eligible != eligible || f.Observed != len(values) || f.Unobservable != missing || f.NA != na || f.Minimum != nil || f.Maximum != nil {
		return false, false, invalid("方案判据统计未通过复算")
	}
	return gap, n != nil, nil
}

func planLevelScaleMatches(p reviewPlan, levels map[string]json.Number) bool {
	for _, l := range p.Levels {
		got, ok := new(big.Rat).SetString(string(levels[strconv.Itoa(l.ID)]))
		if !ok || got.Cmp(planRat(l.Score)) != 0 {
			return false
		}
	}
	return true
}
