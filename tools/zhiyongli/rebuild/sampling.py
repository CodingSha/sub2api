"""从完整周期中固定抽取有界工作片段；保留总体与每次来源，不把抽样称为全量评审。"""
from collections import OrderedDict
from datetime import date,timezone,timedelta
import copy
import json
from pathlib import Path
import zlib

from .evidence import Evidence,freeze_records
from .inventory import save,timestamp
from .timeline import digest


VERSION='zhiyongli-representative-process-sampling-20261129.2'


CONTROL_PREFIXES=(
    'Generate the session title from this JSON', 'Update the session title from this JSON',
    'Time sampled while preparing turn ', 'Current runtime context.',
    'You are now acting as a compaction engine ', '[model changed:',
    '<teammate-message', '<task-notification', '<system-reminder',
    'Team message from ', 'assistant:',
    'Agent session-',
)


def control_navigation_hint(body):
    """只降低已识别包装的选材优先级，不据此判定作者或排除评分来源。"""
    return body.lstrip().startswith(CONTROL_PREFIXES)


def choose_windows(buckets,*,window_limit,input_limit,seed,monthly):
    """按日期/周分散选材；文本长度仅用于选取可读窗口，不作为表现或档位依据。"""
    proposals=[]
    for key,groups in buckets.items():
        inputs=[index for index,group in enumerate(groups) if group['inputs']]
        anchors=[index for index in inputs if len(groups[index]['inputs'])<=input_limit]
        if not anchors:continue
        def priority(index):
            rows=groups[index]['inputs']
            readable=sum(not row['control_hint'] and 12<=row['chars']<=2000 for row in rows)
            return (-readable,digest([seed,groups[index]['request_row']]))
        anchor=min(anchors,key=priority);position=inputs.index(anchor)
        start=finish=position;count=len(groups[anchor]['inputs'])
        if position and count+len(groups[inputs[position-1]]['inputs'])<=input_limit:
            start-=1;count+=len(groups[inputs[start]]['inputs'])
        while finish+1<len(inputs) and count+len(groups[inputs[finish+1]]['inputs'])<=input_limit:
            finish+=1;count+=len(groups[inputs[finish]]['inputs'])
        left=inputs[start];right=inputs[finish+1] if finish+1<len(inputs) else len(groups)
        if left and not groups[left-1]['inputs']:left-=1
        selected=groups[left:right]
        proposals.append(dict(bucket=key,date=key[1],groups=selected,inputs=count,
            signature=digest([row['body_sha256'] for group in selected for row in group['inputs']]),
            readable=-priority(anchor)[0],tie=digest([seed,key,anchor])))
    chosen=[];used=set();signatures=set()
    for row in sorted(proposals,key=lambda row:(-row['readable'],row['tie'])):
        # 整月优先覆盖不同周，周评优先覆盖不同日期；不足时再补其他会话片段。
        day=date.fromisoformat(row['date']);stratum=(day.isocalendar()[:2] if monthly else row['date'])
        if stratum in used or row['signature'] in signatures:continue
        chosen.append(row);used.add(stratum);signatures.add(row['signature'])
        if len(chosen)==window_limit:break
    if len(chosen)<window_limit:
        for row in sorted(proposals,key=lambda row:(-row['readable'],row['tie'])):
            if row not in chosen and row['signature'] not in signatures:
                chosen.append(row);signatures.add(row['signature'])
            if len(chosen)==window_limit:break
    return sorted(chosen,key=lambda row:(row['date'],row['groups'][0]['request_row']))


def prepare(population,output,*,monthly=False,window_limit=None,input_limit=4,control_hint_ids=()):
    """冻结抽样方案与实际原文；方案一旦存在不因评分高低重选。"""
    population=Path(population);output=Path(output)
    window_limit=window_limit or (4 if monthly else 2)
    if type(window_limit) is not int or not 1<=window_limit<=4 or type(input_limit) is not int or not 1<=input_limit<=4:
        raise ValueError('交付抽样最多4个片段，每片最多4个候选输入')
    if output.exists():raise ValueError('抽样范围已存在，不能自动重选材料')
    evidence=Evidence(population);controls=set(control_hint_ids)
    try:
        if not evidence.manifest.get('period'):raise ValueError('抽样总体须为已冻结的真实周期')
        buckets=OrderedDict();candidate_count=0
        for alias,event_id in evidence.aliases.items():
            row=evidence._row(alias);day=timestamp(row['captured_at']).astimezone(timezone(timedelta(hours=8))).date().isoformat()
            key=(row['session_id'] if row['session_id'] is not None else 'request:'+str(row['request_row']),day)
            groups=buckets.setdefault(key,OrderedDict())
            group=groups.setdefault(row['request_row'],dict(request_row=row['request_row'],event_ids=[],inputs=[]))
            group['event_ids'].append(event_id)
            if evidence._header(row)['requires_input_attribution']:
                candidate_count+=1
                body=evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(row['body_sha256'],)).fetchone()
                prefix=zlib.decompressobj().decompress(body[0],4096).decode('utf-8',errors='replace')
                group['inputs'].append(dict(event_id=event_id,body_sha256=row['body_sha256'],chars=row['chars'],
                    control_hint=event_id in controls or control_navigation_hint(prefix)))
        windows=choose_windows({key:list(value.values()) for key,value in buckets.items()},
            window_limit=window_limit,input_limit=input_limit,seed=evidence.manifest['case_id'],monthly=monthly)
        selected={event_id for window in windows for group in window['groups'] for event_id in group['event_ids']}
        if not selected:raise ValueError('没有可纳入当前有界方案的候选输入，须明确记录材料限制')
        event_ids=[event_id for event_id in evidence.allowed if event_id in selected]
        manifest=freeze_records(Path(evidence.manifest['timeline']),output,str(evidence.manifest['user_id']),event_ids,
                                interaction_policy=evidence.manifest.get('interaction_policy'))
        summary=dict(version=VERSION,population_case_id=evidence.manifest['case_id'],
            population_manifest_sha256=digest(evidence.manifest),population_records=len(evidence.allowed),
            population_candidate_inputs=candidate_count,selected_records=len(manifest['records']),
            selected_candidate_inputs=sum(window['inputs'] for window in windows),
            navigation_policy='downrank_known_control_wrappers_only',
            window_limit=window_limit,input_limit=input_limit,
            windows=[dict(date=window['date'],session_id=window['bucket'][0],
                          request_rows=[group['request_row'] for group in window['groups']],
                          candidate_inputs=window['inputs']) for window in windows],
            limitation='本报告依据按日期与来源连续性抽取的代表性工作片段，不代表逐条审核所有记录；原始总体保留，片段数不等于任务数或表现次数。')
        summary['sha256']=digest(summary)
        manifest.update(period=copy.deepcopy(evidence.manifest['period']),sampling=summary,
            limitation=summary['limitation'])
        manifest['case_id']=digest({key:value for key,value in manifest.items() if key!='case_id'})
        save(output/'manifest.json',manifest)
        save(output/'sampling-plan.json',dict(population=str(population.resolve()),sampling=summary))
        return manifest
    finally:evidence.close()
