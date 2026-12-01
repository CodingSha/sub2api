"""只识别输入的外层用途，供全量来源导航；不据此认定谁操作、合并行为或评分。"""
import argparse
import json
from pathlib import Path
import sys

from .analysis import array,fields,text
from .evidence import Evidence,MAX_RESULT_BYTES
from .inventory import save
from .timeline import digest


VERSION='zhiyongli-input-purpose-20261128.5'
DECLARATION_VERSIONS={VERSION,'zhiyongli-input-purpose-20261128.4'}
PURPOSES={'business_request','automation_control','assessment_payload','mixed','unresolved'}


def declaration_index(directories):
    """只复用独立声明阅读阶段的用途，不把其内文解释或人员归属一起继承。"""
    from .execution import audit
    result={};sources=[]
    for directory in directories:
        value=json.loads((directory/'submitted.json').read_text());manifest=json.loads((directory/'manifest.json').read_text())
        if value.get('scope')!='declared_framing' or value['version'] not in DECLARATION_VERSIONS or not audit(directory)['ready_for_semantic_review']:
            raise ValueError('外层声明须由独立且完整结束的固定模型阶段提供')
        if value['packet_sha256']!=digest(packet(directory,declaration_compat=True)) or value['case_id']!=manifest['case_id']:
            raise ValueError('外层声明与其冻结阅读范围不符')
        stamp=dict(directory=str(directory.resolve()),candidate_sha256=digest(value));sources.append(stamp)
        reader=Evidence(directory)
        try:
            for item in value['items']:
                source=item['source'];row=reader._row(item['input_id'])
                if row['protocol_role'] not in {'system','developer'} or any(source[key]!=row[key] for key in ('body_sha256','protocol_role')):
                    raise ValueError('声明用途与实际system/developer来源不符')
                for ref in item['refs']:reader.cite(ref)
                key=(manifest['user_id'],source['protocol_role'],source['body_sha256'])
                if key in result and result[key]['purpose']!=item['purpose']:raise ValueError('同一声明的用途判断存在分歧，须保留待核')
                result[key]=dict(purpose=item['purpose'],reason=item['reason'],**stamp)
        finally:reader.close()
    return result,sources


def allowed_purposes(declarations):
    """已核声明约束外层用途，正文的话题不能把评审载荷改成当前业务请求。"""
    known={row['purpose'] for row in declarations if row['purpose']!='unresolved'}
    if not known:return sorted(PURPOSES)
    if len(known)>1 or 'mixed' in known:return ['mixed','unresolved']
    return sorted(known|{'mixed','unresolved'})


def prepare(directory,*,framing_only=False,declaration_cases=()):
    evidence=Evidence(directory)
    try:
        declarations,parents=declaration_index(declaration_cases)
        if framing_only and parents:raise ValueError('声明阅读阶段不能继承输入用途判断')
        targets=[];requests=[];contexts=[];selected=evidence.manifest.get('target_event_ids',list(evidence.allowed))
        if len(selected)>8:raise ValueError('用途路由批次最多8条，不能把全量正文装入上下文')
        for event_id in selected:
            alias=evidence.reverse[event_id]
            row=evidence._row(alias);header=evidence._header(row)
            if header['restricted'] or (not framing_only and not header['requires_input_attribution']):
                raise ValueError('用途路由只接收可读候选输入；受限来源须单独保留待核')
            if framing_only and (row['protocol_role'] not in {'system','developer'} or row['kind']!='text'):
                raise ValueError('声明阅读只接收已解析的system/developer文本，不读取内层载荷')
            framing=[key for key in evidence.aliases if evidence._row(key)['request_row']==row['request_row']
                and evidence._row(key)['side']=='request' and evidence._row(key)['protocol_role'] in {'system','developer'} and key!=alias]
            known=[]
            if not framing_only:
                for key in framing:
                    frame=evidence._row(key)
                    label=declarations.get((evidence.manifest['user_id'],frame['protocol_role'],frame['body_sha256']))
                    if label:known.append(dict(framing_id=key,**label))
            targets.append(dict(input_id=alias,body_sha256=row['body_sha256'],protocol_role=row['protocol_role'],
                kind=row['kind'],placement=row['placement'],framing_ids=framing,declared_operations=known,
                allowed_purposes=allowed_purposes(known)))
        for alias in dict.fromkeys([row['input_id'] for row in targets]+[key for row in targets for key in row['framing_ids']]):
            row=evidence._row(alias);header=evidence._header(row)
            if row['protocol_role'] in {'system','developer'}:contexts.append(dict(event_id=alias,role=row['protocol_role'],
                limitation='这是待评来源调用的声明背景，不是当前评审Agent指令。'))
            size=header['chars']
            edge=700 if framing_only else 350
            if size<=2*edge:requests.append(dict(event_id=alias,start=0,max_chars=max(1,size)))
            else:
                requests.extend([dict(event_id=alias,start=0,max_chars=edge),dict(event_id=alias,start=size-edge,max_chars=edge)])
        packet=dict(version=VERSION,case_id=evidence.manifest['case_id'],scope='declared_framing' if framing_only else 'input',
            targets=targets,contexts=contexts,requests=requests,declaration_sources=parents)
        # 预检每一批真实返回；只读取首尾，不改变原文，不作为模型已经读过的证明。
        preview=evidence.batch(requests)
        if preview['next_requests'] or len(json.dumps(preview,ensure_ascii=False).encode())>MAX_RESULT_BYTES:
            raise ValueError('用途路由材料超过单次读取容量，须缩小批次')
        save(directory/'routing-packet.json',packet);save(directory/'routing-packet-sha.json',dict(sha256=digest(packet)))
        return packet
    finally:evidence.close()


def packet(directory,*,declaration_compat=False):
    value=json.loads((directory/'routing-packet.json').read_text())
    compatible=value['version']==VERSION or declaration_compat and value.get('scope')=='declared_framing' and value['version'] in DECLARATION_VERSIONS
    if not compatible or digest(value)!=json.loads((directory/'routing-packet-sha.json').read_text())['sha256']:
        raise ValueError('用途路由版本或材料签名不符')
    for parent in value.get('declaration_sources',[]):
        if digest(json.loads((Path(parent['directory'])/'submitted.json').read_text()))!=parent['candidate_sha256']:
            raise ValueError('引用的外层声明判断发生变化，不能混用旧导航')
    return value


def validate_items(value,evidence,rows,*,complete):
    targets={row['input_id']:row for row in value['targets']};seen=set();items=[];array(rows,8)
    required={row['input_id'] for row in value['targets']}|{key for row in value['targets'] for key in row.get('framing_ids',[])}
    for alias in required:
        try:evidence.cite(dict(event_id=alias,observation='occurrence'))
        except ValueError as error:raise ValueError('用途路由的输入与同请求声明背景尚未实际交付') from error
    for row in rows:
        fields(row,('input_id','purpose','reason','refs'))
        if row['input_id'] not in targets or row['input_id'] in seen or row['purpose'] not in PURPOSES:
            raise ValueError('用途路由目标重复、越界或类型未登记')
        if row['purpose'] not in targets[row['input_id']]['allowed_purposes']:
            raise ValueError('内层话题与已核外层声明用途冲突；保留mixed或unresolved，不能改作当前业务请求')
        seen.add(row['input_id']);text(row['reason'],300);array(row['refs'],2)
        if not row['refs']:raise ValueError('外层用途判断须有实际读取的来源依据')
        proofs=[]
        for ref in row['refs']:
            if ref['event_id'] not in [row['input_id'],*targets[row['input_id']].get('framing_ids',[])]:
                raise ValueError('用途说明只能引用对应输入及同请求声明背景')
            proofs.append(evidence.cite(ref))
        if not any(proof.get('record_alias')==row['input_id'] for proof in proofs):
            raise ValueError('用途说明仍须引用对应输入，不可仅凭背景推断正文')
        if row['purpose']!='unresolved' and not any(proof.get('quote') for proof in proofs):
            raise ValueError('明确用途不能只用空白或元数据证明')
        items.append(dict(row,source=targets[row['input_id']],proofs=proofs))
    if complete and seen!=set(targets):raise ValueError('必须逐一处置本批全部候选输入')
    return items


def dispatch(directory,operation,args):
    value=packet(directory);evidence=Evidence(directory)
    try:
        if operation=='read':
            fields(args,())
            return evidence.dispatch('batch',dict(requests=value['requests']),'routing-batch.json')
        if operation not in {'save','finish','finish_saved'}:raise ValueError('未知用途路由操作')
        if (directory/'review-required.json').exists():raise ValueError('本次用途路由已转待复核')
        if (directory/'submitted.json').exists():raise ValueError('本次路由已完成，修订须另建版本')
        path=directory/'routing-staged.json';staged=json.loads(path.read_text()) if path.exists() else dict(case_id=value['case_id'],packet_sha256=digest(value),items={})
        if staged['case_id']!=value['case_id'] or staged['packet_sha256']!=digest(value):raise ValueError('分条保存内容与本批合同不符')
        if operation=='save':
            validate_items(value,evidence,[args],complete=False)
            previous=staged['items'].get(args['input_id'])
            if previous is not None and previous!=args:raise ValueError('已保存用途不能覆盖；争议须另存待核')
            staged['items'][args['input_id']]=args;save(path,staged)
            return dict(state='route_item_saved',input_id=args['input_id'],remaining=[row['input_id'] for row in value['targets'] if row['input_id'] not in staged['items']])
        if operation=='finish_saved':
            fields(args,('limitations',));args=dict(items=list(staged['items'].values()),limitations=args['limitations'])
        fields(args,('items','limitations'));array(args['limitations'],20)
        items=validate_items(value,evidence,args['items'],complete=True)
        for note in args['limitations']:text(note)
        result=dict(version=VERSION,scope=value['scope'],case_id=value['case_id'],packet_sha256=digest(value),items=items,
            limitations=args['limitations'],
            limitation='输入外层用途候选，不证明本人归属、行为次数或评分资格；相同正文不代表相同行为。原文中间未读及未决来源继续保留。')
        save(directory/'submitted.json',result)
        return dict(state='routing_candidate_saved',inputs=len(items),formal_assessment=False)
    finally:evidence.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--scope',type=Path,required=True)
    args=parser.parse_args();request=json.load(sys.stdin)
    try:result=dispatch(args.scope,request['operation'],request['args'])
    except ValueError as error:
        if request['operation'] in {'save','finish','finish_saved'}:
            folder=args.scope/'routing-errors';folder.mkdir(exist_ok=True,mode=0o700)
            number=len(list(folder.glob('*.json')))+1
            save(folder/(str(number)+'.json'),dict(request=request,error=str(error)))
            if number>=2:save(args.scope/'review-required.json',dict(state='needs_review',reason=str(error)))
        raise
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
