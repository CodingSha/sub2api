package zhiyongli

import (
	"math/big"
	"sort"
)

type planNumber struct {
	Value  *big.Rat
	Weight *big.Rat
	Gap    bool
}
type planCalculation struct {
	DimensionCounts map[string]int
	DimensionGaps   map[string]bool
	Covered         *big.Rat
	Missing         []string
	Total           *big.Rat
	Status          string
	Rating          *string
	Items           map[string]*big.Rat
	Dimensions      map[string]*big.Rat
}

func planRat(s string) *big.Rat {
	n, ok := new(big.Rat).SetString(s)
	if !ok {
		return nil
	}
	return n
}
func planReduce(values []planNumber, method string) *big.Rat {
	if len(values) == 0 {
		return nil
	}
	gap := false
	for _, v := range values {
		gap = gap || v.Gap
	}
	if method == "minimum" || gap {
		n := new(big.Rat).Set(values[0].Value)
		for _, v := range values[1:] {
			if v.Value.Cmp(n) < 0 {
				n.Set(v.Value)
			}
		}
		return n
	}
	if method == "median" {
		numbers := append([]planNumber(nil), values...)
		sort.Slice(numbers, func(i, j int) bool { return numbers[i].Value.Cmp(numbers[j].Value) < 0 })
		mid := len(numbers) / 2
		if len(numbers)%2 == 1 {
			return new(big.Rat).Set(numbers[mid].Value)
		}
		return new(big.Rat).Quo(new(big.Rat).Add(numbers[mid-1].Value, numbers[mid].Value), big.NewRat(2, 1))
	}
	numerator, denominator := new(big.Rat), new(big.Rat)
	for _, v := range values {
		w := big.NewRat(1, 1)
		if method == "weighted_mean" {
			w = v.Weight
		}
		numerator.Add(numerator, new(big.Rat).Mul(v.Value, w))
		denominator.Add(denominator, w)
	}
	return numerator.Quo(numerator, denominator)
}
func validatePlanNumbers(p reviewPlan) error {
	if p.Review.MaxTasks < 1 || p.Review.MaxTasks > 4 {
		return invalid("方案任务边界无效")
	}
	if len(p.Dimensions) < 1 || len(p.Dimensions) > 128 || len(p.Items) < 1 || len(p.Items) > 128 || len(p.Facets) < 1 || len(p.Facets) > 128 || len(p.Levels) < 2 || len(p.Levels) > 12 {
		return invalid("方案层级数量无效")
	}
	s := p.Scoring
	if s.Algorithm != "hierarchical-v1" || s.Weekly != "period_evidence" || s.Monthly != "period_evidence" || (s.Task != "mean" && s.Task != "median" && s.Task != "minimum") || (s.Facet != "weighted_mean" && s.Facet != "minimum") || (s.Dimension != "weighted_mean" && s.Dimension != "minimum") || (s.Missing != "require_all" && s.Missing != "covered_weight") {
		return invalid("方案算法未登记")
	}
	coverage := planRat(s.Coverage)
	if coverage == nil || coverage.Sign() <= 0 || coverage.Cmp(big.NewRat(1, 1)) > 0 {
		return invalid("方案覆盖门槛无效")
	}
	if err := validatePlanLayer(p.Dimensions, p.Items, true); err != nil {
		return err
	}
	if err := validatePlanLayer(p.Items, p.Facets, false); err != nil {
		return err
	}
	sum := new(big.Rat)
	for _, d := range p.Dimensions {
		w := planRat(d.Weight)
		if w == nil || w.Sign() <= 0 {
			return invalid("方案权重无效")
		}
		sum.Add(sum, w)
	}
	if sum.Cmp(big.NewRat(1, 1)) != 0 {
		return invalid("维度权重和不为1")
	}
	return validatePlanLevels(p)
}

func validatePlanLevels(p reviewPlan) error {
	previous := big.NewRat(-1, 1)
	ids := map[int]bool{}
	for _, l := range p.Levels {
		n := planRat(l.Score)
		if ids[l.ID] || n == nil || n.Cmp(previous) <= 0 || n.Cmp(big.NewRat(100, 1)) > 0 {
			return invalid("方案等级无效")
		}
		previous = n
		ids[l.ID] = true
	}
	for _, id := range p.Scoring.Critical {
		if !ids[id] {
			return invalid("必要缺口等级未知")
		}
	}
	previous = big.NewRat(101, 1)
	if len(p.Scoring.Ratings) == 0 {
		return invalid("评级缺失")
	}
	for _, b := range p.Scoring.Ratings {
		n := planRat(b.Min)
		if n == nil || n.Sign() < 0 || n.Cmp(previous) >= 0 || b.Label == "" {
			return invalid("评级区间无效")
		}
		previous = n
	}
	if previous.Sign() != 0 {
		return invalid("评级未覆盖0")
	}
	return nil
}
func validatePlanLayer(parents, children []reviewPlanNode, dimension bool) error {
	sums := map[string]*big.Rat{}
	for _, p := range parents {
		if p.Code == "" || sums[p.Code] != nil {
			return invalid("方案编号重复")
		}
		sums[p.Code] = new(big.Rat)
	}
	seen := map[string]bool{}
	for _, c := range children {
		key := c.Item
		if dimension {
			key = c.Dimension
		}
		w := planRat(c.Weight)
		if seen[c.Code] || sums[key] == nil || w == nil || w.Sign() <= 0 {
			return invalid("方案父级或权重无效")
		}
		seen[c.Code] = true
		sums[key].Add(sums[key], w)
	}
	for _, sum := range sums {
		if sum.Cmp(big.NewRat(1, 1)) != 0 {
			return invalid("方案同级权重和不为1")
		}
	}
	return nil
}
func calculateReviewPlan(p reviewPlan, items []planReportItem, month bool) (planCalculation, error) {
	result := planCalculation{Status: "observation_only", Items: map[string]*big.Rat{}, Dimensions: map[string]*big.Rat{}, DimensionCounts: map[string]int{}, DimensionGaps: map[string]bool{}, Missing: []string{}}
	levels := map[int]*big.Rat{}
	critical := map[int]bool{}
	for _, l := range p.Levels {
		levels[l.ID] = planRat(l.Score)
	}
	for _, l := range p.Scoring.Critical {
		critical[l] = true
	}
	grouped := map[string][]planNumber{}
	for _, i := range items {
		for _, o := range i.Quality.Observations {
			if o.State == "scored" {
				if o.Level == nil || levels[*o.Level] == nil {
					return result, invalid("方案判断等级未知")
				}
				grouped[o.Facet] = append(grouped[o.Facet], planNumber{levels[*o.Level], big.NewRat(1, 1), critical[*o.Level]})
			} else if o.Level != nil || (o.State != "unobservable" && o.State != "not_applicable") {
				return result, invalid("缺证或不适用不能补分")
			}
		}
	}
	byItem := planFacetValues(p, grouped)
	byDimension := map[string][]planNumber{}
	for _, i := range p.Items {
		values := byItem[i.Code]
		n := planReduce(values, p.Scoring.Facet)
		result.Items[i.Code] = n
		if n != nil {
			gap := false
			for _, v := range values {
				gap = gap || v.Gap
			}
			byDimension[i.Dimension] = append(byDimension[i.Dimension], planNumber{n, planRat(i.Weight), gap})
		}
	}
	return planTotal(p, byDimension, result, month), nil
}

func planTotal(p reviewPlan, byDimension map[string][]planNumber, result planCalculation, month bool) planCalculation {
	covered := []planNumber{}
	coverage := new(big.Rat)
	for _, d := range p.Dimensions {
		n := planReduce(byDimension[d.Code], p.Scoring.Dimension)
		result.Dimensions[d.Code] = n
		result.DimensionCounts[d.Code] = len(byDimension[d.Code])
		for _, item := range byDimension[d.Code] {
			result.DimensionGaps[d.Code] = result.DimensionGaps[d.Code] || item.Gap
		}
		if n == nil {
			result.Missing = append(result.Missing, d.Code)
		}
		if n != nil {
			w := planRat(d.Weight)
			coverage.Add(coverage, w)
			covered = append(covered, planNumber{n, w, false})
		}
	}
	result.Covered = coverage
	eligible := len(covered) == len(p.Dimensions)
	if p.Scoring.Missing == "covered_weight" {
		eligible = coverage.Cmp(planRat(p.Scoring.Coverage)) >= 0
	}
	if eligible {
		result.Total = planReduce(covered, "weighted_mean")
		result.Status = "scored"
	}
	if month && result.Total != nil {
		for _, b := range p.Scoring.Ratings {
			if result.Total.Cmp(planRat(b.Min)) >= 0 {
				label := b.Label
				result.Rating = &label
				break
			}
		}
	}
	return result
}

func planFacetValues(p reviewPlan, grouped map[string][]planNumber) map[string][]planNumber {
	byItem := map[string][]planNumber{}
	for _, f := range p.Facets {
		values := grouped[f.Code]
		n := planReduce(values, p.Scoring.Task)
		if n != nil {
			gap := false
			for _, v := range values {
				gap = gap || v.Gap
			}
			byItem[f.Item] = append(byItem[f.Item], planNumber{n, planRat(f.Weight), gap})
		}
	}
	return byItem
}
