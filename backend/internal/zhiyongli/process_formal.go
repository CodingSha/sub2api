package zhiyongli

import (
	"bytes"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math/big"
	"reflect"
	"sort"
	"strconv"
	"time"
)

const FormalProcessReportVersion = "zhiyongli-process-report-20261129.3"
const FormalProcessRule = "pmje8-quality-aspects-20261129.1"
const QualityProcessRule = "pmje24-task-quality-20261130.1"

func IsProcessRule(rule string) bool {
	if rule == FormalProcessRule || rule == QualityProcessRule {
		return true
	}
	if reviewedRuleID.MatchString(rule) {
		_, err := registeredReviewedRule(rule)
		return err == nil
	}
	_, _, err := registeredReviewPlan(rule)
	return err == nil
}

//go:embed process-rule-20261129.json
var formalProcessRule []byte

var processCodes = []string{"P1", "P2", "M1", "M2", "J1", "J2", "E1", "E2"}

// canonicalProcessJSON与Python的sort_keys/ensure_ascii=False保持相同编码。
// 不使用float64解码，以免原始位置、整数或精确值被改写。
func canonicalProcessJSON(v any) ([]byte, error) {
	var out bytes.Buffer
	var encode func(any) error
	quote := func(s string) {
		out.WriteByte('"')
		for _, c := range s {
			switch c {
			case '"', '\\':
				out.WriteByte('\\')
				out.WriteRune(c)
			case '\b':
				out.WriteString(`\b`)
			case '\f':
				out.WriteString(`\f`)
			case '\n':
				out.WriteString(`\n`)
			case '\r':
				out.WriteString(`\r`)
			case '\t':
				out.WriteString(`\t`)
			default:
				if c < 32 {
					fmt.Fprintf(&out, `\u%04x`, c)
				} else {
					out.WriteRune(c)
				}
			}
		}
		out.WriteByte('"')
	}
	encode = func(v any) error {
		switch x := v.(type) {
		case nil:
			out.WriteString("null")
		case bool:
			if x {
				out.WriteString("true")
			} else {
				out.WriteString("false")
			}
		case string:
			quote(x)
		case json.Number:
			out.WriteString(x.String())
		case []any:
			out.WriteByte('[')
			for i, row := range x {
				if i > 0 {
					out.WriteByte(',')
				}
				if err := encode(row); err != nil {
					return err
				}
			}
			out.WriteByte(']')
		case map[string]any:
			keys := make([]string, 0, len(x))
			for key := range x {
				keys = append(keys, key)
			}
			sort.Strings(keys)
			out.WriteByte('{')
			for i, key := range keys {
				if i > 0 {
					out.WriteByte(',')
				}
				quote(key)
				out.WriteByte(':')
				if err := encode(x[key]); err != nil {
					return err
				}
			}
			out.WriteByte('}')
		default:
			return invalid("正式报告包含不能规范编码的值")
		}
		return nil
	}
	if err := encode(v); err != nil {
		return nil, err
	}
	return out.Bytes(), nil
}

func (r *Result) validateFormalProcess(report map[string]json.RawMessage) error {
	if err := validateProcessWorktime(report["period"], r.PeriodStart, r.PeriodEnd); err != nil {
		return err
	}
	var selected struct {
		ID string `json:"rule_id"`
	}
	if json.Unmarshal(report["rule"], &selected) == nil && selected.ID == QualityProcessRule {
		return r.validateQualityProcess(report)
	}
	var body struct {
		Status        string `json:"status"`
		SHA           string `json:"sha256"`
		ModelSettings struct {
			Reasoning string `json:"reasoning_effort"`
		} `json:"model_settings"`
		Rule struct {
			ID string `json:"rule_id"`
		} `json:"rule"`
		Coverage struct {
			Complete bool `json:"source_complete"`
		} `json:"coverage"`
		Source struct {
			UserID         string `json:"user_id"`
			Case           string `json:"case_id"`
			Candidate      string `json:"candidate_sha256"`
			Implementation string `json:"implementation_manifest_sha256"`
		} `json:"source"`
		Execution struct {
			Ledger   string `json:"ledger_sha256"`
			Runtime  string `json:"runtime"`
			Version  string `json:"runtime_version"`
			Requests int    `json:"requests"`
		} `json:"execution_proof"`
		Items []struct {
			Code     string `json:"item_code"`
			State    string `json:"state"`
			Score    *int   `json:"score"`
			Gap      bool   `json:"necessary_gap"`
			Blocking bool   `json:"blocking"`
		} `json:"items"`
		Calculation struct {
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
	if err := json.Unmarshal(r.ProcessReport, &body); err != nil {
		return invalid("正式报告字段类型无效")
	}
	if body.Status != "validated" || body.ModelSettings.Reasoning != "high" || body.Rule.ID != FormalProcessRule || !body.Coverage.Complete {
		return invalid("正式报告缺少已登记规则、high设置或完整来源证明")
	}
	userID, err := strconv.ParseInt(body.Source.UserID, 10, 64)
	if err != nil || userID <= 0 || strconv.FormatInt(userID, 10) != body.Source.UserID {
		return invalid("正式报告缺少明确来源人员")
	}
	if !hashValid(body.Execution.Ledger) || body.Execution.Runtime != "pi" || body.Execution.Version != "1.6.1" || body.Execution.Requests < 1 || body.Execution.Requests > 100 {
		return invalid("正式报告缺少完整Pi执行证明")
	}
	a, err := date(r.PeriodStart)
	if err != nil {
		return err
	}
	b, err := date(r.PeriodEnd)
	if err != nil {
		return err
	}
	if r.PeriodType == "week" && (a.Weekday() != time.Monday || !b.Equal(a.AddDate(0, 0, 7))) || r.PeriodType == "month" && (a.Day() != 1 || !b.Equal(a.AddDate(0, 1, 0))) {
		return invalid("正式报告必须为完整自然周或自然月")
	}
	if body.Source.Case != r.SourceDigest || !hashValid(body.Source.Candidate) || !hashValid(body.Source.Implementation) {
		return invalid("正式报告来源与结果包不一致")
	}
	var expectedRule, actualRule any
	if json.Unmarshal(formalProcessRule, &expectedRule) != nil || json.Unmarshal(report["rule"], &actualRule) != nil || !reflect.DeepEqual(expectedRule, actualRule) {
		return invalid("正式报告规则正文未登记或被改写")
	}
	if r.PolicyVersions.Scale != FormalProcessReportVersion || r.PolicyVersions.Rules != FormalProcessRule {
		return invalid("正式报告外层规则版本不符")
	}
	decoder := json.NewDecoder(bytes.NewReader(r.ProcessReport))
	decoder.UseNumber()
	var value map[string]any
	if err := decoder.Decode(&value); err != nil {
		return err
	}
	delete(value, "sha256")
	raw, err := canonicalProcessJSON(value)
	if err != nil {
		return err
	}
	if credentialPattern.Match(raw) {
		return invalid("正式报告含未脱敏凭证")
	}
	hash := sha256.Sum256(raw)
	if hex.EncodeToString(hash[:]) != body.SHA {
		return invalid("正式报告正文摘要不符")
	}
	if len(body.Items) != len(processCodes) || len(r.Items) != len(processCodes) {
		return invalid("正式报告必须包含八个登记子项")
	}
	numbers := map[string][]*big.Rat{}
	gaps := map[string][]*big.Rat{}
	seen := map[string]bool{}
	outer := map[string]Item{}
	for _, item := range r.Items {
		if _, ok := outer[item.Code]; ok {
			return invalid("外层分项重复")
		}
		outer[item.Code] = item
	}
	for _, item := range body.Items {
		allowed := false
		for _, code := range processCodes {
			allowed = allowed || code == item.Code
		}
		if !allowed || seen[item.Code] || item.Blocking {
			return invalid("正式分项缺失、重复或仍有执行阻断")
		}
		seen[item.Code] = true
		var n *big.Rat
		if item.State == "scored" {
			if item.Score == nil {
				return invalid("评分项缺少档位")
			}
			band := false
			for _, score := range []int{0, 20, 40, 60, 70, 80, 90, 100} {
				band = band || *item.Score == score
			}
			if !band || item.Gap != (*item.Score <= 40) {
				return invalid("档位或必要缺口标记无效")
			}
			n = big.NewRat(int64(*item.Score), 1)
			dim := item.Code[:1]
			numbers[dim] = append(numbers[dim], n)
			if item.Gap {
				gaps[dim] = append(gaps[dim], n)
			}
		} else {
			if item.State != "unobservable" && item.State != "unattributed" && item.State != "no_opportunity" && item.State != "linked" {
				return invalid("正式分项仍未完成")
			}
			if item.Score != nil || item.Gap {
				return invalid("未评项不能补零或携带缺口分")
			}
		}
		got, ok := outer[item.Code]
		if !ok || got.State != item.State || got.NecessaryGap != item.Gap || !reflect.DeepEqual(got.Exact, exact(n)) || !reflect.DeepEqual(got.Score, exact(n)) {
			return invalid("内外分项状态或数值不一致")
		}
	}
	dimensions := map[string]*big.Rat{}
	for _, code := range []string{"P", "M", "J", "E"} {
		if len(gaps[code]) > 0 {
			minimum := gaps[code][0]
			for _, n := range gaps[code] {
				if n.Cmp(minimum) < 0 {
					minimum = n
				}
			}
			dimensions[code] = new(big.Rat).Set(minimum)
		} else if len(numbers[code]) > 0 {
			n := new(big.Rat)
			for _, score := range numbers[code] {
				n.Add(n, score)
			}
			dimensions[code] = n.Quo(n, big.NewRat(int64(len(numbers[code])), 1))
		}
	}
	if len(body.Calculation.Dimensions) != 4 || len(r.Dimensions) != 4 {
		return invalid("四维结果缺失")
	}
	outerDims := map[string]Dimension{}
	for _, d := range r.Dimensions {
		if _, ok := outerDims[d.Code]; ok {
			return invalid("外层维度重复")
		}
		outerDims[d.Code] = d
	}
	dimSeen := map[string]bool{}
	for _, d := range body.Calculation.Dimensions {
		if _, ok := weights[d.Code]; !ok || dimSeen[d.Code] {
			return invalid("维度无效或重复")
		}
		dimSeen[d.Code] = true
		n := dimensions[d.Code]
		o, ok := outerDims[d.Code]
		if !ok || !reflect.DeepEqual(d.Exact, exact(n)) || !reflect.DeepEqual(d.Score, display(n)) || d.Count != len(numbers[d.Code]) || d.Gap != (len(gaps[d.Code]) > 0) || !reflect.DeepEqual(o.Exact, exact(n)) || !reflect.DeepEqual(o.Score, display(n)) {
			return invalid("维度未通过独立复算")
		}
	}
	status := "observation_only"
	var total *big.Rat
	if len(dimensions) == 4 {
		status = "scored"
		total = new(big.Rat)
		for code, n := range dimensions {
			total.Add(total, new(big.Rat).Mul(n, big.NewRat(weights[code], 100)))
		}
	}
	var rating *string
	if r.PeriodType == "month" {
		rating = level(total)
	}
	c := body.Calculation
	if c.Status != status || r.ScoreStatus != status || !reflect.DeepEqual(c.Exact, exact(total)) || !reflect.DeepEqual(r.Exact, exact(total)) || !reflect.DeepEqual(c.Score, display(total)) || !reflect.DeepEqual(r.Score, display(total)) || !reflect.DeepEqual(c.Rating, rating) || !reflect.DeepEqual(r.Rating, rating) {
		return invalid("总分、资格或评级未通过独立复算")
	}
	return nil
}
