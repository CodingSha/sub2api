"""用户总览来自已验证统计；详细质量判断、原文、分数和原始报告保持可追溯。"""
from copy import deepcopy

from .privacy import publication_report as redact
from .quality_rule import VERSION as QUALITY_RULE
from .publication_repair import publication_report as repair
from .timeline import digest

VERSION='publication-task-quality-20261130.1'


def summary(report):
    tasks=report['tasks'];count=len(tasks)
    if not count:
        return '本期没有取得可归于本人的任务过程依据，暂不形成综合分或评级。来源与可评范围见下方说明，不以零分替代。'
    titles='、'.join(task['title'][:100] for task in tasks[:4])
    scope=f'本期对“{titles}”'+(f'等{count}个任务' if count>4 else f'共{count}个任务')+'完成过程取证。'
    calculation=report['calculation']
    dimensions=sum(row['exact'] is not None for row in calculation['dimensions'])
    result=f"四个维度均可评，综合分{calculation['score']}。" if calculation['status']=='scored' else f'已有{dimensions}个维度可评，本期暂不形成综合分或评级。'
    observations=[row for item in report['items'] for row in item['quality_score']['observations']]
    scored=sum(row['state']=='scored' for row in observations)
    missing=sum(row['state']=='unobservable' for row in observations)
    na=sum(row['state']=='not_applicable' for row in observations)
    return scope+result+f'已形成{scored}条具体质量判断，另有{missing}条缺证、{na}条不适用；后两类不补分。各项判断、本人原文、AI及工具情境和资料边界在下方逐项展示。'


def publication_report(report):
    if report.get('rule',{}).get('rule_id')!=QUALITY_RULE:
        return repair(redact(report))
    if report.get('sha256')!=digest({k:v for k,v in report.items() if k!='sha256'}):
        raise ValueError('公开投影前的原报告摘要不符')
    projected=repair(redact(report))
    if projected.get('publication_view'):
        if projected['publication_view']['version']!=VERSION or projected['summary']!=summary(projected):
            raise ValueError('用户总览与已验证统计不一致')
        return projected
    result=deepcopy(projected)
    result['summary']=summary(result)
    result['publication_view']=dict(version=VERSION,parent_report_sha256=projected['sha256'],
                                    summary_source='validated_task_titles_and_criterion_counts')
    result.pop('sha256');result['sha256']=digest(result)
    return result
