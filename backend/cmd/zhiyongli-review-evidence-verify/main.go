// 独立派生完整复核目标及判档；不连接数据库或授权正式导入。
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"

	"github.com/Wei-Shaw/sub2api/internal/zhiyongli"
)

func main() {
	raw, err := io.ReadAll(io.LimitReader(os.Stdin, (32<<20)+1))
	if err != nil {
		fmt.Fprintln(os.Stderr, "不能读取完整复核证据包")
		os.Exit(1)
	}
	if err = zhiyongli.VerifyReviewedCandidateEvidence(raw); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	json.NewEncoder(os.Stdout).Encode(map[string]any{"state": "review_target_coverage_and_decisions_verified",
		"production_import_allowed": false, "formal_registration_verified": false,
		"source_materials_independently_replayed": false, "semantic_correctness_verified": false})
}
