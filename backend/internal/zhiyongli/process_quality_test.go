package zhiyongli

import (
	"bytes"
	"encoding/json"
	"os"
	"strconv"
	"strings"
	"testing"
)

func TestQualityContractRepairRetainsBoundedHistoricalUsage(t *testing.T) {
	r, body := qualityResult(t)
	proof := body["execution_proof"].(map[string]any)
	proof["requests"] = json.Number("101")
	sealFormal(t, &r, body)
	if r.Validate() == nil {
		t.Fatal("没有缺陷恢复证明不能突破100次")
	}
	caseID := body["source"].(map[string]any)["case_id"]
	repair := map[string]any{"kind": "saved_fact_quote_contract_20261130", "case_id": caseID,
		"previous_limit": json.Number("100"), "used": json.Number("100"), "additional_requests": json.Number("12"), "reason": "修复已保存事实短引文误拒",
		"parent_run_sha256": strings.Repeat("a", 64), "parent_budget_sha256": strings.Repeat("b", 64),
		"parent_staged_sha256": strings.Repeat("c", 64), "fixed_file_sha256": strings.Repeat("d", 64)}
	proof["contract_repair"] = repair
	sealFormal(t, &r, body)
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	for _, n := range []int{100, 113} {
		proof["requests"] = json.Number(strconv.Itoa(n))
		sealFormal(t, &r, body)
		if r.Validate() == nil {
			t.Fatalf("无效缺陷恢复用量%d被接受", n)
		}
	}
	proof["requests"] = json.Number("101")
	repair["case_id"] = strings.Repeat("e", 64)
	sealFormal(t, &r, body)
	if r.Validate() == nil {
		t.Fatal("不能跨周期借用缺陷恢复证明")
	}
}

func TestQualityExistingTasksCannotOmitAllItemObservations(t *testing.T) {
	r, body := qualityResult(t)
	body["items"].([]any)[6].(map[string]any)["quality_score"].(map[string]any)["observations"] = []any{}
	sealFormal(t, &r, body)
	if err := r.Validate(); err == nil || !strings.Contains(err.Error(), "空判据") {
		t.Fatalf("已有任务不能用空判据作为缺证：%v", err)
	}
}

func TestQualityClosureRetainsOriginalCandidateAndLedger(t *testing.T) {
	r, b := qualityResult(t)
	source := b["source"].(map[string]any)
	proof := b["execution_proof"].(map[string]any)
	closure := map[string]any{"kind": "identical_complete_period_source", "source_sha256": strings.Repeat("a", 64),
		"parent_case_id": strings.Repeat("b", 64), "parent_candidate_sha256": source["candidate_sha256"],
		"parent_ledger_sha256": proof["ledger_sha256"], "inherited_model_requests": proof["requests"], "new_model_requests": json.Number("0")}
	b["closure_reuse"] = closure
	sealFormal(t, &r, b)
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	closure["new_model_requests"] = json.Number("1")
	sealFormal(t, &r, b)
	if r.Validate() == nil {
		t.Fatal("复用不能冒充新模型执行")
	}
	closure["new_model_requests"] = json.Number("0")
	closure["inherited_model_requests"] = json.Number("0")
	sealFormal(t, &r, b)
	if r.Validate() == nil {
		t.Fatal("复用不能清零旧用量")
	}
}

// 由Python真实取证工具和计分器生成的合成合同，不属于员工成绩。
func qualityResult(t *testing.T) (Result, map[string]any) {
	return qualityResultFile(t, "testdata/quality-process.json")
}

func qualityResultFile(t *testing.T, path string) (Result, map[string]any) {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var r Result
	if err = json.Unmarshal(raw, &r); err != nil {
		t.Fatal(err)
	}
	var body map[string]any
	decoder := json.NewDecoder(bytes.NewReader(r.ProcessReport))
	decoder.UseNumber()
	if err = decoder.Decode(&body); err != nil {
		t.Fatal(err)
	}
	return r, body
}

func TestQualityEmptySourceSkipsModelWithoutManufacturingScores(t *testing.T) {
	r, _ := qualityResultFile(t, "testdata/quality-empty-process.json")
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	changes := map[string]func(map[string]any){
		"非空来源":  func(b map[string]any) { b["coverage"].(map[string]any)["frozen_records"] = json.Number("1") },
		"缺少来源数": func(b map[string]any) { delete(b["coverage"].(map[string]any), "frozen_records") },
		"伪装Pi零请求": func(b map[string]any) {
			p := b["execution_proof"].(map[string]any)
			p["runtime"] = "pi"
			p["runtime_version"] = "1.6.1"
		},
		"空来源有请求": func(b map[string]any) { b["execution_proof"].(map[string]any)["requests"] = json.Number("1") },
		"空来源有任务": func(b map[string]any) { b["tasks"] = []any{map[string]any{"id": "fake"}} },
		"空来源有引用": func(b map[string]any) { b["citations"] = map[string]any{"fake": map[string]any{}} },
	}
	for name, change := range changes {
		t.Run(name, func(t *testing.T) {
			r, b := qualityResultFile(t, "testdata/quality-empty-process.json")
			change(b)
			sealFormal(t, &r, b)
			if r.Validate() == nil {
				t.Fatal("错误空来源证明被接受")
			}
		})
	}
}

func TestQualityPythonReportAndTampering(t *testing.T) {
	r, _ := qualityResult(t)
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	changes := map[string]func(*Result, map[string]any){
		"同时篡改内外总分": func(r *Result, b map[string]any) {
			r.Score = ptr("86.0")
			r.Exact = ptr("86")
			c := b["calculation"].(map[string]any)
			c["score"] = "86.0"
			c["exact"] = "86"
		},
		"判据均值": func(_ *Result, b map[string]any) {
			q := b["items"].([]any)[0].(map[string]any)["quality_score"].(map[string]any)
			q["facets"].([]any)[0].(map[string]any)["exact"] = "100"
		},
		"表现范围": func(_ *Result, b map[string]any) {
			q := b["items"].([]any)[0].(map[string]any)["quality_score"].(map[string]any)
			q["facets"].([]any)[0].(map[string]any)["maximum"] = "100.0"
		},
		"未登记子项": func(r *Result, b map[string]any) {
			r.Items[0].Code = "X1"
			b["items"].([]any)[0].(map[string]any)["item_code"] = "X1"
		},
		"用AI冒充本人": func(_ *Result, b map[string]any) {
			b["tasks"].([]any)[0].(map[string]any)["process"].([]any)[0].(map[string]any)["subject"] = "assistant_claim"
		},
		"伪造观察引用": func(_ *Result, b map[string]any) {
			q := b["items"].([]any)[0].(map[string]any)["quality_score"].(map[string]any)
			q["observations"].([]any)[0].(map[string]any)["refs"] = []any{}
		},
		"偷换规则权重": func(_ *Result, b map[string]any) { b["rule"].(map[string]any)["weights"].(map[string]any)["P"] = "1/5" },
	}
	for name, change := range changes {
		t.Run(name, func(t *testing.T) {
			r, b := qualityResult(t)
			change(&r, b)
			sealFormal(t, &r, b)
			if err := r.Validate(); err == nil {
				t.Fatal("篡改合同被接受")
			}
		})
	}
}

func TestQualityExcellenceUsesActualCitedSpan(t *testing.T) {
	r, b := qualityResult(t)
	item := b["items"].([]any)[0].(map[string]any)
	q := item["quality_score"].(map[string]any)
	ob := q["observations"].([]any)[0].(map[string]any)
	id := ob["refs"].([]any)[0].(string)
	quote := "合成检查发现并纠正关键错误输入"
	citation := b["citations"].(map[string]any)[id].(map[string]any)
	citation["quote"] = quote
	citation["proof"].(map[string]any)["start"] = json.Number("0")
	citation["context"].(map[string]any)["start"] = json.Number("0")
	// 前后文可重复同句；唯一性按模型实际引用片段核对。
	citation["context"].(map[string]any)["text"] = quote + "；另一次记录：" + quote
	ob["level"] = json.Number("4")
	ob["score"] = "100.0"
	ob["level_name"] = "突出改善有据"
	ob["excellence"] = map[string]any{"baseline": "常规核对", "baseline_refs": []any{id}, "improvement": "实际纠正错误输入", "why_exceptional": "避免关键错误传播", "source_id": id, "quote": quote}
	facet := q["facets"].([]any)[0].(map[string]any)
	facet["exact"] = "100"
	facet["score"] = "100.0"
	facet["minimum"] = "100.0"
	facet["maximum"] = "100.0"
	q["exact"] = "90"
	item["score"] = json.Number("90.0")
	r.Items[0].Exact = ptr("90")
	r.Items[0].Score = ptr("90.0")
	c := b["calculation"].(map[string]any)
	d := c["dimensions"].([]any)[0].(map[string]any)
	d["exact"] = "175/2"
	d["score"] = "87.5"
	r.Dimensions[0].Exact = ptr("175/2")
	r.Dimensions[0].Score = ptr("87.5")
	c["exact"] = "685/8"
	c["score"] = "85.6"
	r.Exact = ptr("685/8")
	r.Score = ptr("85.6")
	sealFormal(t, &r, b)
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	ob["score"] = "85.0"
	sealFormal(t, &r, b)
	if err := r.Validate(); err == nil {
		t.Fatal("观察行展示分数与等级不符仍被接受")
	}
}
