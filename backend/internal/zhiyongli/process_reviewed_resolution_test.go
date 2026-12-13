package zhiyongli

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// 这是显式程序结构夹具，不能代替真实初评、复核及裁定的端到端验收。
func TestReviewedResolutionProgramFixtureAndResignedFaults(t *testing.T) {
	filename := os.Getenv("ZHIYONGLI_RESOLVED_FORMAL_FIXTURE")
	if filename == "" {
		t.Skip("未指定裁定封装的程序结构夹具")
	}
	folder := filepath.Dir(filename)
	marker, err := os.ReadFile(filepath.Join(folder, "program-only.json"))
	var flags struct {
		Synthetic bool `json:"synthetic_resolution"`
	}
	if err != nil || json.Unmarshal(marker, &flags) != nil || !flags.Synthetic {
		t.Fatal("本项测试必须明确标记为合成裁定，不能冒充原生模型结果")
	}
	raw, err := os.ReadFile(filename)
	var bundle Bundle
	if err != nil || json.Unmarshal(raw, &bundle) != nil || len(bundle.Reports) != 1 {
		t.Fatal("程序封装不可读", err)
	}
	t.Setenv("ZHIYONGLI_REVIEWED_RULE_REGISTRY", filepath.Join(folder, "registry.json"))
	t.Setenv("ZHIYONGLI_REVIEWED_STATE_ROOT", folder)
	result := bundle.Reports[0]
	if err := result.Validate(); err != nil {
		t.Fatal("程序裁定封装未通过结构与独立计算", err)
	}
	rule, err := registeredReviewedRule(result.PolicyVersions.Rules)
	if err != nil {
		t.Fatal(err)
	}
	proofRaw, err := os.ReadFile(filepath.Join(folder, "proof.json"))
	if err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	t.Setenv("ZHIYONGLI_REVIEWED_STATE_ROOT", root)
	seal := func(m map[string]any) { m["sha256"], _ = candidateHash(m) }
	// 重新签全部相关摘要，确保拒绝来自正文/范围/独立计算，而非仅校验和过期。
	resign := func(proof map[string]any) {
		capsule := proof["resolved_evidence"].(map[string]any)
		packet, pok := capsule["resolution_packet"].(map[string]any)
		proposal := capsule["resolution_submission"].(map[string]any)
		projection := capsule["calculation_projection"].(map[string]any)
		report := capsule["candidate_report"].(map[string]any)
		model := capsule["resolution_model_evidence"].(map[string]any)
		if pok {
			seal(packet)
			proposal["packet_sha256"] = packet["sha256"]
			projection["packet_sha256"] = packet["sha256"]
			capsule["resolution_reservation"].(map[string]any)["packet_sha256"] = packet["sha256"]
		}
		proposalSHA, _ := planJSONHash(baseMapRaw(proposal))
		model["resolution_sha256"] = proposalSHA
		projection["resolution_sha256"] = proposalSHA
		seal(projection)
		view := report["resolution_projection"].(map[string]any)
		view["resolution_sha256"] = proposalSHA
		view["projection_sha256"] = projection["sha256"]
		seal(report)
		seal(capsule)
		proof["candidate_report"], proof["published_candidate_report"] = report, report
		seal(proof)
	}
	for name, change := range map[string]func(map[string]any){
		"missing_target": func(v map[string]any) {
			p := v["resolution_packet"].(map[string]any)
			p["targets"] = p["targets"].([]any)[1:]
		},
		"unresolved": func(v map[string]any) {
			p := v["resolution_submission"].(map[string]any)
			p["unresolved"] = []any{"pending"}
		},
		"wrong_context": func(v map[string]any) {
			v["resolution_submission"].(map[string]any)["findings"].([]any)[0].(map[string]any)["judgment_context_id"] = strings.Repeat("e", 64)
		},
		"budget_reset": func(v map[string]any) {
			c := v["execution_chain"].([]any)
			c[len(c)-1].(map[string]any)["inherited_requests"] = 0
		},
		"changed_implementation": func(v map[string]any) { v["implementation_sha256"] = strings.Repeat("f", 64) },
		"wrong_reservation": func(v map[string]any) {
			v["resolution_reservation"].(map[string]any)["directory"] = "/other/resolution"
		},
		"invalid_packet": func(v map[string]any) { v["resolution_packet"] = nil },
		"invalid_chain":  func(v map[string]any) { v["execution_chain"] = append(v["execution_chain"].([]any), "invalid") },
		"changed_original_judgment": func(v map[string]any) {
			r := v["candidate_report"].(map[string]any)
			chosen := map[string]bool{}
			for _, raw := range v["resolution_packet"].(map[string]any)["targets"].([]any) {
				chosen[raw.(map[string]any)["id"].(string)] = true
			}
			rows, _ := reviewedResolutionRows(r)
			for key, row := range rows {
				if !chosen[key] {
					row["reason"] = "合成篡改了未裁定原判断"
					return
				}
			}
			t.Fatal("缺少未裁定判据")
		},
		"changed_total_even_after_resigning": func(v map[string]any) {
			r := v["candidate_report"].(map[string]any)
			calc := r["calculation"].(map[string]any)
			calc["score"], calc["exact"] = "99.0", "99"
			v["calculation_projection"].(map[string]any)["calculation"] = calc
		},
	} {
		t.Run(name, func(t *testing.T) {
			proof, _ := candidateMap(proofRaw)
			change(proof["resolved_evidence"].(map[string]any))
			resign(proof)
			contents := baseMapRaw(proof)
			if err := os.WriteFile(filepath.Join(root, "proof.json"), contents, 0600); err != nil {
				t.Fatal(err)
			}
			published := proof["published_candidate_report"].(map[string]any)
			used, err := proof["cumulative_requests"].(json.Number).Int64()
			if err != nil {
				t.Fatal(err)
			}
			report, err := reviewedFormalMap(published, rule, "proof.json", reviewedTextSHA(string(contents)), int(used))
			if err != nil {
				t.Fatal(err)
			}
			changed := result
			changed.ProcessReport = baseMapRaw(report)
			if changed.Validate() == nil {
				t.Fatal("重签摘要不能掩盖裁定范围、账簿或算分篡改")
			}
		})
	}
}
