package zhiyongli

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"time"
)

const PlanProcessReportVersion = "zhiyongli-plan-report-v1"

type reviewPlanNode struct {
	Criterion string            `json:"criterion"`
	Anchors   map[string]string `json:"anchors"`
	Code      string            `json:"code"`
	Name      string            `json:"name"`
	Dimension string            `json:"dimension"`
	Item      string            `json:"item"`
	Weight    string            `json:"weight"`
}
type reviewPlan struct {
	Review struct {
		MaxTasks int `json:"max_tasks_per_item"`
	} `json:"review"`
	Format     string           `json:"format_version"`
	ID         string           `json:"id"`
	Version    string           `json:"version"`
	Name       string           `json:"name"`
	Status     string           `json:"status"`
	Dimensions []reviewPlanNode `json:"dimensions"`
	Items      []reviewPlanNode `json:"items"`
	Facets     []reviewPlanNode `json:"facets"`
	Levels     []struct {
		ID    int    `json:"id"`
		Name  string `json:"name"`
		Score string `json:"score"`
	} `json:"levels"`
	Scoring struct {
		Algorithm string `json:"algorithm"`
		Task      string `json:"task_aggregation"`
		Facet     string `json:"facet_aggregation"`
		Dimension string `json:"dimension_aggregation"`
		Missing   string `json:"missing_dimensions"`
		Coverage  string `json:"minimum_coverage"`
		Critical  []int  `json:"critical_levels"`
		Weekly    string `json:"weekly"`
		Monthly   string `json:"monthly"`
		Ratings   []struct {
			Min   string `json:"min"`
			Label string `json:"label"`
		} `json:"ratings"`
	} `json:"scoring"`
	Decisions []struct {
		Status string `json:"status"`
	} `json:"decisions"`
}

func planJSONHash(raw []byte) (string, error) {
	var value any
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	if err := decoder.Decode(&value); err != nil {
		return "", err
	}
	canonical, err := canonicalProcessJSON(value)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(canonical)
	return hex.EncodeToString(sum[:]), nil
}

func registeredReviewPlan(rule string) (reviewPlan, string, error) {
	var plan reviewPlan
	root := os.Getenv("ZHIYONGLI_PLAN_REGISTRY")
	if root == "" || !strings.HasPrefix(rule, "plan:") {
		return plan, "", invalid("评审方案未登记")
	}
	encoded, _ := json.Marshal(rule)
	key, _ := planJSONHash(encoded)
	raw, err := os.ReadFile(filepath.Join(root, key+".json"))
	if err != nil {
		return plan, "", invalid("评审方案未登记")
	}
	if len(raw) > 2<<20 || json.Unmarshal(raw, &plan) != nil {
		return plan, "", invalid("登记方案无效")
	}
	if "plan:"+plan.ID+"@"+plan.Version != rule || plan.Status != "ready" || plan.Format != "zhiyongli-review-plan-v1" {
		return plan, "", invalid("登记方案身份不符")
	}
	for _, d := range plan.Decisions {
		if d.Status != "confirmed" {
			return plan, "", invalid("方案仍有作者待确认事项")
		}
	}
	if err = validatePlanNumbers(plan); err != nil {
		return plan, "", err
	}
	hash, err := planJSONHash(raw)
	return plan, hash, err
}

func (r *Result) validatePlanProcess(report map[string]json.RawMessage) error {
	var body planReport
	if json.Unmarshal(r.ProcessReport, &body) != nil {
		return invalid("方案报告类型无效")
	}
	plan, hash, err := registeredReviewPlan(body.Rule.ID)
	if err != nil {
		return err
	}
	got, err := planJSONHash(body.Rule.Plan)
	if err != nil || got != hash || body.Rule.SHA != hash || body.Scheme.SHA != hash || body.Scheme.ID != plan.ID || body.Scheme.Version != plan.Version || body.Scheme.Name != plan.Name {
		return invalid("报告方案与登记版本不符")
	}
	if err = validatePlanRule(report["rule"], body, plan); err != nil {
		return err
	}
	if err = r.validatePlanEnvelope(report, body); err != nil {
		return err
	}
	if err = validatePlanEvidence(body, plan); err != nil {
		return err
	}
	calculated, err := calculateReviewPlan(plan, body.Items, r.PeriodType == "month")
	if err != nil {
		return err
	}
	if err = validatePlanItemPresentation(plan, body.Items); err != nil {
		return err
	}
	return r.comparePlanCalculation(body, calculated, plan)
}

func (r *Result) validatePlanEnvelope(report map[string]json.RawMessage, b planReport) error {
	var model, version string
	if json.Unmarshal(report["model"], &model) != nil || model != "deepseek-v4.1-flash-local" || json.Unmarshal(report["version"], &version) != nil || version != PlanProcessReportVersion {
		return invalid("方案模型或报告版本不符")
	}
	user, err := strconv.ParseInt(b.Source.User, 10, 64)
	if err != nil || user <= 0 || strconv.FormatInt(user, 10) != b.Source.User {
		return invalid("方案来源账户无效")
	}
	if err := r.validatePlanPeriod(report); err != nil {
		return err
	}

	var summary string
	if json.Unmarshal(report["summary"], &summary) != nil || strings.TrimSpace(summary) == "" || len(summary) > 20000 {
		return invalid("方案缺少可读结论")
	}

	if b.Status != "validated" || b.Model.Effort != "high" || !b.Coverage.Complete || b.Source.Case != r.SourceDigest || !hashValid(b.Source.Candidate) || !hashValid(b.Source.Implementation) {
		return invalid("方案报告来源或执行状态不完整")
	}
	empty := b.Execution.Runtime == "source_empty" && b.Execution.Version == "1" && b.Execution.Requests == 0 && b.Coverage.Frozen == 0 && len(b.Tasks) == 0 && len(b.Citations) == 0
	modelExecution := b.Execution.Runtime == "pi" && b.Execution.Version == "1.6.1" && b.Execution.Requests >= 1 && b.Execution.Requests <= 100
	if !(empty || modelExecution) || !hashValid(b.Execution.Ledger) {
		return invalid("方案报告Pi执行证明不符")
	}
	if r.PolicyVersions.Scale != PlanProcessReportVersion || r.PolicyVersions.Rules != b.Rule.ID || r.PolicyVersions.Aggregation != b.Rule.ID {
		return invalid("方案外层版本不符")
	}
	if err := validateProcessWorktime(report["period"], r.PeriodStart, r.PeriodEnd); err != nil {
		return err
	}
	var value map[string]any
	decoder := json.NewDecoder(bytes.NewReader(r.ProcessReport))
	decoder.UseNumber()
	if err := decoder.Decode(&value); err != nil {
		return err
	}
	delete(value, "sha256")
	raw, err := canonicalProcessJSON(value)
	if err != nil {
		return err
	}
	sum := sha256.Sum256(raw)
	if hex.EncodeToString(sum[:]) != b.SHA {
		return invalid("方案报告正文摘要不符")
	}
	return nil
}

func (r *Result) validatePlanPeriod(report map[string]json.RawMessage) error {
	a, ea := date(r.PeriodStart)
	z, ez := date(r.PeriodEnd)
	if ea != nil || ez != nil || (r.PeriodType != "week" && r.PeriodType != "month") || r.PeriodType == "week" && (a.Weekday() != time.Monday || !z.Equal(a.AddDate(0, 0, 7))) || r.PeriodType == "month" && (a.Day() != 1 || !z.Equal(a.AddDate(0, 1, 0))) {
		return invalid("方案周期无效")
	}
	var period struct {
		Start string `json:"start"`
		End   string `json:"end"`
		Scope string `json:"scope_kind"`
		Basis string `json:"timestamp_basis"`
	}
	if json.Unmarshal(report["period"], &period) != nil || len(period.Start) < 10 || len(period.End) < 10 || period.Start[:10] != r.PeriodStart || period.End[:10] != r.PeriodEnd || period.Scope != "production_period" || period.Basis != "audit_capture" {
		return invalid("方案周期范围不符")
	}
	return nil
}

func (r *Result) comparePlanCalculation(b planReport, c planCalculation, p reviewPlan) error {
	if b.Calculation.Version != b.Rule.ID || !reflect.DeepEqual(b.Calculation.Missing, c.Missing) || b.Calculation.Covered != c.Covered.RatString() || b.Calculation.Status != c.Status || r.ScoreStatus != c.Status || !reflect.DeepEqual(b.Calculation.Exact, exact(c.Total)) || !reflect.DeepEqual(r.Exact, exact(c.Total)) || !reflect.DeepEqual(b.Calculation.Score, display(c.Total)) || !reflect.DeepEqual(r.Score, display(c.Total)) || !reflect.DeepEqual(r.Rating, c.Rating) || !reflect.DeepEqual(b.Calculation.Rating, c.Rating) {
		return invalid("方案总分未通过独立复算")
	}
	if len(b.Calculation.Dimensions) != len(p.Dimensions) || len(r.Dimensions) != len(p.Dimensions) || len(b.Items) != len(p.Items) || len(r.Items) != len(p.Items) {
		return invalid("方案层级不完整")
	}
	outer := map[string]Item{}
	for _, i := range r.Items {
		if _, ok := outer[i.Code]; ok {
			return invalid("分项重复")
		}
		outer[i.Code] = i
	}
	for _, i := range b.Items {
		n := c.Items[i.Code]
		o, ok := outer[i.Code]
		if !ok || !qualityNumber(i.Score, n) || !reflect.DeepEqual(i.Quality.Exact, exact(n)) || !reflect.DeepEqual(o.Exact, exact(n)) || !reflect.DeepEqual(o.Score, display(n)) || o.State != i.State || o.NecessaryGap != i.Gap {
			return invalid("方案分项未通过独立复算")
		}
	}
	for index, d := range p.Dimensions {
		n := c.Dimensions[d.Code]
		got := b.Calculation.Dimensions[index]
		out := r.Dimensions[index]
		if got.Count != c.DimensionCounts[d.Code] || got.Gap != c.DimensionGaps[d.Code] || got.Code != d.Code || out.Code != d.Code || out.Name != d.Name || b.Names[d.Code] != d.Name || !reflect.DeepEqual(got.Exact, exact(n)) || !reflect.DeepEqual(got.Score, display(n)) || !reflect.DeepEqual(out.Exact, exact(n)) || !reflect.DeepEqual(out.Score, display(n)) {
			return invalid("方案维度未通过独立复算")
		}
	}
	return nil
}

// 只有显式配置生效周才选择新方案；已排队作业继续使用原规则。
func planRuleForPeriod(start string) (string, error) {
	rule := os.Getenv("ZHIYONGLI_REVIEW_PLAN")
	if rule == "" {
		return QualityProcessRule, nil
	}
	effective := os.Getenv("ZHIYONGLI_PLAN_EFFECTIVE_WEEK")
	day, err := date(effective)
	if err != nil || day.Weekday() != 1 {
		return "", invalid("方案须配置周一起始的生效周")
	}
	if reviewedRuleID.MatchString(rule) {
		if _, err = registeredReviewedRule(rule); err != nil {
			return "", err
		}
	} else {
		if _, _, err = registeredReviewPlan(rule); err != nil {
			return "", err
		}
	}
	if start < effective {
		return QualityProcessRule, nil
	}
	return rule, nil
}

func formalProcessVersion(version string) bool {
	return version == FormalProcessReportVersion || version == PlanProcessReportVersion || version == ReviewedProcessReportVersion
}
