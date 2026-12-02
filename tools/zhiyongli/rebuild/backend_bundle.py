"""把新流程报告包成导入合同；导出时隐藏凭证，保留原报告及分数。"""
import argparse
import json
from datetime import date
from pathlib import Path
from .formal import VERSION as FORMAL_VERSION
from .publication_view import publication_report
from ..plan.runtime import REPORT_VERSION as PLAN_VERSION


DIMENSION_NAMES = {'P': '提示词质量', 'M': '任务驾驭度', 'J': '判断核验', 'E': '使用效率'}


def _date(value):
    if not isinstance(value, str) or len(value) < 10:
        raise ValueError('周期时间必须包含YYYY-MM-DD')
    return value[:10]


def _text_score(value):
    return None if value is None else str(value)


def convert(report, *, user_email):
    if report.get('version') not in {'zhiyongli-process-report-20261127.1', 'zhiyongli-process-report-20261128.2', FORMAL_VERSION, PLAN_VERSION}:
        raise ValueError('不是登记的新流程报告版本')
    if report.get('model') != 'deepseek-v4.1-flash-local':
        raise ValueError('报告模型不是固定评审模型')
    report = publication_report(report)
    period = report.get('period') or {}
    start, end = _date(period.get('start')), _date(period.get('end'))
    if end == start:
        raise ValueError('周期结束日期必须晚于开始日期')
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    period_type = 'week' if (b - a).days == 7 else 'month' if a.day == 1 and b.month == (a.month % 12) + 1 and b.day == 1 else None
    if period_type is None:
        raise ValueError('仅支持完整周或自然月报告')
    calculation = report.get('calculation') or {}
    dimensions = calculation.get('dimensions')
    if not isinstance(dimensions, list) or not dimensions or (report['version']!=PLAN_VERSION and len(dimensions)!=4):
        raise ValueError('报告缺少四维计算结果')
    names=report['dimension_names'] if report['version']==PLAN_VERSION else DIMENSION_NAMES
    if {row.get('code') for row in dimensions} != set(names):
        raise ValueError('报告四维编号不符合PMJE合同')
    # 外层沿用Go Dimension合同；统计字段仍逐字保留在process_report正文。
    dimensions = [dict(code=row['code'], name=names[row['code']],
                       exact=_text_score(row.get('exact')), score=_text_score(row.get('score')))
                  for row in dimensions]
    items = []
    for item in report.get('items') or []:
        items.append({
            'item_code': item.get('item_code'),
            'name': item.get('name'),
            'state': item.get('state'),
            'exact': _text_score(item['quality_score']['exact'] if item.get('quality_score') else item.get('score')),
            'score': _text_score(item.get('score')),
            'reason': item.get('summary', ''),
            'criterion': item.get('criterion', ''),
            'necessary_gap': bool(item.get('necessary_gap')),
            'components': [],
            'period_states': {},
            'evidence': [],
            'limitations': item.get('limitations') or [],
        })
    if not items:
        raise ValueError('报告没有分项')
    source = report.get('source') or {}
    case_id = source.get('case_id')
    if not isinstance(case_id, str) or len(case_id) != 64:
        raise ValueError('报告来源缺少case_id')
    return {
        'user_email': user_email,
        'period_type': period_type,
        'period_start': start,
        'period_end': end,
        'score_status': calculation.get('status'),
        'score_reason': report.get('summary', ''),
        'exact': _text_score(calculation.get('exact')),
        'score': _text_score(calculation.get('score')),
        'rating': _text_score(calculation.get('rating')),
        'policy_versions': {
            'scale': report.get('version'),
            # 早期研究/分片阅读报告未声明计算版本；保留明确的未版本化状态，不把判据版本冒充计算版本。
            'aggregation': calculation['version'] if 'version' in calculation else 'unversioned_research_calculation',
            'rating': report['rule']['rule_id'] if report['version']==PLAN_VERSION else 'pmje-exact-60-70-80-90' if report['version'] == FORMAL_VERSION else 'research_candidate',
            'rules': (report.get('rule') or {}).get('rule_id', ''),
            'review': report.get('semantic_validation', ''),
        },
        'dimensions': dimensions,
        'items': items,
        'limitations': report.get('limitations') or [],
        'source_digest': case_id,
        'gap_dispositions': [],
        'coverage': [],
        'process_report': report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--user-email', required=True)
    parser.add_argument('--source-name', default='zhiyongli-rebuild-research-candidate')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    bundle = {'schema_version': 1, 'source_name': args.source_name, 'reports': [convert(report, user_email=args.user_email)]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(bundle, ensure_ascii=False, indent=2))
    print(json.dumps({'output': str(args.output), 'reports': 1, 'period_type': bundle['reports'][0]['period_type']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
