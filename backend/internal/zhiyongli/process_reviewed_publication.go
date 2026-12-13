package zhiyongli

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"reflect"
	"regexp"
	"strconv"
	"strings"
)

var regexpReviewedTriggerPath = regexp.MustCompile(`^/items/[0-9]+/efficiency_cases/[0-9]+/trigger_refs$`)

func reviewedJSONMap(value any) (map[string]any, error) {
	raw, err := json.Marshal(value)
	if err != nil {
		return nil, invalid("复核发布副本无法编码")
	}
	return candidateMap(raw)
}

func reviewedSealMap(value map[string]any) (map[string]any, error) {
	value, err := reviewedJSONMap(value)
	if err != nil {
		return nil, err
	}
	sha, err := candidateHash(value)
	value["sha256"] = sha
	return value, err
}

func reviewedTextSHA(value string) string {
	sha := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sha[:])
}

// 只定位已存在的公开字段；不创建新键，不容许负索引或不规范转义。
func reviewedField(root map[string]any, pointer string) (any, func(any), error) {
	if !strings.HasPrefix(pointer, "/") {
		return nil, nil, invalid("发布修订路径无效")
	}
	parts := strings.Split(pointer[1:], "/")
	var current any = root
	for index, encoded := range parts {
		for i := 0; i < len(encoded); i++ {
			if encoded[i] == '~' {
				if i+1 == len(encoded) || encoded[i+1] != '0' && encoded[i+1] != '1' {
					return nil, nil, invalid("发布修订路径转义无效")
				}
				i++
			}
		}
		key := strings.ReplaceAll(strings.ReplaceAll(encoded, "~1", "/"), "~0", "~")
		var next any
		var set func(any)
		switch node := current.(type) {
		case map[string]any:
			var ok bool
			next, ok = node[key]
			if !ok {
				return nil, nil, invalid("发布修订字段不存在")
			}
			set = func(value any) { node[key] = value }
		case []any:
			n, err := strconv.Atoi(key)
			if err != nil || n < 0 || n >= len(node) || strconv.Itoa(n) != key {
				return nil, nil, invalid("发布修订数组定位无效")
			}
			next, set = node[n], func(value any) { node[n] = value }
		default:
			return nil, nil, invalid("发布修订路径越出对象")
		}
		if index == len(parts)-1 {
			return next, set, nil
		}
		current = next
	}
	return nil, nil, invalid("发布修订路径为空")
}

// 从原候选逐项重放已声明的脱敏及NUL显示修订，不信任事后副本的摘要自证。
func reviewedPublishedReport(original, declared map[string]any) (map[string]any, error) {
	value, err := reviewedJSONMap(original)
	if err != nil {
		return nil, err
	}
	if original["publication_redactions"] != nil || original["publication_repairs"] != nil {
		return nil, invalid("原生候选不能预置公开修订")
	}
	if metadata, ok := declared["publication_redactions"]; ok {
		var note struct {
			Version string `json:"version"`
			Source  string `json:"source_report_sha256"`
			Fields  []struct {
				Path   string  `json:"path"`
				Spans  [][]int `json:"spans"`
				Source string  `json:"source_text_sha256"`
			} `json:"fields"`
		}
		raw, _ := json.Marshal(metadata)
		if reviewedStrictJSON(raw, &note) != nil || note.Version != "credential-display-redaction-20261130.1" || note.Source != value["sha256"] || len(note.Fields) == 0 {
			return nil, invalid("公开凭证修订未绑定原报告")
		}
		seen := map[string]bool{}
		for _, field := range note.Fields {
			current, set, err := reviewedField(value, field.Path)
			text, ok := current.(string)
			if err != nil || !ok || seen[field.Path] || reviewedTextSHA(text) != field.Source || len(field.Spans) == 0 {
				return nil, invalid("公开凭证修订未绑定原字段")
			}
			seen[field.Path] = true
			chars, cursor := []rune(text), 0
			var result strings.Builder
			for _, span := range field.Spans {
				if len(span) != 2 || span[0] < cursor || span[1] <= span[0] || span[1] > len(chars) {
					return nil, invalid("凭证隐藏范围无效或重叠")
				}
				secret := string(chars[span[0]:span[1]])
				if credentialPattern.FindString(secret) != secret {
					return nil, invalid("公开修订只能隐藏匹配的凭证片段")
				}
				result.WriteString(string(chars[cursor:span[0]]))
				result.WriteString("[凭证已隐藏]")
				cursor = span[1]
			}
			result.WriteString(string(chars[cursor:]))
			set(result.String())
		}
		value["publication_redactions"] = metadata
		value, err = reviewedSealMap(value)
		if err != nil {
			return nil, err
		}
	}
	if metadata, ok := declared["publication_repairs"]; ok {
		var note struct {
			Version string `json:"version"`
			Source  string `json:"source_report_sha256"`
			Fields  []struct {
				Path     string   `json:"path"`
				Kind     string   `json:"kind"`
				Count    *int     `json:"count,omitempty"`
				Source   string   `json:"source_text_sha256,omitempty"`
				Original []string `json:"original,omitempty"`
				Selected []string `json:"selected,omitempty"`
			} `json:"fields"`
		}
		raw, _ := json.Marshal(metadata)
		if reviewedStrictJSON(raw, &note) != nil || note.Version != "publication-compat-20261205.1" || note.Source != value["sha256"] || len(note.Fields) == 0 {
			return nil, invalid("发布兼容修订未绑定原报告")
		}
		seen := map[string]bool{}
		for _, field := range note.Fields {
			current, set, err := reviewedField(value, field.Path)
			if err != nil || seen[field.Path] {
				return nil, invalid("发布兼容修订路径无效或重复")
			}
			seen[field.Path] = true
			switch field.Kind {
			case "visible_nul":
				text, ok := current.(string)
				if !ok || field.Count == nil || *field.Count < 1 || strings.Count(text, "\x00") != *field.Count || reviewedTextSHA(text) != field.Source || field.Original != nil || field.Selected != nil {
					return nil, invalid("NUL修订与原文字段不符")
				}
				set(strings.ReplaceAll(text, "\x00", "␀"))
			case "separate_tool_context":
				if !regexpReviewedTriggerPath.MatchString(field.Path) || field.Count != nil || field.Source != "" {
					return nil, invalid("触发引用修订路径或字段不符")
				}
				var refs []string
				raw, _ := json.Marshal(current)
				if json.Unmarshal(raw, &refs) != nil || !reflect.DeepEqual(refs, field.Original) {
					return nil, invalid("触发引用修订未保留原引用")
				}
				citations, ok := value["citations"].(map[string]any)
				if !ok {
					return nil, invalid("触发引用缺少原文索引")
				}
				selected := []string{}
				for _, ref := range refs {
					citation, ok := citations[ref].(map[string]any)
					if !ok {
						return nil, invalid("触发引用不在原文索引内")
					}
					if citation["protocol_role"] != "assistant" && citation["kind"] != "tool_call" && citation["kind"] != "tool_result" {
						selected = append(selected, ref)
					}
				}
				if len(selected) == 0 || !reflect.DeepEqual(selected, field.Selected) || reflect.DeepEqual(refs, selected) {
					return nil, invalid("触发引用修订不能补造本人依据")
				}
				set(selected)
			default:
				return nil, invalid("发布兼容修订类型未登记")
			}
		}
		value["publication_repairs"] = metadata
		value, err = reviewedSealMap(value)
		if err != nil {
			return nil, err
		}
	}
	if !reflect.DeepEqual(value, declared) {
		return nil, invalid("公开候选副本改变了原判断、计算或未登记字段")
	}
	return value, nil
}
