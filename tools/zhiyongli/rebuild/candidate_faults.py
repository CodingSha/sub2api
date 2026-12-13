"""隔离验证中的故障分类；未知500或内容争议不能伪装成网络重试。"""
import errno
import urllib.error


def classify(error, *, execution_segments=None):
    if isinstance(error,RuntimeError) and execution_segments:
        state=execution_segments[-1]['state']
        if state=='budget_exhausted':
            return dict(category='request_budget_exhausted',retryable=False)
        if state=='context_budget_exhausted':
            return dict(category='context_capacity_exhausted',retryable=False)
        if state=='output_limit':
            return dict(category='output_capacity_exhausted',retryable=False)
        last=execution_segments[-1];limit=last.get('tool_error_limit')
        if (state=='needs_review' and last.get('stop_cause')=='needs_review'
                and type(limit) is int and limit>0 and last.get('tool_errors',0)>=limit):
            return dict(category='execution_contract_stop',retryable=False)
    if isinstance(error, urllib.error.HTTPError):
        if error.code in {408,429,502,503,504}:
            return dict(category='transient_transport', retryable=True, http_status=error.code)
        return dict(category='http_contract_or_server', retryable=False, http_status=error.code)
    if isinstance(error, (TimeoutError, ConnectionError)):
        return dict(category='transient_transport', retryable=True)
    if isinstance(error, OSError) and error.errno in {errno.ENOSPC,errno.EACCES,errno.EROFS}:
        return dict(category='storage_or_permission', retryable=False)
    if isinstance(error, (ValueError,TypeError,KeyError,ImportError)):
        return dict(category='execution_contract', retryable=False)
    return dict(category='unknown_requires_review', retryable=False)
