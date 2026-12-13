package zhiyongli

import (
	"fmt"
	"reflect"
	"sort"
	"strconv"
	"strings"
)

func reviewedItemSelectionRequired(version string) bool {
	return reviewedSelectionRevision(version, 108)
}

func reviewedSelectionRevision(version string, minimum int) bool {
	parts := strings.Split(strings.TrimPrefix(version, "zhiyongli-evidence-candidate-"), ".")
	if len(parts) != 2 {
		return false
	}
	revision, err := strconv.Atoi(parts[1])
	return err == nil && (parts[0] > "20261210" || parts[0] == "20261210" && revision >= minimum)
}

// 来源关联只证明精确共享的本人输入；语义选择仍由模型声明并独立复核。
func reviewedSourceCandidateBindings(b reviewedEvidence, tasks map[string]reviewedTask, aliases map[string]string) error {
	if !reviewedSelectionRevision(b.CandidateVersion, 110) {
		return nil
	}
	occurrences := map[string]map[string]bool{}
	all := map[string]bool{}
	for group, source := range b.Inventory.Groups {
		disposition := b.Dispositions[group]
		for _, alias := range source.Occurrences {
			all[alias] = true
		}
		if disposition.Disposition != "task" {
			continue
		}
		if disposition.Task == "" {
			return invalid("来源候选编号缺失")
		}
		if occurrences[disposition.Task] == nil {
			occurrences[disposition.Task] = map[string]bool{}
		}
		for _, alias := range source.Occurrences {
			occurrences[disposition.Task][alias] = true
		}
	}
	list := func(values map[string]bool) []string {
		result := []string{}
		for value := range values {
			result = append(result, value)
		}
		sort.Strings(result)
		return result
	}
	bindings := map[string]map[string][]string{}
	personBindings := map[string][]string{}
	linked := map[string]bool{}
	for _, declaration := range b.Selection.Tasks {
		task, exists := tasks[declaration.Task]
		if !exists || bindings[declaration.Task] != nil || declaration.Candidates == nil ||
			!candidateText(declaration.Scene, 150) || !candidateText(declaration.Reason, 700) ||
			declaration.Selected && len(declaration.Candidates) == 0 {
			return invalid("来源关联任务缺失、重复或未解释")
		}
		used, stages := map[string]bool{}, map[string]bool{}
		for _, fact := range task.Process {
			stages[fact.Stage] = true
			if fact.Subject != "person_instruction" {
				continue
			}
			for _, raw := range fact.Refs {
				ref, err := reviewedRef(raw)
				if err != nil || aliases[fmt.Sprint(ref["event_id"])] == "" {
					return invalid("来源关联事实引用无效")
				}
				alias := aliases[fmt.Sprint(ref["event_id"])]
				if all[alias] {
					used[alias] = true
				}
			}
		}
		if !reflect.DeepEqual(declaration.Stages, list(stages)) {
			return invalid("来源关联阶段与已存事实不一致")
		}
		personBindings[declaration.Task] = list(used)
		bindings[declaration.Task] = map[string][]string{}
		for _, candidate := range declaration.Candidates {
			if bindings[declaration.Task][candidate] != nil || occurrences[candidate] == nil {
				return invalid("来源候选未知或重复")
			}
			shared := map[string]bool{}
			for alias := range used {
				if occurrences[candidate][alias] {
					shared[alias] = true
				}
			}
			if len(shared) == 0 {
				return invalid("来源关联没有精确共享的已核本人输入")
			}
			bindings[declaration.Task][candidate] = list(shared)
			linked[candidate] = true
		}
	}
	if len(bindings) != len(tasks) || !reflect.DeepEqual(bindings, b.Selection.SourceBindings) ||
		!reflect.DeepEqual(personBindings, b.Selection.OccurrenceBindings) {
		return invalid("来源关联冻结值与原始事实不一致")
	}
	unselected := map[string]bool{}
	for _, row := range b.Selection.UnselectedCandidates {
		if len(row.Candidates) == 0 || !candidateText(row.Reason, 700) {
			return invalid("未取证候选缺少解释")
		}
		for _, candidate := range row.Candidates {
			if occurrences[candidate] == nil || linked[candidate] || unselected[candidate] {
				return invalid("未取证候选未知、重复或已关联")
			}
			unselected[candidate] = true
		}
	}
	if len(linked)+len(unselected) != len(occurrences) {
		return invalid("来源候选未逐一关联或解释未取证")
	}
	coverage := b.Report.Coverage.SourceCandidates
	if coverage == nil || coverage.Policy != "zhiyongli-source-candidate-links-20261210.1" || !candidateText(coverage.Limitation, 700) ||
		!reflect.DeepEqual(coverage.Bindings, bindings) || !reflect.DeepEqual(coverage.Tasks, b.Selection.Tasks) ||
		!reflect.DeepEqual(coverage.Unselected, b.Selection.UnselectedCandidates) {
		return invalid("报告未如实披露来源候选关联及未取证范围")
	}
	return nil
}

// 各子项独立声明取证任务；不改变三判据的条件、分数或未知状态。
func reviewedItemTaskSelection(b reviewedEvidence, selected map[string]bool) (map[string]map[string]bool, error) {
	result := map[string]map[string]bool{}
	count := 0
	for _, active := range selected {
		if active {
			count++
		}
	}
	if !reviewedItemSelectionRequired(b.CandidateVersion) || count == 0 && len(b.Selection.ItemChecks) == 0 {
		for _, code := range processCodes {
			result[code] = map[string]bool{}
			for id, active := range selected {
				if active {
					result[code][id] = true
				}
			}
		}
		return result, nil
	}
	seen := map[string]bool{}
	for _, check := range b.Selection.ItemChecks {
		if !candidateMember(check.Code, processCodes...) || result[check.Code] != nil || check.Tasks == nil ||
			!candidateText(check.Reason, 700) || (count > 0) != (len(check.Tasks) > 0) {
			return nil, invalid("子项取证范围缺失、重复或未解释")
		}
		result[check.Code] = map[string]bool{}
		for _, id := range check.Tasks {
			if !selected[id] || result[check.Code][id] {
				return nil, invalid("子项取证混入未选任务或重复任务")
			}
			result[check.Code][id], seen[id] = true, true
		}
	}
	if len(result) != len(processCodes) || len(seen) != count {
		return nil, invalid("八子项或已选任务被静默遗漏")
	}
	return result, nil
}
