"""将正式只读快照桥接到与离线导出相同的解析、索引和取证合同。"""
import base64
import json
import os
from pathlib import Path

from .inventory import save
from .source import FIELDS
from .stream_source import build_index
from .timeline import build as build_timeline,digest
from .projection import build as build_projection


def signed(root,reference):
    # 复用正式采集的逐字节签名核验，不接受未签名对象。
    from ..source_frames import read_signed
    return read_signed(Path(root),reference)


def export(snapshot_root,snapshot,folder):
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    target=folder/'snapshot.tsv';temporary=folder/'snapshot.tsv.tmp'
    people={str(row['id']):row['email'] for row in snapshot['users']}
    with temporary.open('wb') as output:
        for reference in sorted(snapshot['rows'],key=lambda row:row['id']):
            row=signed(snapshot_root,reference)
            if str(row['user_id']) not in people:raise ValueError('采集记录不属于已核人员清单')
            row=dict(row,user_email=people[str(row['user_id'])])
            for index,field in enumerate(FIELDS):
                if index:output.write(b'\t')
                if field in {'request_body_b64','response_body_b64'}:
                    body=row[field.replace('_b64','')]
                    if body is None:body=''
                    if not isinstance(body,str):raise ValueError('正式审计正文不是字符串')
                    # 以3的整数倍分块编码，避免创建第二份完整base64长正文。
                    raw=body.encode()
                    for start in range(0,len(raw),196608):output.write(base64.b64encode(raw[start:start+196608]))
                else:
                    value=row.get(field)
                    if value is None:output.write(b'\\N')
                    elif type(value) is bool:output.write(b't' if value else b'f')
                    else:
                        value=str(value)
                        if any(c in value for c in '\t\r\n'):raise ValueError('采集元数据包含不支持的分隔符')
                        output.write(value.encode())
            output.write(b'\n')
            del row
        output.flush();os.fsync(output.fileno())
    temporary.replace(target);return target


def prepare(snapshot_root,directory,*,user_id,user_email,start,end,excluded_keys,worktime_scope=None):
    from ..source_snapshot import require_current_query
    directory=Path(directory).resolve();directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    reference=json.loads((Path(snapshot_root)/'latest.json').read_text())
    snapshot=signed(snapshot_root,reference);require_current_query(snapshot)
    person=next((row for row in snapshot['users'] if row['id']==int(user_id)),None)
    if not person or person['email']!=user_email:raise ValueError('来源与产品账户身份不一致')
    if not set(excluded_keys).issubset(snapshot['excluded_api_key_ids']):raise ValueError('采集未排除全部评审服务Key')
    identity=dict(version=1,snapshot_sha256=reference['sha256'],user_id=str(user_id),user_email=user_email,
        start=start,end=end,excluded_keys=sorted(excluded_keys))
    if worktime_scope is not None:identity['worktime_scope']=worktime_scope
    receipt=directory/'source-ready.json'
    if receipt.exists():
        previous=json.loads(receipt.read_text())
        if previous['input']!=identity:raise ValueError('已冻结任务的来源发生修订，须登记新周期修订，不能覆盖原成绩')
        return Path(previous['source']),Path(previous['timeline'])
    origin=directory/'normalized'
    export(snapshot_root,snapshot,origin)
    source=directory/'source.sqlite';base=directory/'base-timeline.sqlite';timeline=directory/'timeline.sqlite'
    build_index(origin,source,directory/'source-index.json',resume=source.exists())
    build_timeline(source,base,directory/'timeline-base.json')
    build_projection(base,source,timeline,directory/'timeline-projection.json')
    save(receipt,dict(input=identity,source=str(source.resolve()),timeline=str(timeline.resolve()),
        snapshot_at=snapshot['snapshot_at'],identity_sha256=digest(identity)))
    # 原始签名对象继续保留；仅移除本步骤可由原件重建的base64转码中间件。
    (origin/'snapshot.tsv').unlink()
    return source,timeline
