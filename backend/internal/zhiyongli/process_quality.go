package zhiyongli

import (
	"bytes"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"math/big"
	"reflect"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

//go:embed process-rule-20261130.json
var qualityProcessRule []byte

type qualityObservation struct {
	Task           string   `json:"task_id"`
	Facet          string   `json:"facet_code"`
	State          string   `json:"state"`
	Level          *int     `json:"level"`
	Reason         string   `json:"reason"`
	Facts          []string `json:"fact_ids"`
	Contexts       []string `json:"context_fact_ids"`
	Refs           []string `json:"refs"`
	Cases          []string `json:"case_ids"`
	Evidence       string   `json:"evidence_state"`
	Score          *string  `json:"score"`
	LevelName      *string  `json:"level_name"`
	Responsibility *struct {
		Knowable, Controllable, Alternative, Impact string
		Refs                                        []string `json:"refs"`
	} `json:"responsibility"`
	Excellence *struct {
		Baseline     string   `json:"baseline"`
		BaselineRefs []string `json:"baseline_refs"`
		Improvement  string   `json:"improvement"`
		Why          string   `json:"why_exceptional"`
		Source       string   `json:"source_id"`
		Quote        string   `json:"quote"`
	} `json:"excellence"`
}

type qualityFacet struct {
	Code         string  `json:"code"`
	Exact        *string `json:"exact"`
	Score        *string `json:"score"`
	Observed     int     `json:"observed_tasks"`
	Eligible     int     `json:"eligible_tasks"`
	Unobservable int     `json:"unobservable_tasks"`
	NA           int     `json:"not_applicable_tasks"`
	Gap          bool    `json:"necessary_gap"`
	Minimum      *string `json:"minimum"`
	Maximum      *string `json:"maximum"`
}

type qualityItem struct {
	Code     string          `json:"item_code"`
	State    string          `json:"state"`
	Score    json.RawMessage `json:"score"`
	Gap      bool            `json:"necessary_gap"`
	Blocking bool            `json:"blocking"`
	Quality  struct {
		Version      string               `json:"version"`
		Exact        *string              `json:"exact"`
		Levels       map[string]int       `json:"level_scores"`
		Facets       []qualityFacet       `json:"facets"`
		Observations []qualityObservation `json:"observations"`
	} `json:"quality_score"`
	Cases []qualityCase `json:"efficiency_cases"`
}

type qualityFact struct {
	ID      string   `json:"id"`
	Subject string   `json:"subject"`
	Stage   string   `json:"evidence_stage"`
	Refs    []string `json:"refs"`
}

type qualityCitation struct {
	Quote   *string `json:"quote"`
	Kind    string  `json:"kind"`
	Role    string  `json:"protocol_role"`
	Context struct {
		Text  string `json:"text"`
		Start int    `json:"start"`
	} `json:"context"`
	Proof struct {
		Body  string `json:"body_sha256"`
		Start int    `json:"start"`
	} `json:"proof"`
}

// 历史合同缺陷恢复保留全部旧用量；正常作业仍最多100次。
type qualityContractRepair struct {
	Kind       string `json:"kind"`
	Case       string `json:"case_id"`
	Previous   int    `json:"previous_limit"`
	Used       int    `json:"used"`
	Additional int    `json:"additional_requests"`
	ParentRun  string `json:"parent_run_sha256"`
	Budget     string `json:"parent_budget_sha256"`
	Staged     string `json:"parent_staged_sha256"`
	Fixed      string `json:"fixed_file_sha256"`
	Reason     string `json:"reason"`
}

type qualityClosureReuse struct {
	Kind       string `json:"kind"`
	Source     string `json:"source_sha256"`
	ParentCase string `json:"parent_case_id"`
	Candidate  string `json:"parent_candidate_sha256"`
	Ledger     string `json:"parent_ledger_sha256"`
	Inherited  int    `json:"inherited_model_requests"`
	New        int    `json:"new_model_requests"`
}

func qualityRequestBudget(requests int, repair *qualityContractRepair, caseID string) bool {
	if repair == nil {
		return requests >= 1 && requests <= 100
	}
	return requests > 100 && requests <= 112 && repair.Kind == "saved_fact_quote_contract_20261130" &&
		repair.Case == caseID && repair.Previous == 100 && repair.Used == 100 && repair.Additional == 12 &&
		hashValid(repair.ParentRun) && hashValid(repair.Budget) && hashValid(repair.Staged) && hashValid(repair.Fixed) && strings.TrimSpace(repair.Reason) != ""
}

func qualityMean(values []*big.Rat, gap bool) *big.Rat {
	if len(values) == 0 {
		return nil
	}
	n := new(big.Rat).Set(values[0])
	for _, value := range values[1:] {
		if gap {
			if value.Cmp(n) < 0 {
				n.Set(value)
			}
		} else {
			n.Add(n, value)
		}
	}
	if !gap {
		n.Quo(n, big.NewRat(int64(len(values)), 1))
	}
	return n
}

func qualityNumber(raw json.RawMessage, n *big.Rat) bool {
	if n == nil {
		return string(raw) == "null"
	}
	if len(raw) == 0 || raw[0] == '"' {
		return false
	}
	actual, ok := new(big.Rat).SetString(string(raw))
	expected, _ := new(big.Rat).SetString(*display(n))
	return ok && actual.Cmp(expected) == 0
}

type qualityProcessBody struct {
	Status string `json:"status"`
	SHA    string `json:"sha256"`
	Model  struct {
		Effort string `json:"reasoning_effort"`
	} `json:"model_settings"`
	Coverage struct {
		Complete bool `json:"source_complete"`
		Frozen   *int `json:"frozen_records"`
	} `json:"coverage"`
	Source struct {
		UserID         string `json:"user_id"`
		Case           string `json:"case_id"`
		Candidate      string `json:"candidate_sha256"`
		Implementation string `json:"implementation_manifest_sha256"`
	} `json:"source"`
	Execution struct {
		Ledger   string                 `json:"ledger_sha256"`
		Runtime  string                 `json:"runtime"`
		Version  string                 `json:"runtime_version"`
		Requests int                    `json:"requests"`
		Repair   *qualityContractRepair `json:"contract_repair"`
	} `json:"execution_proof"`
	Closure *qualityClosureReuse `json:"closure_reuse"`
	Items   []qualityItem        `json:"items"`
	Tasks   []struct {
		ID      string        `json:"id"`
		Title   string        `json:"title"`
		Process []qualityFact `json:"process"`
	} `json:"tasks"`
	Citations   map[string]qualityCitation `json:"citations"`
	Calculation struct {
		Version    string  `json:"version"`
		Status     string  `json:"status"`
		Exact      *string `json:"exact"`
		Score      *string `json:"score"`
		Rating     *string `json:"rating"`
		Dimensions []struct {
			Code  string  `json:"code"`
			Exact *string `json:"exact"`
			Score *string `json:"score"`
			Count int     `json:"scored_items"`
			Gap   bool    `json:"necessary_gap"`
		} `json:"dimensions"`
	} `json:"calculation"`
}

func (r *Result) validateQualityProcess(report map[string]json.RawMessage) error {
	var body qualityProcessBody
	if json.Unmarshal(r.ProcessReport, &body) != nil {
		return invalid("质量报告字段类型无效")
	}
	if len(body.Tasks) > 0 {
		for _, item := range body.Items {
			if len(item.Quality.Observations) == 0 {
				return invalid("已有任务的质量子项不能使用空判据冒充缺证")
			}
		}
	}
	uid, e := strconv.ParseInt(body.Source.UserID, 10, 64)
	if e != nil || uid <= 0 || strconv.FormatInt(uid, 10) != body.Source.UserID || body.Source.Case != r.SourceDigest || !hashValid(body.Source.Candidate) || !hashValid(body.Source.Implementation) {
		return invalid("质量报告来源身份无效")
	}
	budgetCase := body.Source.Case
	if c := body.Closure; c != nil {
		if c.Kind != "identical_complete_period_source" || !hashValid(c.Source) || !hashValid(c.ParentCase) || c.Candidate != body.Source.Candidate || c.Ledger != body.Execution.Ledger || c.Inherited != body.Execution.Requests || c.New != 0 {
			return invalid("封口复用未保留原候选与模型账簿")
		}
		budgetCase = c.ParentCase
	}
	// 已成功冻结的零来源周期没有模型判断，不能为生成“无数据”说明而调用模型。
	emptySource := body.Execution.Runtime == "source_empty" && body.Execution.Version == "1" && body.Execution.Requests == 0 && body.Execution.Repair == nil && body.Closure == nil && body.Coverage.Frozen != nil && *body.Coverage.Frozen == 0 && len(body.Tasks) == 0 && len(body.Citations) == 0
	if emptySource {
		for _, item := range body.Items {
			if item.State != "unobservable" || len(item.Quality.Observations) != 0 || item.Gap || item.Blocking {
				return invalid("空来源报告不能含表现判断")
			}
		}
	}
	modelExecution := body.Execution.Runtime == "pi" && body.Execution.Version == "1.6.1" && qualityRequestBudget(body.Execution.Requests, body.Execution.Repair, budgetCase)
	if body.Status != "validated" || !body.Coverage.Complete || body.Model.Effort != "high" || !hashValid(body.Execution.Ledger) || !(emptySource || modelExecution) {
		return invalid("质量报告缺少正式执行证明")
	}
	if r.PolicyVersions.Rules != QualityProcessRule || r.PolicyVersions.Scale != FormalProcessReportVersion || body.Calculation.Version != QualityProcessRule {
		return invalid("质量报告规则版本不一致")
	}
	a, ea := date(r.PeriodStart)
	b, eb := date(r.PeriodEnd)
	if ea != nil || eb != nil || (r.PeriodType == "week" && (a.Weekday() != time.Monday || !b.Equal(a.AddDate(0, 0, 7)))) || (r.PeriodType == "month" && (a.Day() != 1 || !b.Equal(a.AddDate(0, 1, 0)))) {
		return invalid("质量报告周期无效")
	}
	var expectedRule, actualRule any
	if json.Unmarshal(qualityProcessRule, &expectedRule) != nil || json.Unmarshal(report["rule"], &actualRule) != nil || !reflect.DeepEqual(expectedRule, actualRule) {
		return invalid("质量报告规则正文未登记或被改写")
	}
	decoder := json.NewDecoder(bytes.NewReader(r.ProcessReport))
	decoder.UseNumber()
	var value map[string]any
	if decoder.Decode(&value) != nil {
		return invalid("质量报告JSON无效")
	}
	delete(value, "sha256")
	raw, err := canonicalProcessJSON(value)
	if err != nil {
		return err
	}
	sha := sha256.Sum256(raw)
	if hex.EncodeToString(sha[:]) != body.SHA {
		return invalid("质量报告正文摘要不符")
	}
	return r.validateQualityCalculation(body)
}

// 只复算证据与数值，不替代正式执行、规则登记及发布准入。
func (r *Result) validateQualityCalculation(body qualityProcessBody) error {
	if len(body.Items) != 8 || len(r.Items) != 8 {
		return invalid("质量报告必须有八个子项")
	}
	tasks := map[string]map[string]qualityFact{}

	for _, task := range body.Tasks {
		if _, ok := tasks[task.ID]; ok {
			return invalid("质量任务重复")
		}
		tasks[task.ID] = map[string]qualityFact{}
		for _, fact := range task.Process {
			if _, ok := tasks[task.ID][fact.ID]; ok {
				return invalid("质量事实重复")
			}
			tasks[task.ID][fact.ID] = fact
		}
	}
	outer := map[string]Item{}
	for _, item := range r.Items {
		if _, ok := outer[item.Code]; ok {
			return invalid("外层质量子项重复")
		}
		outer[item.Code] = item
	}
	validCodes := map[string]bool{}
	for _, code := range processCodes {
		validCodes[code] = true
	}
	levels := map[string]int{"0": 0, "1": 40, "2": 70, "3": 85, "4": 100}
	var labels struct {
		Anchors map[string]string `json:"anchors"`
	}
	if json.Unmarshal(qualityProcessRule, &labels) != nil {
		return invalid("质量等级名称未登记")
	}
	itemNumbers := map[string]*big.Rat{}
	itemGaps := map[string]bool{}
	seen := map[string]bool{}
	// 改善原句按任务、同源正文及Unicode位置去重，可跨子项拒绝重复最高等级。
	type span struct{ start, end int }
	gains := map[string][]span{}
	for _, item := range body.Items {
		if _, ok := outer[item.Code]; !ok || !validCodes[item.Code] || seen[item.Code] || item.Blocking || item.Quality.Version != QualityProcessRule || !reflect.DeepEqual(item.Quality.Levels, levels) {
			return invalid("质量子项编号、状态或刻度无效")
		}
		seen[item.Code] = true
		allowed := map[string]bool{item.Code + "1": true, item.Code + "2": true, item.Code + "3": true}
		facetValues := map[string][]*big.Rat{}
		facetRows := map[string]int{}
		facetMissing := map[string]int{}
		facetNA := map[string]int{}
		facetGaps := map[string]bool{}
		keys := map[string]bool{}
		rowTasks := map[string]int{}
		appliedCases, flowCases, err := validateQualityCases(item.Cases, tasks, body.Citations)
		if err != nil {
			return err
		}
		for _, ob := range item.Quality.Observations {
			facts, ok := tasks[ob.Task]
			identity := ob.Task + "\x00" + ob.Facet
			if !ok || !allowed[ob.Facet] || keys[identity] {
				return invalid("任务判据重复或不属于当前子项")
			}
			keys[identity] = true
			rowTasks[ob.Task]++
			facetRows[ob.Facet]++
			expectedRefs := map[string]bool{}
			for _, id := range append(append([]string{}, ob.Facts...), ob.Contexts...) {
				for _, ref := range facts[id].Refs {
					expectedRefs[ref] = true
				}
			}
			actualRefs := map[string]bool{}
			for _, ref := range ob.Refs {
				actualRefs[ref] = true
				if _, ok := body.Citations[ref]; !ok {
					return invalid("质量观察引用不存在")
				}
			}
			for _, id := range append(append([]string{}, ob.Facts...), ob.Contexts...) {
				if _, ok := facts[id]; !ok {
					return invalid("质量观察事实不属于本任务")
				}
			}
			if !reflect.DeepEqual(expectedRefs, actualRefs) {
				return invalid("质量观察引用与已保存事实不一致")
			}
			if ob.State != "scored" {
				if ob.Level != nil || ob.Score != nil || ob.LevelName != nil || ob.Responsibility != nil || ob.Excellence != nil {
					return invalid("未评判据不能补等级或改善")
				}
				if ob.State == "unobservable" {
					facetMissing[ob.Facet]++
				} else if ob.State == "not_applicable" {
					facetNA[ob.Facet]++
				} else {
					return invalid("任务判据状态无效")
				}
				continue
			}
			if ob.Level == nil || *ob.Level < 0 || *ob.Level > 4 || len(ob.Facts) == 0 || len(ob.Refs) == 0 || (ob.Evidence != "sufficient" && ob.Evidence != "partial") || strings.TrimSpace(ob.Reason) == "" {
				return invalid("评分判据缺少有效等级或本人依据")
			}
			key := strconv.Itoa(*ob.Level)
			if !reflect.DeepEqual(ob.Score, display(big.NewRat(int64(levels[key]), 1))) || ob.LevelName == nil || *ob.LevelName != labels.Anchors[key] {
				return invalid("任务判据展示分数或等级名称不符")
			}
			for _, id := range ob.Facts {
				f := facts[id]
				if (f.Subject != "person_instruction" && f.Subject != "submitted_material") || !qualityStageAllowed(item.Code, f.Stage) {
					return invalid("AI或工具活动不能直接作为本人评分依据")
				}
			}
			if strings.HasPrefix(item.Code, "E") {
				valid := false
				for _, id := range ob.Cases {
					valid = valid || (appliedCases[id] == ob.Task && (item.Code != "E2" || flowCases[id]))
				}
				if !valid {
					return invalid("E评分缺少实际能力应用或流程案例")
				}
			}
			if *ob.Level <= 1 {
				p := ob.Responsibility
				if p == nil || p.Knowable == "" || p.Controllable == "" || p.Alternative == "" || p.Impact == "" || len(p.Refs) == 0 || !qualityRefsInFacts(p.Refs, facts, ob.Facts) {
					return invalid("低档缺少不足归责证明")
				}
				facetGaps[ob.Facet] = true
			} else if ob.Responsibility != nil {
				return invalid("正证不能携带不足归责")
			}
			if *ob.Level == 4 {
				g := ob.Excellence
				if g == nil || g.Baseline == "" || g.Improvement == "" || g.Why == "" || len(g.BaselineRefs) == 0 {
					return invalid("最高等级缺少突出改善证明")
				}
				citation, ok := body.Citations[g.Source]
				if !ok || !qualityRefsInFacts([]string{g.Source}, facts, nil) || !qualityRefsInFacts(g.BaselineRefs, facts, nil) || !hashValid(citation.Proof.Body) || citation.Quote == nil || utf8.RuneCountInString(g.Quote) < 8 || utf8.RuneCountInString(g.Quote) > 300 || strings.Count(*citation.Quote, g.Quote) != 1 {
					return invalid("突出改善原句无法核对")
				}
				for _, id := range g.BaselineRefs {
					if _, ok := body.Citations[id]; !ok {
						return invalid("突出改善基线引用无效")
					}
				}
				start := citation.Proof.Start + utf8.RuneCountInString((*citation.Quote)[:strings.Index(*citation.Quote, g.Quote)])
				end := start + utf8.RuneCountInString(g.Quote)
				key := ob.Task + ":" + citation.Proof.Body
				for _, old := range gains[key] {
					if start < old.end && old.start < end {
						return invalid("同一改善不能重复支撑最高等级")
					}
				}
				gains[key] = append(gains[key], span{start, end})
			} else if ob.Excellence != nil {
				return invalid("普通等级不能携带突出改善证明")
			}
			points := []int64{0, 40, 70, 85, 100}
			facetValues[ob.Facet] = append(facetValues[ob.Facet], big.NewRat(points[*ob.Level], 1))
		}
		for _, count := range rowTasks {
			if count != 3 {
				return invalid("同一任务三个质量判据须全部处置")
			}
		}
		if len(item.Quality.Facets) != 3 {
			return invalid("每个质量子项须包含三个判据")
		}
		values := []*big.Rat{}
		gap := false
		facetSeen := map[string]bool{}
		for _, f := range item.Quality.Facets {
			if !allowed[f.Code] || facetSeen[f.Code] {
				return invalid("质量判据缺失或重复")
			}
			facetSeen[f.Code] = true
			n := qualityMean(facetValues[f.Code], facetGaps[f.Code])
			var minimum, maximum *big.Rat
			for _, v := range facetValues[f.Code] {
				if minimum == nil || v.Cmp(minimum) < 0 {
					minimum = v
				}
				if maximum == nil || v.Cmp(maximum) > 0 {
					maximum = v
				}
			}
			if !reflect.DeepEqual(f.Minimum, display(minimum)) || !reflect.DeepEqual(f.Maximum, display(maximum)) {
				return invalid("质量判据表现范围不符")
			}
			if !reflect.DeepEqual(f.Exact, exact(n)) || !reflect.DeepEqual(f.Score, display(n)) || f.Observed != len(facetValues[f.Code]) || f.Eligible != facetRows[f.Code] || f.Unobservable != facetMissing[f.Code] || f.NA != facetNA[f.Code] || f.Gap != facetGaps[f.Code] {
				return invalid("质量判据未通过独立复算")
			}
			if n != nil {
				values = append(values, n)
			}
			gap = gap || f.Gap
		}
		n := qualityMean(values, gap)
		o := outer[item.Code]
		state := "unobservable"
		if n != nil {
			state = "scored"
		}
		if item.State != state || !qualityNumber(item.Score, n) || item.Gap != gap || !reflect.DeepEqual(item.Quality.Exact, exact(n)) || o.State != state || o.NecessaryGap != gap || !reflect.DeepEqual(o.Exact, exact(n)) || !reflect.DeepEqual(o.Score, display(n)) {
			return invalid("质量子项未通过独立复算")
		}
		itemNumbers[item.Code] = n
		itemGaps[item.Code] = gap
	}
	if len(body.Calculation.Dimensions) != 4 || len(r.Dimensions) != 4 {
		return invalid("质量报告四维缺失")
	}
	outerDims := map[string]Dimension{}
	for _, d := range r.Dimensions {
		if _, ok := outerDims[d.Code]; ok {
			return invalid("外层四维重复")
		}
		outerDims[d.Code] = d
	}
	weights := map[string]int64{"P": 25, "M": 30, "J": 20, "E": 25}
	dimSeen := map[string]bool{}
	total := new(big.Rat)
	complete := true
	for _, d := range body.Calculation.Dimensions {
		if _, ok := weights[d.Code]; !ok || dimSeen[d.Code] {
			return invalid("质量维度无效或重复")
		}
		dimSeen[d.Code] = true
		values := []*big.Rat{}
		gap := false
		for code, n := range itemNumbers {
			if strings.HasPrefix(code, d.Code) && n != nil {
				values = append(values, n)
				gap = gap || itemGaps[code]
			}
		}
		n := qualityMean(values, gap)
		o, ok := outerDims[d.Code]
		if !ok || !reflect.DeepEqual(d.Exact, exact(n)) || !reflect.DeepEqual(d.Score, display(n)) || d.Count != len(values) || d.Gap != gap || !reflect.DeepEqual(o.Exact, exact(n)) || !reflect.DeepEqual(o.Score, display(n)) {
			return invalid("质量维度未通过独立复算")
		}
		if n == nil {
			complete = false
		} else {
			total.Add(total, new(big.Rat).Mul(n, big.NewRat(weights[d.Code], 100)))
		}
	}
	status := "scored"
	if !complete {
		total = nil
		status = "observation_only"
	}
	var rating *string
	if r.PeriodType == "month" {
		rating = level(total)
	}
	c := body.Calculation
	if c.Status != status || r.ScoreStatus != status || !reflect.DeepEqual(c.Exact, exact(total)) || !reflect.DeepEqual(r.Exact, exact(total)) || !reflect.DeepEqual(c.Score, display(total)) || !reflect.DeepEqual(r.Score, display(total)) || !reflect.DeepEqual(c.Rating, rating) || !reflect.DeepEqual(r.Rating, rating) {
		return invalid("质量总分或评级未通过独立复算")
	}
	return nil
}
