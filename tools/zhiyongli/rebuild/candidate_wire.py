"""候选原文的无损表格编码；原有行号、坐标、文字与特殊标记均保留。"""
from copy import deepcopy
from collections import Counter
import json


COLUMNS = ['span_id', 'start', 'end', 'text']
DEFAULT_FIELDS = {'protocol_role','kind','side','requires_input_attribution','chars','truncated','restricted',
                  'context_group','occurred_at','source_issues','offset_unit'}


def records(value):
    if 'event_id' in value and 'spans' in value:
        return [value]
    return value.get('records', [])


def decode(value):
    from .candidate_navigation import WIRE_FIELDS
    if set(value)&WIRE_FIELDS:
        from .candidate_navigation import decode as navigation_decode
        return navigation_decode(value)
    if 'span_columns' not in value:
        if 'record_defaults' in value:raise ValueError('共享来源字段缺少原文编码声明')
        return value
    if value['span_columns'] != COLUMNS:
        raise ValueError('原文表格列定义不符')
    result=deepcopy(value);result.pop('span_columns')
    defaults=result.pop('record_defaults',{})
    if not isinstance(defaults,dict) or set(defaults)-DEFAULT_FIELDS:
        raise ValueError('共享来源字段超出允许的元数据范围')
    for record in records(result):
        # 单条显式值覆盖同页共享值；坐标、原文和行号永不共享或补造。
        for key,item in defaults.items():record.setdefault(key,deepcopy(item))
        restored=[]
        for row in record.get('spans',[]):
            if isinstance(row,dict):
                restored.append(row);continue
            if (not isinstance(row,list) or len(row)!=4 or not isinstance(row[0],str)
                    or type(row[1]) is not int or type(row[2]) is not int
                    or row[1]<0 or row[2]<row[1] or not isinstance(row[3],str)):
                raise ValueError('原文表格行的编号、坐标或文字不符')
            restored.append(dict(zip(COLUMNS,row)))
        if 'spans' in record:record['spans']=restored
    return result


def encode(value):
    """去掉重复列名和同页来源字段；原文及特殊结构不变，无节省则保留原格式。"""
    if 'navigation_encoding' in value or 'span_columns' in value or 'record_defaults' in value:
        decode(value)
        return value
    from .candidate_navigation import is_page, encode as navigation_encode
    if is_page(value):return navigation_encode(value)
    result=deepcopy(value);changed=False
    for record in records(result):
        if 'spans' not in record:continue
        packed=[]
        for span in record['spans']:
            if isinstance(span,dict) and set(span)==set(COLUMNS):
                packed.append([span[key] for key in COLUMNS]);changed=True
            else:packed.append(span)
        record['spans']=packed
    if not changed:return value
    result['span_columns']=COLUMNS
    size=lambda row:len(json.dumps(row,ensure_ascii=False).encode())
    rows=records(result)
    if len(rows)>1:
        common=set.intersection(*(set(row) for row in rows))&DEFAULT_FIELDS
        packed=deepcopy(result);defaults={}
        for key in sorted(common):
            counts=Counter(json.dumps(row[key],ensure_ascii=False,sort_keys=True) for row in rows)
            chosen,count=counts.most_common(1)[0]
            if count<2:continue
            defaults[key]=json.loads(chosen)
            for row in records(packed):
                if row[key]==defaults[key]:del row[key]
        if defaults:
            packed['record_defaults']=defaults
            if size(packed)<size(result):result=packed
    return result if size(result)<size(value) else value
