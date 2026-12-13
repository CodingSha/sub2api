package zhiyongli

import (
	"fmt"
	"reflect"
	"sort"
	"strconv"
	"strings"
)

const scoringRiskReviewPolicy = "zhiyongli-scoring-risk-review-20261209.1"

type reviewedObservationPolicy struct {
	Policy string   `json:"policy_id"`
	Total  int      `json:"total_observations"`
	Count  int      `json:"reviewed_observations"`
	IDs    []string `json:"selected_target_ids"`
	Note   string   `json:"limitation"`
}

func reviewedFocusedScope(version string) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261209" || parts[0] == "20261209" && revision >= 95)
}

func reviewedTaskContextReuse(version string) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261209" || parts[0] == "20261209" && revision >= 98)
}

func reviewedTaskToolPhases(version string) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261210" || parts[0] == "20261210" && revision >= 105)
}

func reviewedTaskGoalReferences(version string) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261209" || parts[0] == "20261209" && revision >= 99)
}

// 仍验证全部初评判据，只将明确风险与各状态代表纳入第二轮；不宣称未选项目已复核。
func reviewedRiskScope(b reviewedEvidence, targets map[string]reviewedTarget) error {
	rows := []*reviewedObservation{}
	for _, target := range targets {
		if target.kind == "observation" {
			rows = append(rows, target.row)
		}
	}
	sort.Slice(rows, func(i, j int) bool {
		if rows[i].Task != rows[j].Task {
			return rows[i].Task < rows[j].Task
		}
		return rows[i].Facet < rows[j].Facet
	})
	selected, represented := map[string]bool{}, map[string]bool{}
	for _, row := range rows {
		key := row.Task + "\x00" + row.Facet[:1] + "\x00" + row.State
		critical := candidateMember(row.Facet, "P22", "E12", "E13", "E21", "E22", "E23")
		extreme := row.State == "scored" && row.Level != nil && candidateMember(fmt.Sprint(*row.Level), "0", "1", "4")
		if critical || extreme || !represented[key] {
			selected["observation:"+row.Facet[:2]+":"+row.Task+":"+row.Facet] = true
		}
		represented[key] = true
	}
	ids := []string{}
	for id := range selected {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	policy := b.Report.Sampling.Observations
	if policy == nil || policy.Policy != scoringRiskReviewPolicy || policy.Total != len(rows) || policy.Count != len(ids) ||
		!reflect.DeepEqual(policy.IDs, ids) || strings.TrimSpace(policy.Note) == "" {
		return invalid("风险复核范围与全部原判据不符，不能跳过必要目标或冒充全覆盖")
	}
	for id, target := range targets {
		if target.kind == "observation" && !selected[id] {
			delete(targets, id)
		}
	}
	return nil
}
