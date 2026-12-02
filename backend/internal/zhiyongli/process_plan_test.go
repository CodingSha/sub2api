package zhiyongli

import (
	"encoding/json"
	"math/big"
	"os"
	"path/filepath"
	"testing"
)

func registerPlanFixture(t *testing.T) {
	t.Helper()
	raw, err := os.ReadFile("testdata/plan.json")
	if err != nil {
		t.Fatal(err)
	}
	var p reviewPlan
	if json.Unmarshal(raw, &p) != nil {
		t.Fatal("方案解析失败")
	}
	key, _ := planJSONHash([]byte(`"plan:` + p.ID + `@` + p.Version + `"`))
	root := t.TempDir()
	if err = os.WriteFile(filepath.Join(root, key+".json"), raw, 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("ZHIYONGLI_PLAN_REGISTRY", root)
}
func TestRegisteredPlanPythonReportAndTamper(t *testing.T) {
	registerPlanFixture(t)
	r, _ := qualityResultFile(t, "testdata/plan-process.json")
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	changes := map[string]func(*Result, map[string]any){
		"内外同时改总分": func(r *Result, b map[string]any) {
			r.Score = ptr("99.0")
			b["calculation"].(map[string]any)["score"] = "99.0"
		},
		"偷换展示权重": func(_ *Result, b map[string]any) {
			b["rule"].(map[string]any)["weights"].(map[string]any)["D1"] = "1/2"
		},
		"篡改判据结果": func(_ *Result, b map[string]any) {
			b["items"].([]any)[0].(map[string]any)["quality_score"].(map[string]any)["facets"].([]any)[0].(map[string]any)["exact"] = "99"
		},
		"更换方案": func(_ *Result, b map[string]any) {
			b["rule"].(map[string]any)["plan"].(map[string]any)["name"] = "篡改"
		},
		"重复任务判据": func(_ *Result, b map[string]any) {
			q := b["items"].([]any)[0].(map[string]any)["quality_score"].(map[string]any)
			rows := q["observations"].([]any)
			q["observations"] = append(rows, rows[0])
		},
		"本人改AI": func(_ *Result, b map[string]any) {
			b["tasks"].([]any)[0].(map[string]any)["process"].([]any)[0].(map[string]any)["subject"] = "assistant_claim"
		},
		"引用错任务": func(_ *Result, b map[string]any) {
			b["items"].([]any)[0].(map[string]any)["quality_score"].(map[string]any)["observations"].([]any)[0].(map[string]any)["fact_ids"] = []any{"invented"}
		},
	}
	for name, change := range changes {
		t.Run(name, func(t *testing.T) {
			r, b := qualityResultFile(t, "testdata/plan-process.json")
			change(&r, b)
			sealFormal(t, &r, b)
			if r.Validate() == nil {
				t.Fatal("篡改被接受")
			}
		})
	}
	t.Setenv("ZHIYONGLI_PLAN_REGISTRY", t.TempDir())
	if r.Validate() == nil {
		t.Fatal("未登记方案被接受")
	}
}

func TestPlanRealPiReport(t *testing.T) {
	registerPlanFixture(t)
	r, _ := qualityResultFile(t, "testdata/plan-live-process.json")
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
}

func TestPlanAlternateAggregationsAndCoverage(t *testing.T) {
	values := []planNumber{{big.NewRat(40, 1), big.NewRat(1, 4), false}, {big.NewRat(70, 1), big.NewRat(1, 2), false}, {big.NewRat(90, 1), big.NewRat(1, 4), false}}
	for method, want := range map[string]string{"mean": "200/3", "median": "70", "minimum": "40", "weighted_mean": "135/2"} {
		if planReduce(values, method).RatString() != want {
			t.Fatal(method)
		}
	}
	values[0].Gap = true
	if planReduce(values, "weighted_mean").RatString() != "40" {
		t.Fatal("必要缺口未传播")
	}
	raw, _ := os.ReadFile("testdata/plan.json")
	var p reviewPlan
	json.Unmarshal(raw, &p)
	p.Scoring.Missing = "covered_weight"
	p.Scoring.Coverage = "1/2"
	for i := range p.Dimensions {
		p.Dimensions[i].Weight = "1/8"
	}
	p.Dimensions[0].Weight = "1/2"
	level := 2
	item := planReportItem{Code: p.Items[0].Code}
	item.Quality.Observations = []qualityObservation{{Task: "t", Facet: p.Facets[0].Code, State: "scored", Level: &level}}
	c, err := calculateReviewPlan(p, []planReportItem{item}, true)
	if err != nil || c.Status != "scored" || c.Total.RatString() != "70" || c.Covered.RatString() != "1/2" {
		t.Fatal(c, err)
	}
	p.Scoring.Missing = "require_all"
	c, err = calculateReviewPlan(p, []planReportItem{item}, false)
	if err != nil || c.Total != nil {
		t.Fatal("整维缺证被补分")
	}
}

func TestPlanEmptySourceHasNoModelRequestsOrScores(t *testing.T) {
	registerPlanFixture(t)
	r, _ := qualityResultFile(t, "testdata/plan-empty-process.json")
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	if r.Score != nil || r.Rating != nil {
		t.Fatal("空来源不应生成评分")
	}
}
