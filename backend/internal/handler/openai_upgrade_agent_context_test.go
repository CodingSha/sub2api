package handler

import (
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
	"github.com/stretchr/testify/require"
	"github.com/tidwall/gjson"
	"go.uber.org/zap"
)

// 验证客户端注入的上下文可通过 HTTP 校验，而真正缺少调用标识的工具结果仍被拒绝。
func TestUpgradeAgentContextHTTPValidation(t *testing.T) {
	for _, name := range []string{"browser_tabs", "terminal_info", "future_context"} {
		t.Run(name, func(t *testing.T) {
			body := pageContextRequest(t, pageContextItem(name, "client context"))
			normalized, _ := normalizeCodexUntrustedContext(body)
			w := httptest.NewRecorder()
			c, _ := gin.CreateTestContext(w)
			h := &OpenAIGatewayHandler{}
			require.True(t, h.validateFunctionCallOutputRequest(c, normalized, zap.NewNop()), w.Body.String())
			require.False(t, c.Writer.Written())
			require.Equal(t, "user", gjson.GetBytes(normalized, "input.0.role").String())
			require.Contains(t, gjson.GetBytes(normalized, "input.0.content.0.text").String(), "client context")
		})
	}
	t.Run("真实工具结果缺少调用标识", func(t *testing.T) {
		body := pageContextRequest(t, map[string]any{"type": "function_call_output", "namespace": "functions", "name": "exec_command", "output": "result"})
		normalized, changed := normalizeCodexUntrustedContext(body)
		require.False(t, changed)
		w := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(w)
		h := &OpenAIGatewayHandler{}
		require.False(t, h.validateFunctionCallOutputRequest(c, normalized, zap.NewNop()))
		require.Equal(t, 400, w.Code)
		require.Contains(t, w.Body.String(), "function_call_output requires call_id")
	})
}
