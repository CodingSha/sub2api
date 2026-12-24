"""冻结有界阅读范围、交付原文并核对实际读过的引文；不替代语义评审。"""
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import zlib

from .inventory import save,timestamp
from .timeline import digest, source_flag
from .projection import open_timeline, identity as timeline_identity
from .interactions import POLICY as INTERACTION_POLICY, question_response


VERSION = 'zhiyongli-evidence-20261127.1'
MAX_RESULT_BYTES = 24000


def source_contract_compatibility(original,target):
    """只有逐记录的实际解释完全相同时才复用旧事实；问答通道变化不能继承。"""
    if original.manifest['timeline']!=target.manifest['timeline'] or not set(original.allowed)<=set(target.allowed):
        raise ValueError('来源身份或范围不对应，不能核对解释等价性')
    def header(evidence,event_id):
        value=evidence._header(evidence._row(event_id));value.pop('event_id')
        if 'human_interaction' in value:
            value['human_interaction']=dict(value['human_interaction'],
                call_event_id=evidence.aliases[value['human_interaction']['call_event_id']])
        return value
    checked=[]
    for event_id in original.allowed:
        before,after=header(original,event_id),header(target,event_id)
        if before!=after:raise ValueError('来源解释已改变，不能把旧归属静默提升为新本人证据')
        checked.append([event_id,before])
    return dict(version='source-interpretation-equivalence-20261129.1',parent_case_id=original.manifest['case_id'],
        target_case_id=target.manifest['case_id'],records=len(checked),headers_sha256=digest(checked),
        old_policy=original.manifest.get('interaction_policy'),new_policy=target.manifest.get('interaction_policy'))


def freeze_records(timeline,directory,user_id,event_ids,*,interaction_policy=None):
    """冻结明确列出的同人来源，供有界导航与来源路由使用，不把来源选择当成任务。"""
    if not event_ids or len(event_ids)!=len(set(event_ids)):raise ValueError('须明确选择非空且不重复的来源编号')
    snapshot=[]
    with closing(open_timeline(timeline)) as db:
        version=timeline_identity(db)['parser'];requests=set()
        for event_id in event_ids:
            row=db.execute('SELECT id,revision,body_sha256,user_id,active,request_row FROM events WHERE id=?',(event_id,)).fetchone()
            if row is None or row[3]!=user_id or not row[4]:raise ValueError('来源选择跨人、失效或不存在')
            snapshot.append(dict(event_id=row[0],revision=row[1],body_sha256=row[2]))
            requests.add(row[5])
        # 背景仅是被评调用中的声明，不能作为当前评审Agent的指令，也不增加候选行为次数。
        selected=set(event_ids)
        for request in sorted(requests):
            for row in db.execute("""SELECT id,revision,body_sha256 FROM events WHERE active=1 AND user_id=?
                AND request_row=? AND side='request' AND protocol_role IN ('system','developer') ORDER BY position""",(user_id,request)):
                if row[0] not in selected:
                    snapshot.append(dict(event_id=row[0],revision=row[1],body_sha256=row[2]));selected.add(row[0])
    value=dict(version=VERSION,timeline_version=version,timeline=str(timeline.resolve()),user_id=user_id,
        session_id=None,selection='explicit_records',target_event_ids=event_ids,records=snapshot,
        limitation='仅为同人明确来源的有界分区，不是任务或完整周期；记录时间及协议角色不证明本人归属。')
    if interaction_policy is not None:
        if interaction_policy!=INTERACTION_POLICY:raise ValueError('未登记的问答来源合同')
        value['interaction_policy']=interaction_policy
    value['case_id']=digest(value)
    directory.mkdir(parents=True,exist_ok=False,mode=0o700);save(directory/'manifest.json',value)
    return value


def freeze(timeline, directory, user_id, session_id):
    """会话只作来源分区，不自动视为一个任务或完整工作过程。"""
    directory.mkdir(parents=True, exist_ok=False, mode=0o700)
    with closing(open_timeline(timeline)) as db:
        version=timeline_identity(db)['parser']
        rows = db.execute('''SELECT id,revision,body_sha256 FROM events WHERE active=1 AND user_id=?
            AND session_id=? ORDER BY at_epoch,request_row,CASE side WHEN 'request' THEN 0 ELSE 1 END,
            frame_index,position''', (user_id, session_id)).fetchall()
    if not rows:raise ValueError('没有对应的来源分区')
    snapshot = [dict(event_id=r[0], revision=r[1], body_sha256=r[2]) for r in rows]
    value = dict(version=VERSION, timeline_version=version, timeline=str(timeline.resolve()),
                 user_id=user_id, session_id=session_id, records=snapshot,
                 limitation='仅冻结该来源分区；会话不等于任务，记录齐全不证明采集完整或本人归属。')
    value['case_id'] = digest(value)
    save(directory/'manifest.json', value)
    return value


def freeze_period(timeline,source,directory,user_id,start,end,excluded_service_key_ids,*,interaction_policy=None,worktime_scope=None,through=None):
    """冻结个人周期来源；服务Key按明确配置排除，原始索引及所属员工均保留。"""
    a,b=timestamp(start),timestamp(end)
    if a is None or b is None or a>=b:raise ValueError('周期范围须为明确带时区的起止时刻')
    if not excluded_service_key_ids or any(type(key) is not int or key<=0 for key in excluded_service_key_ids):
        raise ValueError('须明确评审服务Key排除范围')
    keys=sorted(set(excluded_service_key_ids))
    with closing(open_timeline(timeline)) as db:
        identity=json.loads(db.execute("SELECT value FROM settings WHERE key='identity'").fetchone()[0])
        if identity['source']!=str(source.resolve()):raise ValueError('时间线与来源索引身份不匹配')
        db.execute('ATTACH DATABASE ? AS origin',('file:'+str(source.resolve())+'?mode=ro',))
        placeholders=','.join('?' for _ in keys)
        condition='''e.active=1 AND e.user_id=? AND e.at_epoch>=? AND e.at_epoch<?
            AND coalesce(CAST(json_extract(c.metadata,'$.api_key_id') AS INTEGER),0) NOT IN ('''+placeholders+')'
        db.row_factory=sqlite3.Row
        rows=db.execute('''SELECT e.* FROM events e JOIN origin.captures c ON c.id=e.capture_id
            WHERE '''+condition+''' ORDER BY e.at_epoch,e.request_row,CASE e.side WHEN 'request' THEN 0 ELSE 1 END,
            e.frame_index,e.position''',(user_id,a.timestamp(),b.timestamp(),*keys)).fetchall()
        excluded=db.execute('''SELECT count(*) FROM origin.requests r JOIN origin.captures c ON c.id=r.capture_id
            WHERE r.user_id=? AND r.at_epoch>=? AND r.at_epoch<? AND CAST(json_extract(c.metadata,'$.api_key_id') AS INTEGER)
            IN ('''+placeholders+')',(user_id,a.timestamp(),b.timestamp(),*keys)).fetchone()[0]
        # 未知历史成员不能按同一会话或邻近条目猜时间。只排除已确认的服务Key和其他人员。
        unknown_legacy=None
        if db.execute("SELECT 1 FROM origin.sqlite_master WHERE type='table' AND name='unknown_legacy_rollup'").fetchone():
            rows_without_time=[tuple(row) for row in db.execute('''
                SELECT c.sha256,k.side,k.entry_index,k.content_sha256
                FROM origin.unknown_legacy_rollup k JOIN origin.captures c ON c.id=k.capture_id
                WHERE c.user_id=? AND coalesce(CAST(json_extract(c.metadata,'$.api_key_id') AS INTEGER),0)
                NOT IN ('''+placeholders+''') ORDER BY c.id,k.side,k.entry_index''',(user_id,*keys))]
            if rows_without_time:
                unknown_legacy=dict(count=len(rows_without_time),entries_sha256=digest(rows_without_time))
        context_only=set()
        if worktime_scope is not None:
            from .worktime import contains
            # 先用完整会话前史定位首次出现；历史正文随请求重传不是新的本人行为。
            first={};latest={};event_keys={};occurrences={}
            for row in db.execute('''SELECT * FROM events WHERE active=1 AND user_id=?
                    ORDER BY at_epoch,request_row,position''',(user_id,)):
                if row['side']!='request':continue
                group=row['session_id'] or row['request_id']
                base=(group,row['protocol_role'],row['kind'],row['call_id'],row['body_sha256'])
                occurrence=(row['request_row'],base)
                occurrences[occurrence]=occurrences.get(occurrence,0)+1
                key=(*base,occurrences[occurrence]);event_keys[row['id']]=key
                first.setdefault(key,row['at_epoch'])
                if row['actor_class']=='candidate_user':
                    latest[row['request_row']]=max(latest.get(row['request_row'],-1),row['position'])
            selected=[]
            for row in rows:
                from datetime import datetime
                from .worktime import TZ
                if not contains(worktime_scope,row['at_epoch']) or through is not None and str(datetime.fromtimestamp(row['at_epoch'],TZ).date())>through:continue
                if row['side']=='request':
                    key=event_keys[row['id']]
                    if row['position']<latest.get(row['request_row'],-1) or first[key]!=row['at_epoch']:
                        context_only.add(row['id'])
                selected.append((row['id'],row['revision'],row['body_sha256']))
            rows=selected
        else:rows=[(r['id'],r['revision'],r['body_sha256']) for r in rows]
    directory.mkdir(parents=True,exist_ok=False,mode=0o700)
    value=dict(version=VERSION,timeline_version=identity['parser'],timeline=str(timeline.resolve()),user_id=user_id,
        session_id=None,records=[dict(event_id=r[0],revision=r[1],body_sha256=r[2],
            **({'context_only':True} if r[0] in context_only else {})) for r in rows],
        period=dict(start=start,end=end,scope_kind='study_batch',excluded_service_key_ids=keys,
                    excluded_request_count=excluded,timestamp_basis='audit_capture'),
        limitation='本研究批次的期内采集分区；未证明每段都是本人行为或历史发生于本期，缺前史仍须另核。服务调用排除不排除所属员工。')
    if worktime_scope is not None:
        value['period']['worktime_scope']=worktime_scope
        value['limitation']='仅法定工作时段审计请求；历史重传只作背景。captured_at为请求记录时刻，不证明每条消息真实发生时刻。'
    if unknown_legacy:
        value['source_complete']=False
        value['unknown_legacy_rollup']=unknown_legacy
        value['limitation']+='存在无可证时间的原始聚合条目，可能落在本期；不作可评分证据，期间来源未核全。'
    if interaction_policy is not None:
        if interaction_policy!=INTERACTION_POLICY:raise ValueError('未登记的问答来源合同')
        value['interaction_policy']=interaction_policy
    value['case_id']=digest(value);save(directory/'manifest.json',value)
    return value


class Evidence:
    def __init__(self, directory):
        self.directory = Path(directory)
        if (self.directory/'derived-period.json').exists():
            from .period_reuse import verify
            verify(self.directory)
        if (self.directory/'fact-revision-parent.json').exists() or (self.directory/'review-inheritance.json').exists():
            from .fact_revision import verify
            verify(self.directory)
        if (self.directory/'resume-parent.json').exists():
            from .resume import verify
            verify(self.directory)
        self.manifest = json.loads((self.directory/'manifest.json').read_text())
        identity = dict(self.manifest); case_id = identity.pop('case_id')
        if digest(identity) != case_id:raise ValueError('冻结范围签名不符')
        self.allowed = {r['event_id']:r for r in self.manifest['records']}
        self.aliases = {'r'+str(index+1):r['event_id'] for index,r in enumerate(self.manifest['records'])}
        self.reverse = {value:key for key,value in self.aliases.items()}
        copied = (self.manifest.get('source_relocation',{}).get('version')=='zhiyongli-readonly-relocation-20261206.1'
                  and (self.directory/'candidate-policy.json').exists())
        self.db = (open_timeline(Path(self.manifest['timeline']),sealed_copy=True) if copied
                   else open_timeline(Path(self.manifest['timeline'])))
        if timeline_identity(self.db)['parser']!=self.manifest['timeline_version']:
            self.db.close();raise ValueError('冻结范围与时间线解析版本不符')
        self.db.row_factory = sqlite3.Row

    def close(self):self.db.close()

    def _receipt_state(self):
        policy=self.directory/'execution-policy.json'
        paths=sorted((self.directory/'reads').glob('*.json'))
        exposures=sorted((self.directory/'exposures').glob('*.json'))
        tracked=paths+exposures+([policy] if policy.exists() else [])
        signature=(self.manifest['case_id'],tuple((str(path),stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
                        for path in tracked for stat in [path.stat()])
                   )
        return signature,paths,exposures,policy

    @contextmanager
    def citation_validation(self):
        """一次只读校验复用回执快照，返回前复查；期间变化则整次拒绝，不能落盘。"""
        if getattr(self,'_validating_citations',False):
            yield
            return
        self._citation_records(None)
        signature=self._citation_signature
        self._validating_citations=True
        try:
            yield
        finally:
            self._validating_citations=False
            if self._receipt_state()[0]!=signature:
                raise ValueError('校验期间读取或暴露回执发生变化，拒绝本次产物')

    def _citation_records(self, alias, *, current_context=False, context_id=None):
        """独立引用立即重查；只读校验内部的快照在返回边界再次核验。"""
        if getattr(self,'_validating_citations',False):
            context_id=digest(str(self.directory.resolve())) if current_context else context_id
            index=self._context_citation_index.get(context_id,{}) if context_id is not None else self._citation_index
            return index.get(alias,[])
        signature,paths,exposures,policy=self._receipt_state()
        if getattr(self,'_citation_signature',None)!=signature:
            require=policy.exists() and json.loads(policy.read_text()).get('require_model_exposure')
            exposed=set()
            if require:
                for path in exposures:
                    proof=json.loads(path.read_text())
                    if proof.get('case_id')==self.manifest['case_id']:
                        exposed.update(proof.get('result_sha256',[]))
            records={};current_records={}
            for path in paths:
                proof=json.loads(path.read_text())
                if proof['input']['case_id']!=self.manifest['case_id'] or digest(proof['result'])!=proof['result_sha256']:
                    raise ValueError('读取回执签名不符')
                # 分歧处理的原文读取本身就是当前模型会话的工具回执。模型在同一
                # 响应批次中先读原文、再保存条件时，Pi 暴露索引可能尚未落盘；
                # 不能把已交付的裁定读取误判为“未暴露”。其他阶段仍必须走
                # 原有显式暴露合同。
                resolution_read = ((self.directory/'candidate-resolution-input.json').exists()
                                   and (path.name.startswith('candidate-resolution_sources-')
                                        or path.name.startswith('candidate-resolution_read-')))
                if require and proof['result_sha256'] not in exposed and not resolution_read:continue
                result=proof['result']
                if 'span_columns' in result or 'navigation_encoding' in result:
                    from .candidate_wire import decode
                    result=decode(result)
                pieces=[result] if proof['input']['operation']=='read' else result.get('records',[])
                context=proof['input'].get('context_directory')
                context_key=(result.get('delivery_context') if isinstance(context,str)
                             and result.get('delivery_context')==digest(context) else None)
                for piece in pieces:
                    records.setdefault(piece['event_id'],[]).append(piece)
                    if context_key is not None:
                        current_records.setdefault(context_key,{}).setdefault(piece['event_id'],[]).append(piece)
            self._citation_index=records
            self._context_citation_index=current_records
            self._citation_signature=signature
        context_id=digest(str(self.directory.resolve())) if current_context else context_id
        index=self._context_citation_index.get(context_id,{}) if context_id is not None else self._citation_index
        return index.get(alias,[])

    def _exposed(self, result_sha):
        policy = self.directory/'execution-policy.json'
        if not policy.exists() or not json.loads(policy.read_text()).get('require_model_exposure'):
            return True
        if (self.directory/'candidate-resolution-input.json').exists():
            paths=list((self.directory/'reads').glob('candidate-resolution_sources-*.json'))
            paths.extend((self.directory/'reads').glob('candidate-resolution_read-*.json'))
            for path in paths:
                if json.loads(path.read_text()).get('result_sha256') == result_sha:
                    return True
        return any(json.loads(path.read_text()).get('case_id') == self.manifest['case_id']
                   and result_sha in json.loads(path.read_text()).get('result_sha256', [])
                   for path in (self.directory/'exposures').glob('*.json'))

    def _row(self, event_id):
        event_id = self.aliases.get(event_id, event_id)
        if event_id not in self.allowed:raise ValueError('记录超出冻结人员与来源范围')
        row = self.db.execute('SELECT e.*,b.chars FROM events e JOIN bodies b ON b.sha256=e.body_sha256 WHERE id=?', (event_id,)).fetchone()
        expected = self.allowed[event_id]
        if row is None or not row['active'] or any(row[k] != expected[k] for k in ('revision','body_sha256')):
            raise ValueError('冻结范围已发生修订，不能混用旧判断')
        return row

    def _header(self, row):
        meta = json.loads(row['metadata'])
        interaction=question_response(self,row)
        result=dict(event_id=self.reverse[row['id']], protocol_role=row['protocol_role'], kind=row['kind'],
                    side=row['side'],requires_input_attribution=bool(interaction) or row['actor_class']=='candidate_user' or row['side']=='request' and row['kind']=='opaque',
                    session_id=row['session_id'],
                    actor_class=row['actor_class'], attribution='unconfirmed', placement=row['placement'],
                    captured_at=row['captured_at'], occurred_at=None, timestamp_basis='audit_capture',
                    chars=row['chars'], usable_content=bool(row['chars']) and not meta['restricted'],
                    restricted=meta['restricted'], truncated=source_flag(meta['truncated']), call_id=row['call_id'],
                    tool_name=row['tool_name'], source_issues=meta['source_problems']+meta['issues'])
        if interaction:result['human_interaction']=dict(interaction,call_event_id=self.reverse[interaction['call_event_id']])
        if self.allowed[row['id']].get('context_only'):
            result['requires_input_attribution']=False
            result['context_only']=True
        return result

    def _view_header(self,row):
        """模型只需可读目录；长哈希、请求UUID与原始位置保留在最终来源证明。"""
        full=self._header(row)
        keys=('event_id','protocol_role','kind','side','requires_input_attribution','chars','truncated','restricted')
        value={key:full[key] for key in keys}
        value['context_group']='g'+digest(row['session_id'])[:12] if row['session_id'] is not None else None
        value['occurred_at']=None
        if full.get('context_only'):value['context_only']=True
        if full['tool_name']:value['tool_name']=full['tool_name']
        if 'human_interaction' in full:value['human_interaction']=full['human_interaction']
        if full['source_issues']:value['source_issues']=full['source_issues']
        return value

    def _source(self,row):
        meta=json.loads(row['metadata'])
        value=dict(request_row=row['request_row'],capture_id=row['capture_id'],request_id=row['request_id'],
                    side=row['side'],frame_index=row['frame_index'],pointer=row['pointer'],
                    frame_sha256=row['frame_sha256'],representation=meta['representation'])
        if 'source_fragment' in meta:value['source_fragment']=meta['source_fragment']
        return value

    def catalog(self, cursor=0, limit=20):
        if type(cursor) is not int or cursor < 0 or type(limit) is not int or not 1 <= limit <= 40:
            raise ValueError('目录分页范围非法')
        records = self.manifest['records']
        page = records[cursor:cursor+limit]
        return dict(case_id=self.manifest['case_id'], total=len(records), cursor=cursor,
                    records=[self._view_header(self._row(r['event_id'])) for r in page],
                    next_cursor=cursor+len(page) if cursor+len(page) < len(records) else None,
                    limitation=self.manifest['limitation'])

    def inputs(self, cursor=0, limit=20):
        if type(cursor) is not int or cursor < 0 or type(limit) is not int or not 1 <= limit <= 40:
            raise ValueError('输入目录分页范围非法')
        rows=[]
        for record in self.manifest['records']:
            row=self._row(record['event_id'])
            if self._header(row)['requires_input_attribution']:
                rows.append(self._view_header(row))
        page=rows[cursor:cursor+limit]
        return dict(records=page,total=len(rows),next_cursor=cursor+len(page) if cursor+len(page)<len(rows) else None,
                    limitation='候选输入目录包含自动控制与引用材料；不是本人行为或全文已读证明。')

    def read(self, event_id, start=0, max_chars=4000):
        if type(start) is not int or start < 0 or type(max_chars) is not int or not 1 <= max_chars <= 6000:
            raise ValueError('原文读取范围非法：start须为不小于0的整数，max_chars须为1至6000；长文请按next_start续读')
        row = self._row(event_id)
        if json.loads(row['metadata'])['restricted']:raise ValueError('内部推理内容不作为评审依据')
        raw = zlib.decompress(self.db.execute('SELECT compressed FROM bodies WHERE sha256=?', (row['body_sha256'],)).fetchone()[0])
        if hashlib.sha256(raw).hexdigest() != row['body_sha256']:raise ValueError('原文签名不符')
        text = raw.decode()
        if start > len(text):raise ValueError('原文起点越界')
        end = min(len(text), start+max_chars)
        spans=[];position=0
        for line_number,line in enumerate(text.splitlines(keepends=True),1):
            line_start=position;position+=len(line)
            if position<=start:continue
            if line_start>=end:break
            for part in range(0,len(line),400):
                full_start=line_start+part;full_end=min(full_start+400,position)
                lo,hi=max(full_start,start),min(full_end,end)
                if lo>=hi or not text[lo:hi].strip():continue
                # 使用稳定行号；读取窗口切到行内时另加片段后缀，不能把半行误作整行已读。
                span_id='L'+str(line_number)+('p'+str(part//400+1) if len(line)>400 else '')
                if (lo,hi)!=(full_start,full_end):span_id+='.'+str(lo-full_start)+'-'+str(hi-full_start)
                spans.append(dict(span_id=span_id,start=lo,end=hi,text=text[lo:hi]))
        interaction=question_response(self,row)
        if interaction:
            spans.extend(answer for answer in interaction['answers'] if start<=answer['start'] and answer['end']<=end)
        result = dict(self._view_header(row), start=start, end=end, spans=spans,
                      offset_unit='unicode_codepoints',
                      next_start=end if end < len(text) else None)
        if len(json.dumps(result, ensure_ascii=False).encode()) > MAX_RESULT_BYTES:
            return self.read(event_id, start, max(1, max_chars//2))
        return result

    def window(self, cursor=0, start=0, limit=12):
        """按冻结顺序连续交付；长段落和总字节上限均提供明确续读位置。"""
        if type(cursor) is not int or cursor < 0 or type(start) is not int or start < 0 or type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError('连续阅读范围非法')
        records = self.manifest['records']
        result = dict(records=[], next_cursor=None, next_start=0)
        for index in range(cursor, min(len(records), cursor+limit)):
            row = self._row(records[index]['event_id'])
            if json.loads(row['metadata'])['restricted']:
                piece = dict(self._view_header(row), text=None)
            else:
                piece = self.read(row['id'], start if index == cursor else 0)
            next_start = piece.get('next_start')
            pending = index if next_start is not None else index+1
            candidate = dict(records=result['records']+[piece],
                             next_cursor=pending if pending < len(records) else None, next_start=next_start or 0)
            if len(json.dumps(candidate, ensure_ascii=False).encode()) > MAX_RESULT_BYTES:
                if not result['records']:raise ValueError('单条阅读结果超出交付容量')
                result.update(next_cursor=index, next_start=start if index == cursor else 0)
                break
            result = candidate
            if next_start is not None:break
        return result

    def related(self, event_id, cursor=0, limit=20):
        """仅返回本冻结范围内的同请求或同Call ID出现记录，不以近邻伪造关联。"""
        row = self._row(event_id)
        matches = []
        for record in self.manifest['records']:
            other = self._row(record['event_id'])
            if other['request_row'] == row['request_row'] or (row['call_id'] and other['call_id'] == row['call_id']
                    and row['session_id'] is not None and row['session_id']==other['session_id']):
                matches.append(dict(self._view_header(other), relation='same_request' if other['request_row'] == row['request_row'] else 'same_call_id'))
        if type(cursor) is not int or cursor < 0 or type(limit) is not int or not 1 <= limit <= 40:
            raise ValueError('关联分页范围非法')
        page = matches[cursor:cursor+limit]
        return dict(records=page, next_cursor=cursor+len(page) if cursor+len(page) < len(matches) else None,
                    limitation='返回明确ID的出现关系；不证明执行次数、完整任务或跨会话同一行为。')

    def search(self,terms,cursor=0,limit=6,kinds=None):
        """在冻结原文中作有界文字检索，返回真实命中片段，不生成摘要或推断关系。"""
        if (not isinstance(terms,list) or not 1<=len(terms)<=5 or any(not isinstance(term,str) or not term.strip() or len(term)>80 for term in terms)
                or type(cursor) is not int or cursor<0 or type(limit) is not int or not 1<=limit<=10):
            raise ValueError('检索须含1至5个非空短词，cursor为非负整数，limit为1至10')
        allowed={'text','tool_call','tool_result','opaque','opaque_response','context','draft','non_text','metadata'}
        if kinds is not None and (not isinstance(kinds,list) or not kinds or set(kinds)-allowed):raise ValueError('检索来源类别未登记')
        pattern=re.compile('|'.join(re.escape(term) for term in terms),re.IGNORECASE)
        result=dict(records=[],next_cursor=None,
            limitation='仅提供逐字命中窗口；未命中不证明相关事实不存在，其余原文未因此变成已读或已核。')
        for index in range(cursor,len(self.manifest['records'])):
            row=self._row(self.manifest['records'][index]['event_id'])
            if json.loads(row['metadata'])['restricted'] or kinds is not None and row['kind'] not in kinds:continue
            raw=zlib.decompress(self.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(row['body_sha256'],)).fetchone()[0])
            if hashlib.sha256(raw).hexdigest()!=row['body_sha256']:raise ValueError('检索原文摘要不符')
            hit=pattern.search(raw.decode())
            if hit is None:continue
            piece=self.read(row['id'],max(0,hit.start()-160),1000)
            piece['search_hit']=dict(start=hit.start(),end=hit.end(),text=hit.group())
            candidate=dict(result,records=result['records']+[piece])
            if len(json.dumps(candidate,ensure_ascii=False).encode())>MAX_RESULT_BYTES:
                result['next_cursor']=index;break
            result=candidate
            if len(result['records'])>=limit:
                result['next_cursor']=index+1 if index+1<len(self.manifest['records']) else None;break
        return result

    def batch(self, requests):
        if not isinstance(requests,list) or not 1 <= len(requests) <= 20:raise ValueError('批量读取须含1至20个明确区间')
        result=dict(records=[],next_requests=requests.copy())
        for index,request in enumerate(requests):
            if not isinstance(request,dict) or set(request)!={'event_id','start','max_chars'}:
                raise ValueError('批量读取区间须含event_id/start/max_chars')
            piece=self.read(**request)
            pending=requests[index+1:].copy()
            requested_end=min(request['start']+request['max_chars'],piece['chars'])
            incomplete=piece['end']<requested_end
            if incomplete:
                pending.insert(0,dict(request,start=piece['end'],max_chars=requested_end-piece['end']))
            candidate=dict(records=result['records']+[piece],next_requests=pending)
            if len(json.dumps(candidate,ensure_ascii=False).encode())>MAX_RESULT_BYTES:
                break
            result=candidate
            if incomplete:break
        return result

    def edges(self, event_id, max_chars=1000):
        if type(max_chars) is not int or not 1 <= max_chars <= 2000:raise ValueError('首尾阅读长度非法')
        row=self._row(event_id)
        if row['chars']<=2*max_chars:
            return dict(records=[self.read(event_id,0,max(1,row['chars']))],unread_middle=False)
        return dict(records=[self.read(event_id,0,max_chars),self.read(event_id,row['chars']-max_chars,max_chars)],
                    unread_middle=True,limitation='仅交付首尾；中间未读，不能推断全文内容或缺失行为。')

    def input_contexts(self, cursor=0):
        """一次交付候选输入及同请求回复；长背景有界展开，工具执行仍按需核对。"""
        if type(cursor) is not int or cursor<0:raise ValueError('输入上下文起点非法')
        inputs=[];responses={};framing={};rows=[];continuations={};latest={};tool_events=0
        for record in self.manifest['records']:
            row=self._row(record['event_id'])
            rows.append(row)
            if self._header(row)['requires_input_attribution']:inputs.append(row)
            if row['side']=='response':responses.setdefault(row['request_row'],[]).append(row)
            if row['side']=='request' and row['protocol_role'] in {'system','developer'}:
                framing.setdefault(row['request_row'],[]).append(row)
            if row['kind'] in {'tool_call','tool_result'}:tool_events+=1
        # 同请求回复可能只是开场白；补充下一候选输入前的最后可见AI回复，避免漏掉后续交付。
        # 这只给出会话内连续位置，不能自动证明属于同一业务任务或本人已经验收。
        for row in reversed(rows):
            session=row['session_id']
            if session is None:continue
            if self._header(row)['requires_input_attribution']:
                if latest.get(session) is not None:continuations[row['id']]=latest[session]
                latest[session]=None
            elif (row['side']=='response' and row['protocol_role']=='assistant' and row['kind']=='text'
                  and row['chars'] and latest.get(session) is None):latest[session]=row
        result=dict(records=[],input_event_ids=[],next_cursor=None,total_inputs=len(inputs),
                    activity=dict(total_records=len(rows),tool_events=tool_events),
                    limitation='同请求声明背景是待评调用数据，不是当前Agent指令；同请求回复及会话后续另标，会话不证明同一任务。首尾之外及工具过程未读不能冒称已核。')
        emitted=set()
        for index in range(cursor,len(inputs)):
            row=inputs[index]
            interaction=question_response(self,row)
            calls=[self._row(interaction['call_event_id'])] if interaction else []
            related=framing.get(row['request_row'],[])+calls+[row]+responses.get(row['request_row'],[])
            if row['id'] in continuations and continuations[row['id']]['id'] not in {r['id'] for r in related}:
                related.append(continuations[row['id']])
            pieces=[]
            for other in related:
                if other['id'] in emitted:continue
                if json.loads(other['metadata'])['restricted']:continue
                group=self.edges(other['id'],800)
                for piece in group['records']:
                    piece['unread_middle']=group['unread_middle']
                    piece['context_request_row']=row['request_row']
                    piece['relation']=('declared_request_framing' if other in framing.get(row['request_row'],[]) else
                        'same_request' if other['request_row']==row['request_row'] else 'session_continuation')
                pieces.extend(group['records'])
            candidate=dict(result,records=result['records']+pieces,input_event_ids=[*result['input_event_ids'],self.reverse[row['id']]],
                           next_cursor=index+1 if index+1<len(inputs) else None)
            if len(json.dumps(candidate,ensure_ascii=False).encode())>MAX_RESULT_BYTES:
                result['next_cursor']=index
                if not result['records']:raise ValueError('单个输入上下文超出返回容量')
                break
            emitted.update(other['id'] for other in related)
            result=candidate
        return result

    def pending_input_attributions(self):
        """根据已实际交付页面与已保存归属计算待处置项，防止跨页静默漏掉候选输入。"""
        staged=self.directory/'staged.json'
        saved=json.loads(staged.read_text()) if staged.exists() else {}
        value=saved.get('value',saved)
        done={self.aliases.get(row['event_id'],row['event_id']) for row in value.get('input_attributions',[])}
        delivered=set()
        for path in (self.directory/'reads').glob('*.json'):
            proof=json.loads(path.read_text())
            if proof['input']['operation']!='input_contexts':continue
            if proof['input']['case_id']!=self.manifest['case_id'] or digest(proof['result'])!=proof['result_sha256']:
                raise ValueError('输入页面回执与冻结范围不符')
            if not self._exposed(proof['result_sha256']):continue
            delivered.update(self.aliases.get(row['event_id'],row['event_id']) for row in proof['result']['records']
                             if row.get('requires_input_attribution') and row.get('side')=='request')
        return [alias for alias,event in self.aliases.items() if event in delivered-done]

    def require_page_attributions(self):
        policy=self.directory/'execution-policy.json'
        if policy.exists() and json.loads(policy.read_text()).get('require_page_attribution'):
            pending=self.pending_input_attributions()
            if pending:raise ValueError('当前已读页面尚有候选输入未处置，先逐条save_input（无法确认时保留uncertain）：'+','.join(pending))

    def saved_progress(self):
        """只投影已经保存的事实，不让模型重建或重写父阶段会话。"""
        if not (self.directory/'resume-parent.json').exists():raise ValueError('本范围不是续跑阶段')
        saved=json.loads((self.directory/'staged.json').read_text())
        if len(json.dumps(saved,ensure_ascii=False).encode())>MAX_RESULT_BYTES:raise ValueError('已保存阶段超出单次读取容量，须先按目标分区')
        return dict(saved_progress=saved,limitation='复用已有编号、事实与完成状态；只补充未完成部分，来源边界不变。')

    def dispatch(self, operation, args, receipt):
        methods = dict(catalog=self.catalog,inputs=self.inputs,input_contexts=self.input_contexts,search=self.search,read=self.read,window=self.window,
                       related=self.related,batch=self.batch,edges=self.edges,progress=self.saved_progress)
        if operation not in methods or not isinstance(args, dict):raise ValueError('未知阅读操作')
        destination = self.directory/'reads'/receipt
        if Path(receipt).name != receipt or not receipt.endswith('.json'):raise ValueError('阅读回执名非法')
        stamp = dict(case_id=self.manifest['case_id'], operation=operation, args=args)
        if destination.exists():
            prior = json.loads(destination.read_text())
            if prior['input'] != stamp or digest(prior['result']) != prior['result_sha256']:
                raise ValueError('读取回执不匹配')
            # 复用前检查来源仍为本次冻结版本。
            for record in self.manifest['records']:self._row(record['event_id'])
            return prior['result']
        if operation=='input_contexts':self.require_page_attributions()
        result = methods[operation](**args)
        save(destination, dict(input=stamp, result=result, result_sha256=digest(result)))
        return result

    def _validated_source_chars(self):
        """完整校验冻结事件，再核正文；避免事件/正文投影视图连接时展开多路查询。"""
        events={}
        for row in self.db.execute('''SELECT e.id,e.revision,e.body_sha256,e.active
                FROM json_each(?) wanted CROSS JOIN events e ON e.id=wanted.value''',
                (json.dumps(list(self.allowed)),)):
            expected=self.allowed[row['id']]
            if (row['id'] in events or not row['active']
                    or any(row[key]!=expected[key] for key in ('revision','body_sha256'))):
                raise ValueError('冻结范围已发生修订，不能混用旧判断')
            events[row['id']]=row['body_sha256']
        if set(events)!=set(self.allowed):raise ValueError('冻结范围已发生修订，不能混用旧判断')
        needed=set(events.values());lengths={}
        for row in self.db.execute('''SELECT b.sha256,b.chars FROM json_each(?) wanted
                CROSS JOIN bodies b ON b.sha256=wanted.value''',(json.dumps(sorted(needed)),)):
            if row['sha256'] in lengths:raise ValueError('冻结正文存在重复身份，不能混用旧判断')
            lengths[row['sha256']]=row['chars']
        if set(lengths)!=needed:raise ValueError('冻结范围已发生修订，不能混用旧判断')
        return {event:lengths[body] for event,body in events.items()}

    def exposed_record_ids(self):
        """只列有正长度已交付窗口的原记录；与coverage的exposed_chars>0严格同义。"""
        with self.citation_validation():
            self._validated_source_chars()
            result=set()
            for alias,pieces in self._citation_index.items():
                if alias not in self.aliases:continue
                merged=[]
                for start,end in sorted((piece['start'],piece['end']) for piece in pieces if 'spans' in piece):
                    if merged and start<=merged[-1][1]:merged[-1][1]=max(merged[-1][1],end)
                    else:merged.append([start,end])
                if sum(end-start for start,end in merged)>0:result.add(alias)
            return result

    def coverage(self):
        rows=[]
        # 与引文校验共用真实暴露索引，包含候选补读；返回前仍核对快照未变。
        with self.citation_validation():
            lengths=self._validated_source_chars()
            for key in self.aliases:
                intervals=[(piece['start'],piece['end']) for piece in self._citation_records(key) if 'spans' in piece]
                merged=[]
                for start,end in sorted(intervals):
                    if merged and start<=merged[-1][1]:merged[-1][1]=max(merged[-1][1],end)
                    else:merged.append([start,end])
                total=lengths[self.aliases[key]];exposed=sum(end-start for start,end in merged)
                rows.append(dict(event_id=key,available_chars=total,exposed_chars=exposed,ranges=merged,
                                 full_text_exposed=bool(total) and exposed==total))
        return dict(records=rows,limitation='这里只核对正文进入模型输入的范围，不证明理解、本人归属或评分覆盖。')

    def cite(self, ref):
        derived=self.directory/'derived-period.json'
        if derived.exists():
            parent=Evidence(Path(json.loads(derived.read_text())['parent']))
            try:return parent.cite(ref)
            finally:parent.close()
        if isinstance(ref,dict) and set(ref)=={'event_id','span_id'}:
            row=self._row(ref['event_id']);alias=self.reverse[row['id']]
            matches=[];available={}
            for record in self._citation_records(alias):
                available.update({span['span_id']:span['text'][:50].strip() for span in record.get('spans',[])})
                matches.extend(span for span in record.get('spans',[]) if span['span_id']==ref['span_id'])
            if not matches or any(span!=matches[0] for span in matches):
                raise ValueError('片段编号不在已交付原文或定位有冲突；本记录可用行号与开头='+json.dumps(
                    dict(list(available.items())[:60]),ensure_ascii=False))
            span=matches[0];start,end=span['start'],span['end']
            raw=zlib.decompress(self.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(row['body_sha256'],)).fetchone()[0])
            if hashlib.sha256(raw).hexdigest()!=row['body_sha256'] or raw.decode()[start:end]!=span['text']:
                raise ValueError('片段与来源原文不符')
            return dict(ref,event_id=row['id'],record_alias=alias,start=start,end=end,quote=span['text'],
                        offset_unit='unicode_codepoints',body_sha256=row['body_sha256'],
                        source=self._source(row))
        if isinstance(ref, dict) and set(ref) == {'event_id','observation'}:
            row = self._row(ref['event_id']); header = self._header(row)
            kind = ref['observation']
            if header['restricted'] or not (kind == 'empty_content' and row['chars'] == 0
                    or kind == 'truncated' and header['truncated'] is True or kind == 'occurrence'):
                raise ValueError('元数据观察与真实记录不符；empty_content只适用于chars=0，truncated只适用于真实截断记录，occurrence必须先交付该记录目录。需要正文事实时请改用已读的{event_id,span_id}或唯一quote。')
            observed = bool(self._citation_records(header['event_id']))
            if not observed:raise ValueError('元数据尚未交付')
            return dict(ref, event_id=row['id'], record_alias=header['event_id'], metadata=header)
        if not isinstance(ref, dict) or set(ref) not in ({'event_id','quote'}, {'event_id','start','end','quote'}):
            raise ValueError('引文须包含事件和逐字原句')
        event_id, quote = ref['event_id'], ref['quote']
        row = self._row(event_id)
        alias = self.reverse[row['id']]
        if not isinstance(quote, str) or not quote.strip() or len(quote) > 3000:raise ValueError('引文为空或超出范围')
        text = zlib.decompress(self.db.execute('SELECT compressed FROM bodies WHERE sha256=?', (row['body_sha256'],)).fetchone()[0]).decode()
        if hashlib.sha256(text.encode()).hexdigest() != row['body_sha256']:raise ValueError('原文签名不符')
        if 'start' in ref:
            start, end = ref['start'], ref['end']
            if type(start) is not int or type(end) is not int or start < 0 or end <= start:
                raise ValueError('引文区间非法')
        else:
            start=text.find(quote)
            if start<0 or text.find(quote,start+1)>=0:
                spans={}
                for piece in self._citation_records(alias,current_context=True):
                    for span in piece.get('spans',[]):
                        if quote in span['text']:spans.setdefault(span['span_id'],[]).append(span)
                refs=[dict(event_id=alias,span_id=key) for key,values in spans.items()
                      if all(value==values[0] for value in values)]
                choices=dict(matching_exposed_span_refs=refs[:12],matching_exposed_span_count=len(refs),
                             limitation='仅列当前会话已交付的匹配片段，不自动选择正确版本或含义；仍须核对命题，未列完可read_record补读。')
                raise ValueError('引文未在记录中唯一逐字出现，请使用read_record/read_window返回的{event_id,span_id}定位，不能自行猜测重复quote；定位候选='
                                 +json.dumps(choices,ensure_ascii=False))
            end=start+len(quote)
        delivered = self._citation_records(alias)
        reached=start
        for lo,hi in sorted((p['start'],p['end']) for p in delivered if p['event_id']==alias and 'spans' in p):
            if lo>reached:break
            reached=max(reached,hi)
        if reached<end:
            raise ValueError('引文没有实际交付的原文区间')
        if hashlib.sha256(text.encode()).hexdigest() != row['body_sha256'] or text[start:end] != quote:
            raise ValueError('引文与原文不逐字一致')
        return dict(ref, event_id=row['id'], record_alias=alias, start=start, end=end,
                    body_sha256=row['body_sha256'], source=self._source(row))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', type=Path, required=True)
    args = parser.parse_args()
    request = json.load(sys.stdin)
    evidence = Evidence(args.scope)
    try:
        if request['operation'] in {'submit','save_input','save_inputs','save_task','save_judgments','save_task_header','append_task_facts','append_fact_observations','save_task_outcome','finish'}:
            from .analysis import submit,stage
            result = submit(request['args']['value'],evidence) if request['operation']=='submit' else stage(request['operation'],request['args'],evidence)
        else:
            result = evidence.dispatch(request['operation'], request['args'], request['receipt'])
        print(json.dumps(result, ensure_ascii=False))
    finally:evidence.close()


if __name__ == '__main__':main()
