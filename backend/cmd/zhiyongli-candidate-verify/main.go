// 独立校验候选语义推导及精确计分；不连接数据库，不写正式报告。
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"

	"github.com/Wei-Shaw/sub2api/internal/zhiyongli"
)

func main() {
	var bundle zhiyongli.Bundle
	decoder := json.NewDecoder(io.LimitReader(os.Stdin, 16<<20))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&bundle); err != nil || bundle.SchemaVersion != 1 || len(bundle.Reports) != 1 {
		fmt.Fprintln(os.Stderr, "独立复算要求一份完整候选投影")
		os.Exit(1)
	}
	r := bundle.Reports[0]
	if err := r.VerifyCandidateCalculation(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	if r.Validate() == nil {
		fmt.Fprintln(os.Stderr, "候选被正式导入入口错误接受")
		os.Exit(1)
	}
	json.NewEncoder(os.Stdout).Encode(map[string]any{"state": "candidate_calculation_verified", "production_import_allowed": false,
		"formal_execution_verified": false, "semantic_correctness_verified": false, "standard_import_rejected": true})
}
