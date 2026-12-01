/** 流式进度只记元数据；完整消息由每次请求的终态文件保存。 */
function traceEvent(event) {
  if (event.type === 'message_update') {
    const update = event.assistantMessageEvent || {};
    return { type: event.type, update_type: update.type, content_index: update.contentIndex,
      delta_chars: typeof update.delta === 'string' ? update.delta.length : 0 };
  }
  if (['message_start', 'message_end'].includes(event.type)) {
    const message = event.message || {};
    return { type: event.type, role: message.role, timestamp: message.timestamp,
      response_id: message.responseId, stop_reason: message.stopReason, usage: message.usage };
  }
  return event;
}
module.exports = { traceEvent };
