"""仅重放Pi已记录的收尾调用；不新增模型请求、不改已存判断或原执行状态。"""
import json
from pathlib import Path
import tempfile

from .inventory import file_fingerprint, save
from .timeline import digest

NOTE='finish-replay.json'


def read(path):return json.loads(path.read_text())


def provenance(parent):
    """每级原始请求须有已知回执，所选收尾参数来自最近一次真实模型输出。"""
    from .execution import audit
    from .production_runner import producer_alive
    current=Path(parent).resolve();seen=set();chain=[];call=None;abandoned=set()
    while True:
        if current in seen:raise ValueError('收尾继承形成循环')
        seen.add(current)
        state=read(current/'run-state.json')
        if state.get('producer_pid') and producer_alive(state['producer_pid'],current):raise ValueError('原Pi仍在执行')
        ledger=audit(current,persist=False)
        unknown={str(row['number']) for row in ledger['requests'] if row['status']=='unknown'}
        if ledger['runtime']!='pi' or ledger['runtime_version']!='1.6.1' or ledger['issues'] or unknown-abandoned:
            raise ValueError('原执行回执未知或不完整，不能重放收尾')
        for n in range(state['requests'],0,-1):
            payload=read(current/f'request-{n}.json')['payload']
            if payload.get('model')!='deepseek-v4.1-flash-local' or (payload.get('reasoning_effort') or payload.get('reasoning',{}).get('effort'))!='high':
                raise ValueError('原请求模型或推理强度不符')
            # 继承合同已明确放弃的未知结果仍是未知，不采用其内容或收尾参数。
            if str(n) in unknown:continue
            response=read(current/f'response-{n}.json')
            for block in reversed(response.get('content',[])):
                if call is None and block.get('type')=='toolCall' and block.get('name')=='finish_analysis':
                    call=dict(directory=str(current),response=f'response-{n}.json',arguments=block['arguments'])
        files={path.name:file_fingerprint(path)['sha256'] for path in current.glob('*.json')
               if path.name in {'run-state.json','execution-budget.json','task-agent-staged.json','pending-task-facts.json','resume-parent.json','implementation-manifest.json'}
               or path.name.startswith(('request-','response-','http-'))}
        chain.append(dict(directory=str(current),files=files))
        inherited=current/'resume-parent.json'
        if not inherited.exists():break
        inherited_note=read(inherited)
        abandoned=set(map(str,inherited_note.get('abandoned_uncommitted_requests',[])))
        current=Path(inherited_note['directory']).resolve()
    if call is None:raise ValueError('没有已记录的模型收尾调用')
    # 后续尝试可以处置退回事实，但不能把旧摘要套给已重评或重写的任务。
    if digest(read(Path(call['directory'])/'task-agent-staged.json'))!=digest(read(Path(parent)/'task-agent-staged.json')):
        raise ValueError('收尾之后已存判断发生变化，不能沿用旧收尾参数')
    return dict(chain=chain,call=call,cumulative_requests=read(Path(parent)/'run-state.json').get('cumulative_requests',
        read(Path(parent)/'run-state.json').get('resume_requests',0)+read(Path(parent)/'run-state.json')['requests']))


def prepare(parent,target):
    from .production_runner import _prepare_recovery
    from .quality_agent import dispatch
    from .quality_rule import ITEM_CODES
    parent=Path(parent).resolve();target=Path(target).resolve()
    if target.exists():return verify(target)
    native=read(parent/'run-state.json')
    if native['state']=='completed' or (parent/'submitted.json').exists():raise ValueError('已有完成候选，不重放')
    staged=read(parent/'task-agent-staged.json')
    if {item['item_code'] for item in staged['items']}!=set(ITEM_CODES):raise ValueError('八项尚未保存')
    proof=provenance(parent)
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tempfile.TemporaryDirectory(prefix='.finish-replay-',dir=target.parent) as temporary:
        directory=Path(temporary)
        # 收尾重放重新记录当前程序实现；不把父目录的冻结实现快照当作本次实现。
        _prepare_recovery(parent,directory,0,proof['cumulative_requests'],native,True,False)
        # 没有新Pi启动；实现摘要明确指向此次程序收尾代码。
        implementation={p.name:file_fingerprint(p)['sha256'] for p in Path(__file__).parent.iterdir()
                        if p.suffix in {'.py','.cjs','.mjs','.json'} and p.is_file()}
        save(directory/'implementation-manifest.json',dict(files=implementation))
        dispatch(directory,'quality_finish',proof['call']['arguments'])
        if read(directory/'task-agent-staged.json')!=staged:raise ValueError('程序收尾改变了模型判断')
        proof.update(kind='recorded_finish_replay_v1',parent=str(parent),new_model_requests=0,
                     candidate_sha256=digest(read(directory/'submitted.json')),
                     report_sha256=read(directory/'report.json')['sha256'],
                     files={str(path.relative_to(directory)):file_fingerprint(path)['sha256'] for path in directory.rglob('*.json')})
        save(directory/NOTE,proof)
        directory.rename(target)
    return verify(target)


def verify(directory):
    directory=Path(directory);note=read(directory/NOTE)
    if note['kind']!='recorded_finish_replay_v1' or note['new_model_requests']!=0 or (directory/'run-state.json').exists():
        raise ValueError('收尾重放不能隐藏新模型执行')
    for row in [*note['chain'],dict(directory=str(directory),files=note['files'])]:
        for name,signature in row['files'].items():
            if file_fingerprint(Path(row['directory'])/name)['sha256']!=signature:raise ValueError('收尾重放原始记录已改变')
    parent=Path(note['parent'])
    actual=provenance(parent)
    if any(actual[key]!=note[key] for key in ['chain','call','cumulative_requests']):raise ValueError('收尾调用与原账簿不符')
    candidate=read(directory/'submitted.json');report=read(directory/'report.json')
    if digest(candidate)!=note['candidate_sha256'] or candidate['summary']!=note['call']['arguments']['summary']:
        raise ValueError('收尾候选与模型原始调用不符')
    if report['sha256']!=note['report_sha256'] or report['sha256']!=digest({k:v for k,v in report.items() if k!='sha256'}):
        raise ValueError('收尾报告签名不符')
    return report
