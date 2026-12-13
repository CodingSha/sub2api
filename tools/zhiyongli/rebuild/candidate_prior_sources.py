"""既有报告只提供当前冻结原文的位置导航，不继承事实主张、归属或分数。"""
import hashlib
import json
from pathlib import Path
import zlib

from . import candidate_wire
from .evidence import Evidence
from .inventory import save, file_fingerprint
from .timeline import digest

VERSION='zhiyongli-prior-source-locations-20261207.1'
NOTE='prior-source-hints.json'


def prepare(directory, report_path, manifest_path):
    directory,report_path,manifest_path=map(Path,(directory,report_path,manifest_path))
    target=directory/NOTE
    if target.exists():raise ValueError('不能覆盖已登记的取证位置索引')
    report=json.loads(report_path.read_text());original=json.loads(manifest_path.read_text())
    before={str(p.resolve()):file_fingerprint(p)['sha256'] for p in (report_path,manifest_path)}
    if (report.get('sha256')!=digest({k:v for k,v in report.items() if k!='sha256'})
            or original.get('case_id')!=digest({k:v for k,v in original.items() if k!='case_id'})
            or report.get('source',{}).get('case_id')!=original['case_id']
            or str(report.get('source',{}).get('user_id'))!=str(original['user_id'])):
        raise ValueError('既有报告与原冻结来源身份不符')
    evidence=Evidence(directory);windows=[];seen=set();bodies={}
    try:
        current=evidence.manifest
        original_case=current.get('source_relocation',{}).get('original_case_id',current['case_id'])
        if (original_case!=original['case_id'] or current['records']!=original['records']
                or str(current['user_id'])!=str(original['user_id'])
                or current['period']!=original['period'] or current['period']!=report['period']):
            raise ValueError('取证位置只能用于同人、同周期、同一完整冻结来源')
        for group,task in enumerate(report['tasks'],1):
            refs=list(dict.fromkeys([*task['goal_refs'],*task['outcome_refs'],
                *(key for fact in task['process'] for key in fact['refs'])]))
            for key in refs:
                proof=report['citations'][key]['proof'];row=evidence._row(proof['event_id'])
                if proof.get('body_sha256')!=row['body_sha256']:
                    raise ValueError('既有引用的当前正文已变动')
                if row['body_sha256'] not in bodies:
                    raw=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(row['body_sha256'],)).fetchone()[0])
                    if hashlib.sha256(raw).hexdigest()!=row['body_sha256']:raise ValueError('当前正文摘要不符')
                    bodies[row['body_sha256']]=raw.decode()
                body=bodies[row['body_sha256']]
                if proof.get('quote') is not None:
                    lo,hi=proof['start'],proof['end']
                    if (type(lo) is not int or type(hi) is not int or not 0<=lo<hi<=len(body)
                            or body[lo:hi]!=proof['quote']):
                        raise ValueError('既有原文引用与当前坐标不符')
                else:lo,hi=0,min(len(body),600)
                spans=[(lo,hi,False)]
                if row['kind']=='tool_result' and body:spans.append((max(0,len(body)-600),len(body),True))
                for lo,hi,tail in spans:
                    for start in range(lo,max(lo+1,hi),6000):
                        end=min(hi,start+6000);signature=(group,row['id'],start,end)
                        if signature in seen:continue
                        seen.add(signature)
                        windows.append(dict(prior_group=group,event_id=evidence.reverse[row['id']],
                                            start=start,end=end,execution_tail=tail))
        value=dict(version=VERSION,case_id=current['case_id'],origin_files=before,
                   origin_report_sha256=report['sha256'],windows=windows)
        value['sha256']=digest(value)
        if any(file_fingerprint(Path(p))['sha256']!=sha for p,sha in before.items()):
            raise ValueError('取证位置索引生成期间原件发生变化')
        save(target,value)
        return dict(available=True,source_windows=len(windows),inherited_scores=False)
    finally:evidence.close()


def page(directory,evidence,cursor):
    if type(cursor) is not int or cursor<0:raise ValueError('取证位置游标无效')
    path=Path(directory)/NOTE
    if not path.exists():
        return dict(available=False,records=[],next_cursor=None,
                    limitation='没有已登记的位置索引，继续本轮全量导航与检索，不代表来源为零。')
    value=json.loads(path.read_text())
    if (value['version']!=VERSION or value['case_id']!=evidence.manifest['case_id']
            or value['sha256']!=digest({k:v for k,v in value.items() if k!='sha256'})
            or any(file_fingerprint(Path(p))['sha256']!=sha for p,sha in value['origin_files'].items())):
        raise ValueError('既有取证位置索引或原件已改变')
    windows=value['windows'];records=[];groups=set();index=cursor
    result=dict(available=True,records=[],prior_groups=[],next_cursor=None,total_source_windows=len(windows),
        prior_report_sha256=value['origin_report_sha256'],
        limitation='旧报告只给当前原文位置，不提供旧事实、归属、判断或分数；旧分组不是当前任务。须重新判断实际目标、主体与阶段，仍须完成全部正文导航、反证与独立复核。')
    for index in range(cursor,len(windows)):
        window=windows[index];next_groups=groups|{window['prior_group']}
        if len(next_groups)>2:break
        record=dict(evidence.read(window['event_id'],window['start'],max(1,window['end']-window['start'])),
                    prior_group=window['prior_group'])
        if window['execution_tail']:record['execution_tail']=True
        candidate=dict(result,records=records+[record],prior_groups=sorted(next_groups),
                       next_cursor=index+1 if index+1<len(windows) else None)
        if len(json.dumps(candidate_wire.encode(candidate),ensure_ascii=False).encode())>22000:break
        result=candidate;records=result['records'];groups=next_groups
    if cursor<len(windows) and not records:raise ValueError('单条取证位置超过容量，保持技术未完成')
    return result
