"""把真实周期候选装配为可阅读报告；不重写模型判断，不补造正式成绩或原文。"""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import zlib

from .evidence import Evidence
from .inventory import save
from .period import VERSION as PERIOD_VERSION,packet
from .timeline import digest


VERSION='zhiyongli-process-report-20261128.2'
DIMENSIONS={'P':'提示词质量','M':'任务驾驭度','J':'判断核验','E':'使用效率'}
SOURCE_LIMITS={
 'capture_is_not_full_conversation':'该条采集记录未包含完整对话。',
 'request_time_unresolved':'该条来源的发生时间无法确认。',
 'aggregate_count_mismatch':'聚合来源的条目数量不一致。',
 'aggregate_layout_unresolved':'聚合来源的条目边界尚未确认。',
 'aggregate_truncation_location_unknown':'已知聚合来源有截断，但无法确认影响的具体位置。',
 'unsupported_content':'该条内容格式尚未完整解析。',
 'unsupported_content_block':'该条内容块尚未完整解析。',
 'unsupported_audit_event':'该条审计内容格式尚未完整解析。',
 'unsupported_audit_kind':'该条审计内容的主体类别尚未确认。',
 'unsupported_input':'该条请求结构尚未完整解析。',
 'sse_without_unique_complete_response':'流式回复未保存可唯一确认的完整终态。',
 'empty_or_unsupported_protocol':'该条记录为空或协议尚未完整解析。',
 'client_declared_unsent_draft':'客户端明确标记为未发送草稿，不能直接当作已提交指令。',
 'truncated_protocol_payload':'从截断请求中仅恢复了已完整闭合的声明背景，后续内容未恢复。',
 'incomplete_structured_capture':'结构化请求已截断且无法完整解码，原始采集内容仍保留待核。',
}


def build(directory,review_directory=None):
    candidate=json.loads((directory/'submitted.json').read_text())
    value=packet(directory)
    if candidate['version'] not in {PERIOD_VERSION,'zhiyongli-period-review-20261128.8','zhiyongli-period-review-20261128.7','zhiyongli-period-review-20261128.6','zhiyongli-period-review-20261127.2'} or candidate['packet_sha256']!=digest(value):
        raise ValueError('报告候选与冻结周期材料不一致')
    validation=json.loads((directory/'validation.json').read_text())
    if validation.get('candidate_sha256')!=digest(candidate):raise ValueError('报告结构校验与候选不一致')
    return assemble(directory,candidate,value,review_directory)


def assemble(directory,candidate,value,review_directory=None):
    """完整结论和执行未完成页面共用同一原文定位、校验与阅读合同。"""
    evidence=Evidence(directory);citations={}
    kinds={row['event_id']:row['kind'] for row in value['input_attributions']}
    def convert(item):
        if isinstance(item,list):return [convert(child) for child in item]
        if not isinstance(item,dict):return item
        if 'event_id' in item and ('span_id' in item or 'quote' in item or 'observation' in item):
            proof=evidence.cite(item);key='c'+digest([proof['event_id'],proof.get('body_sha256'),
                proof.get('start'),proof.get('end'),item.get('observation')])[:20]
            if key not in citations:
                row=evidence._row(proof['event_id']);header=evidence._header(row)
                start,end=proof.get('start',0),proof.get('end',0)
                context=evidence.read(proof['event_id'],max(0,start-500),min(6000,max(1000,end-start+1000)))
                if set(header['source_issues'])-set(SOURCE_LIMITS):raise ValueError('存在未登记展示名称的来源限制')
                raw=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',
                                                      (row['body_sha256'],)).fetchone()[0])
                if hashlib.sha256(raw).hexdigest()!=row['body_sha256']:raise ValueError('报告上下文来源摘要不符')
                # 上下文是供用户核对的真实来源，不登记成模型已读。
                citations[key]=dict(id=key,record_id=header['event_id'],protocol_role=header['protocol_role'],
                    kind=header['kind'],attribution=kinds.get(header['event_id']),
                    captured_at=header['captured_at'],occurred_at=None,timestamp_basis='audit_capture',
                    quote=proof.get('quote'),observation=item.get('observation'),
                    context=dict(start=context['start'],end=context['end'],total_chars=header['chars'],
                        text=raw.decode()[context['start']:context['end']],
                        complete=context['start']==0 and context['end']==header['chars']),
                    proof=proof,limitations=[SOURCE_LIMITS[code] for code in header['source_issues']]
                        +(['该条原始来源已截断。'] if header['truncated'] else []))
            return key
        return {key:convert(child) for key,child in item.items()}
    try:
        # 装配只读取既有原文证明；一次校验共用快照，返回前仍拒绝期间变更。
        with evidence.citation_validation():
            names={row['item_code']:row for row in value['rubric']['items']}
            items=[dict(convert(row),name=names[row['item_code']]['name'],criterion=names[row['item_code']]['criterion'])
                   for row in candidate['items']]
            tasks=convert(value['tasks'])
            claim_support=convert(candidate['claim_support']) if 'claim_support' in candidate else None
        result=dict(version=VERSION,status='research_candidate',model='deepseek-v4.1-flash-local',
            period=candidate['period'],summary=candidate['summary'],calculation=candidate['calculation'],
            rule=value['rubric'],items=items,tasks=tasks,citations=citations,coverage=value['coverage'],
            limitations=[*candidate['limitations'],*[note for batch in value['facts'] for note in batch['limitations']]],
            semantic_validation=candidate['semantic_validation'],
            source=dict(user_id=evidence.manifest['user_id'],case_id=candidate['case_id'],candidate_sha256=digest(candidate),
                        implementation_manifest_sha256=digest(json.loads((directory/'implementation-manifest.json').read_text()))),
            dimension_names=DIMENSIONS)
        if claim_support is not None:result['claim_support']=claim_support
        if 'fact_constraints' in value:
            result.update(fact_constraints=value['fact_constraints'],fact_reviews=value['fact_reviews'])
        if value.get('quality_issues'):
            result['quality_issues']=value['quality_issues']
            pending={row['task_id'] for row in value['quality_issues']}
            result['limitations'].extend('任务“'+task['title']+'”仍有说明待复核，争议内容不作为评分依据。'
                if value['coverage'].get('sampling') else '任务“'+task['title']+'”仍有说明待复核，本期不形成正式总分。'
                for task in value['tasks'] if task['id'] in pending)
        if 'task_associations' in value:result['source']['task_associations_sha256']=value['task_associations']['plan_sha256']
        if 'reconsideration' in candidate:result['reconsideration']=candidate['reconsideration']
        if 'reuse' in candidate:result['reuse']=candidate['reuse']
        if value.get('source_interpretation_equivalences'):
            result['source_interpretation_equivalences']=value['source_interpretation_equivalences']
        if review_directory is not None:
            from .execution import audit
            from .review import read_packet
            review=json.loads((review_directory/'submitted.json').read_text());review_packet=read_packet(review_directory)
            if not audit(review_directory)['ready_for_semantic_review'] or review['candidate_sha256']!=digest(candidate) or review_packet['candidate_sha256']!=digest(candidate):
                raise ValueError('报告复查未完整结束或不对应本候选')
            result['quality_review']=dict(status='needs_review' if any(row['status']!='supported' for row in review['findings']) else 'completed',
                candidate_sha256=digest(candidate),review_sha256=digest(review),
                findings=[{key:row[key] for key in ('target_type','target_id','status','reason','issues')} for row in review['findings']],
                limitations=review['limitations'])
        result['sha256']=digest(result)
        return result
    finally:evidence.close()


def build_incomplete(directory,execution,rule_id):
    """只展示已保存且可核原文的过程；技术失败不变成分数或无活动。"""
    from .analysis import validate
    from .rules import rubric
    from .scores import monthly_assessment,weekly
    evidence=Evidence(directory)
    try:
        if (directory/'submitted.json').exists():facts=json.loads((directory/'submitted.json').read_text());complete=True
        else:facts=json.loads((directory/'staged.json').read_text())['value'];complete=False
        validate(facts,evidence,partial=True)
        period=evidence.manifest['period'];definition=rubric(rule_id)
        reason='评审执行未完成：'+execution['reason']
        items=[dict(item_code=row['item_code'],state='data_pending',score=None,necessary_gap=False,blocking=True,
            summary=reason,band_reason='尚未完成本项评审，不将执行失败作为本人表现。',adjacent_band_reason=None,
            assessments=[],linked_items=[],limitations=[]) for row in definition['items']]
        options=dict(source_complete=True,critical_pending=True,expected_items=[row['item_code'] for row in items])
        is_month=(date.fromisoformat(period['end'][:10])-date.fromisoformat(period['start'][:10])).days>7
        calculation=monthly_assessment(items,period['start'][:10],period['end'][:10],**options) if is_month else weekly(items,**options)
        tasks=json.loads(json.dumps(facts['tasks']))
        for task in tasks:
            for fact in task['process']:fact['id']=task['id']+':'+fact['id']
            task['limitations'].append('本次评审未完成；以下为已保存的过程整理，不代表已通过全部复核。')
        value=dict(input_attributions=facts['input_attributions'],tasks=tasks,rubric=definition,
            facts=[dict(limitations=facts['limitations'])],coverage=dict(frozen_records=len(evidence.allowed),
                fact_records=len(evidence.allowed) if complete else 0,unprocessed_records=0 if complete else len(evidence.allowed),
                source_complete=True,all_facts_ready=complete,sampling=evidence.manifest['sampling']))
        candidate=dict(case_id=evidence.manifest['case_id'],period=period,items=items,calculation=calculation,
            summary=reason+'。本页保留已整理过程和原文，本期未形成完整评分。',limitations=[reason],
            semantic_validation='not_independently_verified')
    finally:evidence.close()
    result=assemble(directory,candidate,value)
    result['source']['candidate_sha256']=digest(facts)
    result['execution']=dict(execution,facts_complete=complete)
    result['sha256']=digest({key:value for key,value in result.items() if key!='sha256'})
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--review-directory',type=Path)
    args=parser.parse_args();value=build(args.directory,args.review_directory);save(args.output,value)
    print(json.dumps(dict(version=VERSION,tasks=len(value['tasks']),items=len(value['items']),
                         citations=len(value['citations']),status=value['status'])))


if __name__=='__main__':main()
