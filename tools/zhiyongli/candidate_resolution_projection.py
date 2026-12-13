"""完整分歧提案的研究计算投影；不生成正式报告或原生证据通过证明。"""
from copy import deepcopy
from pathlib import Path

from .rebuild import candidate_resolution as resolution, candidate_protocol as protocol
from .rebuild import candidate_decision, candidate_payload, quality_agent
from .rebuild.assessment_support import analyze
from .rebuild.candidate_review import verify_finding_delivery
from .rebuild.evidence import Evidence
from .rebuild.execution import audit
from .rebuild.task_quality_scores import aggregate
from .rebuild.timeline import digest


VERSION = 'zhiyongli-resolution-calculation-20261208.1'


def project(directory, *, program_fixture=False):
    """仅替换完整提案覆盖的判据；事实、选材、能力案例与两轮原件均保持。"""
    directory=Path(directory).resolve()
    if type(program_fixture) is not bool:raise ValueError('程序夹具须显式声明')
    if program_fixture != (directory/'program-only.json').exists():
        raise ValueError('程序夹具不能冒充原生计算投影')
    packet=resolution.inputs(directory)
    if not (directory/'submitted.json').exists():raise ValueError('分歧处理未完整提交，禁止计算投影')
    result=protocol.load(directory/'submitted.json');staged=protocol.load(directory/resolution.STAGED)
    expected={t['id']:t for t in packet['targets']}
    findings={r['target_id']:r for r in result['findings']}
    if (result['version']!=resolution.VERSION or result['status']!='resolution_proposal_complete' or result['unresolved']
            or result['parent_report_sha256']!=packet['report_sha256'] or result['review_sha256']!=packet['review_sha256']
            or result['packet_sha256']!=packet['sha256'] or result['production_import_allowed'] is not False
            or result['projection_verified'] is not False or len(findings)!=len(result['findings'])
            or set(findings)!=set(expected) or staged!=findings
            or protocol.load(directory/'validation.json')!=dict(candidate_sha256=digest(result))):
        raise ValueError('分歧提案未完整、仍有未决或原始提交绑定不符')
    if not program_fixture:
        ledger=audit(directory,persist=False)
        if not ledger['ready_for_semantic_review'] or ledger['cumulative_requests']>100:
            raise ValueError('分歧处理原生执行尚未完整，不投影部分判断')
    parent=Path(packet['parent']);saved=protocol.load(parent/'task-agent-staged.json')
    report=protocol.load(parent/'report.json');resolution.parent_marker(parent,report)
    manifest=protocol.load(parent/'manifest.json');complete=manifest.get('source_complete',True)
    month=manifest['period']['start'][8:10]=='01' and manifest['period']['end'][8:10]=='01'
    baseline=aggregate(saved['items'],source_complete=complete,is_month=month)
    if baseline['calculation']!=report['calculation']:raise ValueError('原报告计算与保存的原判断不一致')
    items=deepcopy(saved['items']);originals={resolution.observation_id(o):o for item in items for o in item['quality_score']['observations']}
    gains={};evidence=Evidence(directory);original=Evidence(parent)
    checkpoints=protocol.load(directory/resolution.REQUIREMENTS) if (directory/resolution.REQUIREMENTS).exists() else {}
    replacements={}
    claim_resolutions={}
    try:
        for key,row in originals.items():
            if key not in expected and row.get('excellence'):
                body,a,b=quality_agent.gain_span(original,row['excellence'])
                gains.setdefault((row['task_id'],body),[]).append((a,b))
        for key,target in expected.items():
            row=findings[key]
            if target['kind']=='claim':
                claim_resolutions[key]=deepcopy(row['claim_resolution'])
                continue
            if row['verdict']!='determined':raise ValueError('未决或需修订事实的提案不能计算投影')
            facts={f['id']:f for f in target['task']['process']}
            decision=candidate_payload.decision(target['facet_code'],row['decision'],facts)
            state,level=candidate_decision.derive(target['facet_code'],decision)
            if (row['independent_state'],row['independent_level'])!=(state,level):raise ValueError('提案等级不符合原始条件')
            if 'requirement_checkpoints_sha256' in row:
                values=checkpoints.get(key,[])
                if row['requirement_checkpoints_sha256']!=digest(values) or decision['requirements']!=[v['requirement'] for v in values]:
                    raise ValueError('提案条件偏离已经保存的检查点')
            verify_finding_delivery(evidence,row,[*target['required_sources'],*resolution.artifact_windows(packet,evidence)],row['judgment_context_id'])
            # 任务过程引用只用于限定允许的事实范围，不等于本次投影会话必须重新交付的正文。
            # 真正的判断依据仍由 validate_references/cite 按当前会话证明核验。
            allowed={evidence._row(ref['event_id'])['id'] for fact in target['task']['process'] for ref in fact['refs']}
            persons={evidence.aliases.get(a['event_id'],a['event_id']) for a in saved['analysis']['input_attributions'] if a['kind'] in {'person_instruction','mixed'}}
            candidate_decision.validate_references(evidence,decision,allowed=allowed,person_events=persons,material_events={evidence.aliases.get(a['event_id'],a['event_id']) for a in saved['analysis']['input_attributions'] if a['kind'] in {'person_instruction','mixed','provided_material'}})
            old=originals[key]
            raw=dict(task_id=target['task_id'],facet_code=target['facet_code'],state=state,level=level,
                fact_ids=old['fact_ids'],context_fact_ids=old['context_fact_ids'],
                **{k:row[k] for k in ('reason','evidence_state','evidence_note','limitations','responsibility','excellence')})
            normalized=quality_agent.observation(evidence,saved,target['facet_code'][:2],raw,gains)
            if normalized!=row['normalized_observation']:raise ValueError('保存的展示判据偏离原判断或证据')
            # 能力案例已经由两轮核过，本阶段只能沿原案例，不生成新的执行事实。
            normalized['case_ids']=deepcopy(old['case_ids']) if state=='scored' else []
            if state=='scored' and target['facet_code'].startswith('E') and not normalized['case_ids']:
                raise ValueError('新可评分结论缺少原已核能力案例，须先修订取证')
            normalized['decision']=decision;replacements[key]=normalized
    finally:
        original.close();evidence.close()
    for item in items:
        item['quality_score']['observations']=[replacements.get(resolution.observation_id(row),row) for row in item['quality_score']['observations']]
    calculated=aggregate(items,source_complete=complete,is_month=month)
    for item,total in zip(items,calculated['items']):
        # aggregate保持输入顺序；明确核代码，避免以后排序改变时错配子项。
        if item['item_code']!=total['item_code']:raise ValueError('计算子项顺序不符')
        rows=item['quality_score']['observations']
        item.update(state='scored' if total['score'] is not None else 'unobservable',score=float(total['score']) if total['score'] is not None else None,
                    necessary_gap=total['necessary_gap'],summary=f"已评{sum(r['state']=='scored' for r in rows)}条任务判据，缺证{sum(r['state']=='unobservable' for r in rows)}条，不适用{sum(r['state']=='not_applicable' for r in rows)}条。")
        item['quality_score'].update(exact=total['exact'],facets=total['facets'])
    # 复查绑定可发现装配期间原材料被写过；输出只含研究计算，不替代完整原生/Go核验。
    resolution.inputs(directory)
    value=dict(version=VERSION,state='research_calculation_projection',parent_version=packet['parent_version'],
        parent_report_sha256=packet['report_sha256'],resolution_sha256=digest(result),packet_sha256=packet['sha256'],
        analysis_sha256=digest(saved['analysis']),replaced_targets=list(replacements),items=items,
        calculation=calculated['calculation'],assessment_support=analyze(items,source_complete=complete),
        claim_resolutions=claim_resolutions,
        native_execution_verified=False,independent_calculation_verified=False,formal_report_verified=False,
        program_fixture=program_fixture,production_import_allowed=False)
    value['sha256']=digest(value)
    return value


def report(directory, *, program_fixture=False):
    """生成可独立复算的研究报告副本；未覆盖判据沿原报告引用，变更判据另核原文。"""
    from .rebuild.report import assemble
    directory=Path(directory).resolve();projection=project(directory,program_fixture=program_fixture)
    packet=resolution.inputs(directory);parent=Path(packet['parent'])
    original=protocol.load(parent/'report.json');analysis=protocol.load(parent/'task-agent-staged.json')['analysis']
    affected=set(projection['replaced_targets'])
    subset=[dict(item_code=item['item_code'],quality_score=dict(observations=[row for row in item['quality_score']['observations']
        if resolution.observation_id(row) in affected])) for item in projection['items']]
    view=assemble(directory,dict(period=original['period'],summary=original['summary'],items=subset,
        calculation=projection['calculation'],limitations=[],case_id=original['source']['case_id'],
        semantic_validation='resolution_proposal_pending_evidence_verification'),
        dict(input_attributions=analysis['input_attributions'],tasks=[],rubric=original['rule'],facts=[],coverage=original['coverage']))
    converted={resolution.observation_id(row):row for item in view['items'] for row in item['quality_score']['observations']}
    result=deepcopy(original);old_items={item['item_code']:item for item in result['items']}
    for item in projection['items']:
        target=old_items[item['item_code']]
        before={resolution.observation_id(row):row for row in target['quality_score']['observations']}
        target.update({key:item[key] for key in ('state','score','necessary_gap','summary')})
        target['quality_score'].update(exact=item['quality_score']['exact'],facets=item['quality_score']['facets'],
            observations=[converted.get(resolution.observation_id(row),before[resolution.observation_id(row)])
                          for row in item['quality_score']['observations']])
    for key,citation in view['citations'].items():
        if key in result['citations']:
            previous=result['citations'][key]
            if any(previous['proof'].get(field)!=citation['proof'].get(field) for field in ('event_id','body_sha256','start','end','quote')):
                raise ValueError('相同引用编号对应不同原文，禁止合并')
        else:result['citations'][key]=citation
    result.update(calculation=projection['calculation'],assessment_support=projection['assessment_support'],
                  semantic_validation='resolution_proposal_pending_evidence_verification')
    result['resolution_projection']=dict(version=VERSION,projection_sha256=projection['sha256'],parent_report_sha256=original['sha256'],
        resolution_sha256=projection['resolution_sha256'],replaced_targets=projection['replaced_targets'],
        claim_resolutions=projection.get('claim_resolutions',{}),
        native_execution_verified=False,independent_calculation_verified=False,formal_report_verified=False,
        program_fixture=program_fixture,production_import_allowed=False)
    result['sha256']=digest({k:v for k,v in result.items() if k!='sha256'})
    return result
