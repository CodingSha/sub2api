"""发布副本的可追溯兼容修订；不修改原始证据、判断或计算结果。"""
from copy import deepcopy
import hashlib

from .timeline import digest

VERSION = 'publication-compat-20261205.1'


def human_trigger(citation):
    return citation['protocol_role'] != 'assistant' and citation['kind'] not in {'tool_call', 'tool_result'}


def publication_report(report):
    result = deepcopy(report)
    changes = []
    citations = result.get('citations', {})
    for i, item in enumerate(result.get('items', [])):
        for j, case in enumerate(item.get('efficiency_cases', [])):
            original = case['trigger_refs']
            selected = [ref for ref in original if human_trigger(citations[ref])]
            if selected != original:
                if not selected:
                    raise ValueError('能力触发缺少本人依据，不能仅靠发布修订恢复')
                case['trigger_refs'] = selected
                changes.append(dict(path=f'/items/{i}/efficiency_cases/{j}/trigger_refs',
                                    kind='separate_tool_context', original=original, selected=selected))

    def visit(value, path):
        if isinstance(value, str) and '\x00' in value:
            changes.append(dict(path=path, kind='visible_nul', count=value.count('\x00'),
                                source_text_sha256=hashlib.sha256(value.encode()).hexdigest()))
            # 等长显示符保留引用字符位置，原始正文和其哈希仍在取证目录中。
            return value.replace('\x00', '\u2400')
        if isinstance(value, list):
            return [visit(child, path + '/' + str(i)) for i, child in enumerate(value)]
        if isinstance(value, dict):
            if any('\x00' in key for key in value):
                raise ValueError('发布字段名含NUL，不能自动修订')
            return {key: visit(child, path + '/' + key.replace('~', '~0').replace('/', '~1'))
                    for key, child in value.items()}
        return value

    result = visit(result, '')
    if not changes:
        return report
    if report.get('sha256') != digest({k: v for k, v in report.items() if k != 'sha256'}):
        raise ValueError('发布兼容修订的原报告摘要不符')
    if report.get('publication_repairs'):
        raise ValueError('已有发布修订仍不符合合同，禁止覆盖修订证明')
    if result.get('calculation') != report.get('calculation'):
        raise ValueError('发布修订不能改变计算结果')
    result['publication_repairs'] = dict(version=VERSION, source_report_sha256=report['sha256'], fields=changes)
    result.pop('sha256')
    result['sha256'] = digest(result)
    return result
