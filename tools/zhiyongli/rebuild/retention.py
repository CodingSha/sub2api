"""清除已被替代且无引用的准备目录；正式报告、恢复链与活跃任务始终保留。"""
import argparse
from collections import deque
from contextlib import ExitStack
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time

from .inventory import save
from .replay_scheduler import local_lock, ExecutionSlotBusy
from .timeline import digest
from .worktime import VERSION, TZ

ROOTS = (Path('/state'), Path('/data/zhiyongli/state/pmje24'))
BUCKET = re.compile(r'(week|month)-(\d{4}-\d{2}-\d{2})-r([1-9]\d*)-'+re.escape(VERSION)+r'(-plan[0-9a-f]{16})?')
FACT = re.compile(r'(week|month)-\d{4}-\d{2}-\d{2}\.json')
META = ('manifest.json', 'production-state.json', 'resume-parent.json', 'closure-reuse.json',
        'finish-replay.json', 'fact-revision-parent.json', 'review-inheritance.json', 'derived-period.json')


def read(path):
    if path.is_symlink():raise ValueError('清理元数据不能是符号链接')
    return json.loads(path.read_text())


def boundary(root):
    root=Path(root).absolute()
    if root not in ROOTS or root.is_symlink() or root.resolve()!=root:
        raise ValueError('清理只允许已登记的智用力状态目录')
    for name in ('preparation','jobs','facts','source-cache','maintenance','control','repairs'):
        path=root/name
        if path.is_symlink():raise ValueError('智用力清理目录不能重定向')
    return root


def owned(root,path):
    """不接受目录本身或任一中间层的符号链接；不允许越出唯一状态目录。"""
    path=Path(path).absolute()
    relative=path.relative_to(root)
    current=root
    for part in relative.parts:
        current=current/part
        if current.is_symlink():raise ValueError('清理目标或引用包含符号链接')
    if path.resolve()!=path:raise ValueError('清理路径不规范')
    return path


def reference(root,value):
    if isinstance(value,str) and value.startswith('/'):
        path=Path(value)
        if str(path)=='/state' or str(path).startswith('/state/'):
            path=root/path.relative_to('/state')
        if path==root or root in path.parents:return owned(root,path)
    return None


def references(root,value):
    if isinstance(value,dict):
        for key,item in value.items():
            yield from references(root,key);yield from references(root,item)
    elif isinstance(value,list):
        for item in value:yield from references(root,item)
    else:
        path=reference(root,value)
        if path is not None:yield path


def candidates(root):
    result={}
    for bucket in (root/'preparation').iterdir() if (root/'preparation').exists() else ():
        match=BUCKET.fullmatch(bucket.name)
        if not match:continue
        owned(root,bucket)
        for directory in bucket.iterdir():
            if not directory.name.isdecimal():continue
            owned(root,directory)
            manifest_path=directory/'manifest.json';control=directory/'production-state.json'
            if not manifest_path.exists() or not control.exists():continue
            manifest=read(manifest_path);identity=dict(manifest);signature=identity.pop('case_id')
            if digest(identity)!=signature:raise ValueError('准备目录冻结范围签名不符')
            if str(manifest['user_id'])!=directory.name or manifest['period']['start'][:10]!=match[2]:
                raise ValueError('准备目录身份不符')
            if manifest['period'].get('worktime_scope',{}).get('version')!=VERSION:continue
            result[directory]=dict(completed=read(control).get('state')=='completed',case_id=signature)
    return result


def memory_roots(root):
    seeds=set();expired_facts=[]
    # 与生产cached()相同，每人保留最近三份事实入口；旧入口只是复用缓存，不是历史评分。
    for person in (root/'facts').iterdir() if (root/'facts').exists() else ():
        owned(root,person)
        if not person.is_dir() or not person.name.isdecimal():continue
        paths=list(person.glob('*.json'))
        if any(not FACT.fullmatch(p.name) for p in paths):raise ValueError('未识别的事实缓存入口，停止回收')
        files=sorted(paths,key=lambda p:owned(root,p).stat().st_mtime,reverse=True)
        for index,path in enumerate(files):
            owned(root,path);value=read(path)
            if index<3:seeds.add(reference(root,value['directory']))
            else:expired_facts.append(path)
    return seeds,expired_facts


def ongoing_roots(root,items):
    seeds=set();active=set()
    # 正式周/月报告全部保留，含其依赖的原准备、恢复、封口和程序收尾记录。
    for job in (root/'jobs').iterdir() if (root/'jobs').exists() else ():
        owned(root,job)
        if job.is_dir():
            seeds.add(job)
            if not (job/'production-state.json').exists() or read(job/'production-state.json').get('state')!='completed':active.add(job)
    for path,item in items.items():
        if not item['completed']:seeds.add(path);active.add(path)
    # 收集途中还没有production-state的目录也可能已使用上次准备事实。
    for bucket in (root/'preparation').iterdir() if (root/'preparation').exists() else ():
        if not BUCKET.fullmatch(bucket.name):continue
        owned(root,bucket)
        for path in bucket.iterdir():
            owned(root,path)
            if path.name.isdecimal() and path.is_dir() and path not in items:seeds.add(path);active.add(path)
    return seeds,active


def queue_roots(root,items):
    seeds=set();active=set();queue=read(root/'preparation-queue.json')
    # 队列最新轮次与待续作业总是保留，不能拿完成时间代替依赖判断。
    for key,entry in queue.items():
        match=re.fullmatch(r'(week|month)-(\d{4}-\d{2}-\d{2})-(\d+)-'+re.escape(VERSION)+r'(-plan[0-9a-f]{16})?',key)
        if not match:continue
        if entry.get('pending_directory'):
            target=reference(root,entry['pending_directory']);seeds.add(target)
            expected=root/'preparation'/f'{match[1]}-{match[2]}-r{entry["pending_round"]}-{VERSION}{match[4] or ""}'/match[3]
            if target!=expected:raise ValueError('队列待续目录与周期身份不符')
            if target not in items or not items[target]['completed']:active.add(target)
        if entry.get('completed_round'):
            seeds.add(root/'preparation'/f'{match[1]}-{match[2]}-r{entry["completed_round"]}-{VERSION}{match[4] or ""}'/match[3])
    return seeds,active


def plan(root):
    root=boundary(root);items=candidates(root);seeds,active=queue_roots(root,items)
    memory,expired_facts=memory_roots(root);seeds.update(memory)
    extra,ongoing=ongoing_roots(root,items);seeds.update(extra);active.update(ongoing)
    if None in seeds:raise ValueError('活动作业引用不在智用力状态目录内')
    pending=deque(seeds);visited=set();protected=set()
    while pending:
        path=owned(root,pending.popleft())
        # 引用的是文件或某个attempt时，同时保护其整个准备目录。
        for parent in [path,*path.parents]:
            if parent in items:
                protected.add(parent)
                if parent!=path and parent not in visited:pending.append(parent)
            if parent==root:break
        if path in visited:continue
        if not path.exists():raise ValueError('活动清理依赖缺失，停止本次回收')
        visited.add(path)
        if path.is_file():continue
        names=list(META)
        if any(path==ancestor or ancestor in path.parents for ancestor in active):names.append('prior-task-memory.json')
        for name in names:
            source=path/name
            if source.exists():
                for target in references(root,read(source)):
                    # 原始文件的路径仍保护其所在准备目录；只解析固定的依赖元数据。
                    pending.append(target if target.is_dir() else target.parent)
        attempts=path/'attempts'
        if attempts.exists():
            owned(root,attempts)
            for child in attempts.iterdir():
                owned(root,child)
                if child.is_dir():pending.append(child)
    removable=[str(path) for path,item in items.items() if item['completed'] and path not in protected]
    return dict(version=1,at=time.time(),removable=sorted(removable),protected=len(protected),
                expired_facts=[str(path) for path in expired_facts],cases={str(p):v['case_id'] for p,v in items.items()})


def collect_cache(root):
    # 只有缓存这一个硬链接、已无任务快照引用的对象才能回收；不读写AIHub原始库。
    removed=0
    cache=root/'source-cache';database=cache/'source-index.sqlite'
    if database.exists():
        for suffix in ('','-wal','-shm','-journal'):owned(root,Path(str(database)+suffix))
        owned(root,cache/'objects')
        with sqlite3.connect(database) as db:
            for path in (cache/'objects').glob('*.json'):
                owned(root,path)
                if re.fullmatch(r'[0-9a-f]{64}\.json',path.name) and path.stat().st_nlink==1:
                    db.execute('DELETE FROM revisions WHERE object_sha=?',(path.stem,));db.commit()
                    path.unlink();removed+=1
    return removed


def retirement(directory,case_id):
    """删冗余目录前留下来源摘要与请求计数，不能把回收误认为从未执行。"""
    paths=[directory/'run-state.json',*(directory/'attempts').glob('*/run-state.json')]
    return dict(directory=str(directory),case_id=case_id,
                requests_sent=sum(read(path).get('requests',0) for path in paths if path.exists()))


def cleanup(root, *, apply=False, worker_lock_held=False):
    root=boundary(root)
    # Worker在任务之间调用；外部只读预览也不得和模型执行并发。
    with ExitStack() as locks:
        if apply and not worker_lock_held:locks.enter_context(local_lock(root/'control/worker.lock'))
        locks.enter_context(local_lock(root/'control/model-slot.lock'))
        result=plan(root);result.update(apply=apply,removed=[],retired=[],removed_bytes=0,cache_objects_removed=0)
        if not apply:return result
        # 先核对所有候选子目录无链接，再做任何删除，防止误删其他应用文件。
        for value in result['removable']:
            directory=owned(root,value)
            for base,folders,files in os.walk(directory,followlinks=False):
                for name in folders+files:owned(root,Path(base)/name)
        folder=owned(root,root/'maintenance/retention');folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        today=datetime.now(TZ).date();receipt=owned(root,folder/(str(today)+'.json'))
        history=read(receipt) if receipt.exists() else dict(version=1,runs=[])
        entry={key:value for key,value in result.items() if key!='cases'}
        history['runs'].append(entry);save(receipt,history)
        for value in result['expired_facts']:owned(root,value).unlink()
        for value in result['removable']:
            directory=owned(root,value)
            if read(directory/'manifest.json')['case_id']!=result['cases'][value]:raise ValueError('准备目录已改变')
            result['retired'].append(retirement(directory,result['cases'][value]));entry.update({k:v for k,v in result.items() if k!='cases'});save(receipt,history)
            result['removed_bytes']+=sum((Path(base)/name).stat().st_size for base,_,files in os.walk(directory) for name in files)
            shutil.rmtree(directory);result['removed'].append(value)
        result['cache_objects_removed']=collect_cache(root)
        result.pop('cases')
        entry.update(result);save(receipt,history)
        for path in folder.glob('????-??-??.json'):
            if path.name[:10]<(today-timedelta(days=30)).isoformat():owned(root,path).unlink()
        save(root/'retention-status.json',dict(at=time.time(),state='completed',removed=len(result['removed']),
            removed_bytes=result['removed_bytes'],cache_objects_removed=result['cache_objects_removed'],
            byte_basis='移除文件逻辑字节，硬链接不重复承诺实际释放空间'))
        return result


def maintain(root, *, force=False):
    """既有Worker的轻量维护；十分钟内不重复扫描，失败留痕且不阻断评分。"""
    root=boundary(root);status=owned(root,root/'retention-status.json')
    try:
        previous=read(status) if status.exists() else {}
        if not force and time.time()-previous.get('at',0)<600:return
        cleanup(root,apply=True,worker_lock_held=True)
    except ExecutionSlotBusy:return
    except Exception as error:
        save(status,dict(at=time.time(),state='failed',error_type=type(error).__name__,reason=str(error)))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state',type=Path,required=True);parser.add_argument('--apply',action='store_true')
    args=parser.parse_args();print(json.dumps(cleanup(args.state,apply=args.apply),ensure_ascii=False))
