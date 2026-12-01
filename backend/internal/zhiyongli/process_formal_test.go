package zhiyongli

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math/big"
	"strings"
	"testing"
)

func sealFormal(t *testing.T, r *Result, body map[string]any) {
	t.Helper()
	delete(body, "sha256")
	raw, err := canonicalProcessJSON(body)
	if err != nil {
		t.Fatal(err)
	}
	hash := sha256.Sum256(raw)
	body["sha256"] = hex.EncodeToString(hash[:])
	r.ProcessReport, err = json.Marshal(body)
	if err != nil {
		t.Fatal(err)
	}
}

func formalResult(t *testing.T, band int, month bool) (Result, map[string]any) {
	t.Helper()
	score := exact(big.NewRat(int64(band), 1))
	r := Result{UserEmail: "person@example.test", PeriodType: "week", PeriodStart: "2026-11-16", PeriodEnd: "2026-11-23", SourceDigest: strings.Repeat("a", 64), ScoreStatus: "scored", Exact: score, Score: display(big.NewRat(int64(band), 1)), PolicyVersions: Versions{Scale: FormalProcessReportVersion, Rules: FormalProcessRule}}
	if month {
		r.PeriodType = "month"
		r.PeriodStart = "2026-11-01"
		r.PeriodEnd = "2026-12-01"
		r.Rating = level(big.NewRat(int64(band), 1))
	}
	items := []any{}
	dims := []any{}
	for _, code := range processCodes {
		items = append(items, map[string]any{"item_code": code, "state": "scored", "score": json.Number(*score), "necessary_gap": band <= 40, "blocking": false})
		r.Items = append(r.Items, Item{Code: code, State: "scored", Exact: score, Score: score, NecessaryGap: band <= 40})
	}
	for _, code := range []string{"P", "M", "J", "E"} {
		dims = append(dims, map[string]any{"code": code, "exact": *score, "score": *r.Score, "scored_items": json.Number("2"), "necessary_gap": band <= 40})
		r.Dimensions = append(r.Dimensions, Dimension{Code: code, Exact: score, Score: r.Score})
	}
	var rule any
	if err := json.Unmarshal(formalProcessRule, &rule); err != nil {
		t.Fatal(err)
	}
	// 规则只含小整数；经UseNumber统一为报告规范编码使用的数值表示。
	b, _ := json.Marshal(rule)
	decoder := json.NewDecoder(bytes.NewReader(b))
	decoder.UseNumber()
	if err := decoder.Decode(&rule); err != nil {
		t.Fatal(err)
	}
	body := map[string]any{"version": FormalProcessReportVersion, "status": "validated", "model": "deepseek-v4.1-flash-local", "model_settings": map[string]any{"reasoning_effort": "high"}, "summary": "完整评审结果", "period": map[string]any{"start": r.PeriodStart + "T00:00:00+08:00", "end": r.PeriodEnd + "T00:00:00+08:00", "scope_kind": "production_period", "timestamp_basis": "audit_capture"}, "rule": rule, "coverage": map[string]any{"source_complete": true}, "source": map[string]any{"user_id": "2", "case_id": r.SourceDigest, "candidate_sha256": strings.Repeat("b", 64), "implementation_manifest_sha256": strings.Repeat("c", 64)}, "items": items, "tasks": []any{map[string]any{"id": "t1"}}, "citations": map[string]any{}, "calculation": map[string]any{"status": "scored", "exact": *score, "score": *r.Score, "rating": nil, "dimensions": dims}}
	if month {
		body["calculation"].(map[string]any)["rating"] = *r.Rating
	}
	body["execution_proof"] = map[string]any{"ledger_sha256": strings.Repeat("d", 64), "runtime": "pi", "runtime_version": "1.6.1", "requests": json.Number("1")}
	sealFormal(t, &r, body)
	return r, body
}

func TestFormalIndependentScoringAndTamper(t *testing.T) {
	r, body := formalResult(t, 80, false)
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	// 内外数值同时伪造、且重新签正文摘要，仍必须被独立复算拒绝。
	r.Score = ptr("81.0")
	r.Exact = ptr("81")
	c := body["calculation"].(map[string]any)
	c["score"] = "81.0"
	c["exact"] = "81"
	sealFormal(t, &r, body)
	if err := r.Validate(); err == nil || !strings.Contains(err.Error(), "独立复算") {
		t.Fatalf("接受伪造分数：%v", err)
	}
	r, body = formalResult(t, 80, false)
	body["summary"] = "被篡改的正文"
	r.ProcessReport, _ = json.Marshal(body)
	if err := r.Validate(); err == nil || !strings.Contains(err.Error(), "摘要") {
		t.Fatalf("接受正文篡改：%v", err)
	}
}

func TestFormalMissingDimensionAndNecessaryGap(t *testing.T) {
	r, body := formalResult(t, 80, false)
	for i := 6; i < 8; i++ {
		item := body["items"].([]any)[i].(map[string]any)
		item["state"] = "unobservable"
		item["score"] = nil
		r.Items[i].State = "unobservable"
		r.Items[i].Score = nil
		r.Items[i].Exact = nil
	}
	c := body["calculation"].(map[string]any)
	c["status"] = "observation_only"
	c["exact"] = nil
	c["score"] = nil
	d := c["dimensions"].([]any)[3].(map[string]any)
	d["exact"] = nil
	d["score"] = nil
	d["scored_items"] = json.Number("0")
	r.Dimensions[3].Exact = nil
	r.Dimensions[3].Score = nil
	r.ScoreStatus = "observation_only"
	r.Exact = nil
	r.Score = nil
	sealFormal(t, &r, body)
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	r, body = formalResult(t, 80, false)
	body["items"].([]any)[0].(map[string]any)["score"] = json.Number("40")
	body["items"].([]any)[0].(map[string]any)["necessary_gap"] = true
	r.Items[0].Exact = ptr("40")
	r.Items[0].Score = ptr("40")
	r.Items[0].NecessaryGap = true
	c = body["calculation"].(map[string]any)
	d = c["dimensions"].([]any)[0].(map[string]any)
	d["exact"] = "40"
	d["score"] = "40.0"
	d["necessary_gap"] = true
	r.Dimensions[0].Exact = ptr("40")
	r.Dimensions[0].Score = ptr("40.0")
	r.Score = ptr("72.0")
	r.Exact = ptr("72")
	c["score"] = "72.0"
	c["exact"] = "72"
	sealFormal(t, &r, body)
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
}

func TestFormalRatingAndAdmission(t *testing.T) {
	for _, band := range []int{0, 20, 40, 60, 70, 80, 90, 100} {
		r, _ := formalResult(t, band, true)
		if err := r.Validate(); err != nil {
			t.Fatalf("档位%d: %v", band, err)
		}
	}
	for _, change := range []func(*Result, map[string]any){
		func(r *Result, b map[string]any) { b["model_settings"].(map[string]any)["reasoning_effort"] = "medium" },
		func(r *Result, b map[string]any) { b["rule"].(map[string]any)["boundaries"] = []any{"改写规则"} },
		func(r *Result, b map[string]any) {
			r.PeriodEnd = "2026-11-24"
			b["period"].(map[string]any)["end"] = "2026-11-24T00:00:00+08:00"
		},
		func(r *Result, b map[string]any) { b["coverage"].(map[string]any)["source_complete"] = false },
		func(r *Result, b map[string]any) { r.SourceDigest = strings.Repeat("d", 64) },
		func(r *Result, b map[string]any) { b["items"].([]any)[0].(map[string]any)["score"] = json.Number("81") },
		func(r *Result, b map[string]any) {
			r.Rating = ptr("L5")
			b["calculation"].(map[string]any)["rating"] = "L5"
		},
	} {
		r, b := formalResult(t, 80, false)
		change(&r, b)
		sealFormal(t, &r, b)
		if err := r.Validate(); err == nil {
			t.Fatal("接受非法正式报告")
		}
	}
}
