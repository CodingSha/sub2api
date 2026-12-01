"""一次性修正已完成候选中的明确Agent消息归属；冻结其余判断及累计预算。"""
import copy
import json
from pathlib import Path
import shutil
import zlib

from .evidence import Evidence
from .execution import audit
from .inventory import save,file_fingerprint
from .task_index import agent_envelope


def prepare(parent,directory):
    parent=Path(parent);directory=Path(directory)
    if directory.exists():raise ValueError('本次归属修订已经建立，不能再次执行')
    if (parent/'task-attribution-revision.json').exists():raise ValueError('Agent封套归属只允许修订一次')
    ledger=audit(parent)
    if not ledger['ready_for_semantic_review'] or ledger['unknown_requests'] or ledger['known_failures']:
        raise ValueError('归属修订只接受完整已知终态，不重发未知请求')
    original=json.loads((parent/'task-agent-staged.json').read_text());revised=copy.deepcopy(original)
    evidence=Evidence(parent);bad=set();affected=set()
    try:
        for attr in revised['analysis']['input_attributions']:
            row=evidence._row(attr['event_id'])
            body=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',
                (row['body_sha256'],)).fetchone()[0]).decode()
            if agent_envelope(body) and attr['kind'] in {'person_instruction','provided_material','mixed'}:
                bad.add(attr['event_id']);attr.update(kind='agent_control',reason='明确的Agent消息封套，不是本人输入。')
        if not bad:raise ValueError('没有需要修订的明确Agent消息，不另开评审')
        bad_facts=set()
        for task in revised['analysis']['tasks']:
            if task['goal_refs'] and all(ref['event_id'] in bad for ref in task['goal_refs']):task['goal_state']='inferred'
            for fact in task['process']:
                if fact['subject'] in {'person_instruction','submitted_material'} and any(ref['event_id'] in bad for ref in fact['refs']):
                    bad_facts.add(fact['id']);fact.update(subject='background',evidence_stage='background',text='其他Agent的消息，内容保留为背景，不能作为本人行为。')
        for item in revised['items']:
            if any(set(claim['fact_ids'])&bad_facts for claim in item['assessments']):affected.add(item['item_code'])
        revised['items']=[item for item in revised['items'] if item['item_code'] not in affected]
    finally:evidence.close()
    state=json.loads((parent/'run-state.json').read_text())
    used=state['cumulative_requests']
    if used>=state['request_limit']:raise ValueError('原请求额度已用完，不提高额度修订')
    names=['manifest.json','task-index.json','task-index.sqlite','task-agent-staged.json','run-state.json',
        'implementation-manifest.json','submitted.json','validation.json']
    files={name:file_fingerprint(parent/name)['sha256'] for name in names}
    if (parent/'resume-parent.json').exists():files['resume-parent.json']=file_fingerprint(parent/'resume-parent.json')['sha256']
    for folder in ('reads','exposures'):
        for path in (parent/folder).glob('*.json'):files[str(path.relative_to(parent))]=file_fingerprint(path)['sha256']
    directory.mkdir(mode=0o700)
    for name in ('manifest.json','task-index.json','task-index.sqlite'):shutil.copyfile(parent/name,directory/name)
    for folder in ('reads','exposures'):
        (directory/folder).mkdir(mode=0o700)
        for path in (parent/folder).glob('*.json'):shutil.copyfile(path,directory/folder/('inherited-'+path.name))
    save(directory/'task-agent-staged.json',revised)
    save(directory/'task-attribution-revision.json',dict(parent=str(parent),kind='agent_envelope_origin_v1',
        source_ids=sorted(bad),affected_items=sorted(affected),maximum_attempts=1,unchanged_items=[row['item_code'] for row in revised['items']]))
    save(directory/'resume-parent.json',dict(directory=str(parent.resolve()),files=files,cumulative_requests=used,
        resume_count=1,budget_revision_count=0,reason='明确Agent消息归属修订；只重评受影响项，冻结其他分项，沿用80次原累计预算。'))
    return dict(affected_items=sorted(affected),cumulative_requests=used)
