"""仅在公开导出副本中隐藏凭证；原取证、评分和定位摘要保持不变。"""
import hashlib
import re

from .timeline import digest


# 与Go报告接入的凭证检查保持同一边界，不能靠放宽后端准入发布原文。
CREDENTIAL = re.compile(r'''\bsk-[A-Za-z0-9_-]{16,}|(?:api[_-]?key|authorization|password|secret|token)["\s:=]+["']?[A-Za-z0-9+/=_-]{16,}''', re.I)
VERSION = 'credential-display-redaction-20261130.1'


def publication_report(report):
    redactions = []

    def visit(value, path):
        if isinstance(value, str):
            matches = list(CREDENTIAL.finditer(value))
            if matches:
                redactions.append(dict(path=path, spans=[[m.start(), m.end()] for m in matches],
                                       source_text_sha256=hashlib.sha256(value.encode()).hexdigest()))
                return CREDENTIAL.sub('[凭证已隐藏]', value)
        if isinstance(value, list):
            return [visit(child, path + '/' + str(i)) for i, child in enumerate(value)]
        if isinstance(value, dict):
            return {key: visit(child, path + '/' + key.replace('~', '~0').replace('/', '~1'))
                    for key, child in value.items()}
        return value

    projected = visit(report, '')
    if not redactions:
        return report
    projected['publication_redactions'] = dict(version=VERSION, source_report_sha256=report['sha256'],
                                               fields=redactions)
    projected.pop('sha256')
    projected['sha256'] = digest(projected)
    return projected
