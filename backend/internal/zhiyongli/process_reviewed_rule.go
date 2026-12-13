package zhiyongli

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

const ReviewedProcessReportVersion = "zhiyongli-reviewed-process-report-v1"
const reviewedPublicationProofVersion = "zhiyongli-reviewed-publication-proof-v1"

var reviewedRuleID = regexp.MustCompile(`^reviewed:[a-z0-9][a-z0-9.-]{0,95}$`)

type reviewedRegistration struct {
	ID             string            `json:"rule_id"`
	Candidate      string            `json:"candidate_version"`
	Policy         string            `json:"decision_policy_version"`
	PolicySHA      string            `json:"decision_policy_sha256"`
	Implementation string            `json:"implementation_sha256"`
	EmptyFiles     map[string]string `json:"source_empty_implementation_files"`
	Parent         string            `json:"parent_rule_id"`
}

func reviewedStrictJSON(raw []byte, value any) error {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(value) != nil || decoder.Decode(new(any)) != io.EOF {
		return invalid("评审核验合同字段无效")
	}
	return nil
}

func readReviewedFile(filename string, maximum int64) ([]byte, error) {
	info, err := os.Lstat(filename)
	if err != nil || !info.Mode().IsRegular() || info.Size() > maximum {
		return nil, invalid("私有评审核验文件不存在、类型无效或超过容量")
	}
	file, err := os.Open(filename)
	if err != nil {
		return nil, invalid("私有评审核验文件不可读")
	}
	defer file.Close()
	opened, err := file.Stat()
	if err != nil || !os.SameFile(info, opened) {
		return nil, invalid("私有评审核验文件身份已改变")
	}
	raw, err := io.ReadAll(io.LimitReader(file, maximum+1))
	if err != nil || int64(len(raw)) > maximum {
		return nil, invalid("私有评审核验文件读取未完成或超过容量")
	}
	return raw, nil
}

func registeredReviewedRule(id string) (reviewedRegistration, error) {
	var empty reviewedRegistration
	filename := os.Getenv("ZHIYONGLI_REVIEWED_RULE_REGISTRY")
	if !reviewedRuleID.MatchString(id) || !filepath.IsAbs(filename) {
		return empty, invalid("复核规则未显式登记")
	}
	raw, err := readReviewedFile(filename, 1<<20)
	var registry struct {
		Version int                    `json:"schema_version"`
		Rules   []reviewedRegistration `json:"rules"`
	}
	if err != nil || reviewedStrictJSON(raw, &registry) != nil || registry.Version != 1 || len(registry.Rules) == 0 {
		return empty, invalid("复核规则登记文件无效")
	}
	seen := map[string]bool{}
	var found *reviewedRegistration
	for _, rule := range registry.Rules {
		if !reviewedRuleID.MatchString(rule.ID) || seen[rule.ID] || !candidateProcessVersion.MatchString(rule.Candidate) ||
			rule.Parent != QualityProcessRule || !hashValid(rule.PolicySHA) || !hashValid(rule.Implementation) {
			return empty, invalid("复核规则身份、父规则或实现摘要无效")
		}
		seen[rule.ID] = true
		policy, policyErr := candidateRegisteredPolicy(rule.Policy)
		policyMap, mapErr := candidateMap(policy)
		policySHA, shaErr := candidateHash(policyMap)
		if policyErr != nil || mapErr != nil || shaErr != nil || policySHA != rule.PolicySHA {
			return empty, invalid("复核规则的判定合同未登记或摘要不符")
		}
		names := []string{"candidate_run.py", "candidate_agent.py", "candidate_protocol.py", "candidate_decision.py", "assessment_support.py", "quality_agent.py", "quality_rule.py", "task_quality_scores.py"}
		if len(rule.EmptyFiles) != len(names) {
			return empty, invalid("零来源程序的冻结实现不完整")
		}
		for _, name := range names {
			if !hashValid(rule.EmptyFiles[name]) {
				return empty, invalid("零来源程序的冻结实现摘要无效")
			}
		}
		if rule.ID == id {
			copy := rule
			found = &copy
		}
	}
	if found == nil {
		return empty, invalid("复核规则未登记")
	}
	return *found, nil
}

func reviewedProofFile(relative string) (string, error) {
	root := os.Getenv("ZHIYONGLI_REVIEWED_STATE_ROOT")
	if !filepath.IsAbs(root) || filepath.Clean(root) != root || relative == "" || filepath.IsAbs(relative) || filepath.Clean(relative) != relative {
		return "", invalid("复核私有状态根或核验文件定位无效")
	}
	rootInfo, err := os.Lstat(root)
	if err != nil || !rootInfo.IsDir() || rootInfo.Mode()&os.ModeSymlink != 0 {
		return "", invalid("复核私有状态根不能重定向")
	}
	resolved, err := filepath.EvalSymlinks(root)
	if err != nil || resolved != root {
		if err != nil {
			return "", invalid("复核私有状态根不能解析")
		}
	}
	current := resolved
	for _, part := range strings.Split(relative, string(filepath.Separator)) {
		if part == "." || part == ".." || part == "" {
			return "", invalid("复核文件不能越出私有状态根")
		}
		current = filepath.Join(current, part)
		info, err := os.Lstat(current)
		if err != nil || info.Mode()&os.ModeSymlink != 0 {
			return "", invalid("复核文件缺失或包含符号链接")
		}
	}
	return current, nil
}
