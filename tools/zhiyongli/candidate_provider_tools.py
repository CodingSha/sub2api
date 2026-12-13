"""核对候选拼接前工具片段的完整性；不修复参数或判断内容质量。"""
import json
from pathlib import Path

from .rebuild.inventory import file_fingerprint


VERSION='zhiyongli-provider-tool-deltas-20261209.1'


def _invalid_constant(value):raise ValueError('非JSON常量：'+value)


def _json_value(value):
    if value is None:return ('null',)
    if type(value) is bool:return ('boolean',value)
    if type(value) in (int,float):return ('number',value)
    if isinstance(value,str):return ('string',value)
    if isinstance(value,list):return ('array',[_json_value(v) for v in value])
    return ('object',{key:_json_value(v) for key,v in value.items()})


def verify_calls(records,response):
    """按固定SDK消费的首个choice及index/id关系拼接，不修复JSON或替换原提交。"""
    calls=[];by_index={};by_id={};response_id=None
    for record in records:
        response_id=response_id or record['response_id']
        for choice in record['choices']:
            if choice['position']!=0:continue
            for raw in choice.get('tool_calls',[]):
                index=raw.get('index');key=raw.get('id')
                current=by_index.get(index) if type(index) in (int,float) else None
                if current is None and key:current=by_id.get(key)
                if current is None:
                    current=dict(id=key or '',name='',arguments='');calls.append(current)
                if type(index) in (int,float):by_index[index]=current
                if key:
                    by_id[key]=current
                    if not current['id']:current['id']=key
                function=raw.get('function',{})
                if not current['name'] and function.get('name'):current['name']=function['name']
                delta=function.get('arguments','')
                if not isinstance(delta,str):raise ValueError('收到的工具参数片段不是原始字符串')
                current['arguments']+=delta
    native=[call for call in response['content'] if call.get('type')=='toolCall']
    if len(calls)!=len(native) or response_id!=response.get('responseId'):
        raise ValueError('工具参数片段与SDK响应的调用数或身份不符')
    for raw,call in zip(calls,native):
        if (raw['id'],raw['name'])!=(call['id'],call['name']):raise ValueError('工具参数片段的调用身份被改变')
        try:
            value=json.loads(raw['arguments'],parse_constant=_invalid_constant);valid=isinstance(value,dict)
        except ValueError:valid=False
        if valid:
            if call.get('argumentsError') or _json_value(value)!=_json_value(call['arguments']):
                raise ValueError('SDK工具参数偏离收到的JSON，不能补写、改型或修复')
        elif not isinstance(call.get('argumentsError'),str) or raw['arguments'] not in call['argumentsError']:
            raise ValueError('畸形原始参数未保留为SDK参数错误，不能追认成功')


def verify(directory,number,response):
    directory=Path(directory)
    receipt_path=directory/f'provider-tool-deltas-{number}.json'
    receipt=json.loads(receipt_path.read_text())
    filename=f'provider-tool-deltas-{number}.ndjson';data_path=directory/filename
    if (receipt.get('version')!=VERSION or receipt.get('request_number')!=number or receipt.get('file')!=filename
            or receipt.get('closure')!='assistant_message' or receipt.get('assistant_stop_reason')!=response.get('stopReason')
            or receipt.get('captured_before_sdk_tool_assembly') is not True or receipt.get('network_bytes_captured') is not False):
        raise ValueError('工具参数片段的身份、SDK前置位置或结束证明不完整')
    fingerprint=file_fingerprint(data_path)
    if fingerprint['sha256']!=receipt.get('sha256') or data_path.stat().st_size!=receipt.get('bytes'):
        raise ValueError('工具参数片段正文摘要或字节数不符')
    previous=0;count=0;records=[]
    with data_path.open() as stream:
        for line in stream:
            record=json.loads(line);event=record.get('event_number')
            if (set(record)!={'event_number','response_id','choices'} or type(event) is not int
                    or not previous<event<=receipt['provider_events_seen'] or not isinstance(record['choices'],list)):
                raise ValueError('工具参数片段事件顺序或字段不符')
            previous=event;count+=1;records.append(record)
    if not count or count!=receipt.get('records'):
        raise ValueError('工具参数片段记录缺失或数量不符')
    verify_calls(records,response)
    return [data_path,receipt_path]
