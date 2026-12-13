"""候选取证的原文标题上下文；不推断文档权威、型号、数量或适用性。"""
import hashlib
import re
import zlib

from .timeline import digest


def heading_windows(text, start, end):
    """保留命中起点的ATX标题层级及命中内标题；代码围栏内的井号不作标题。"""
    if type(start) is not int or type(end) is not int or not 0<=start<end<=len(text):
        raise ValueError('标题窗口的原文坐标无效')
    stack=[];required={};fence=None;position=0
    for line in text.splitlines(keepends=True):
        if position>=end:break
        stripped=line.lstrip(' ')
        token=re.match(r'(`{3,}|~{3,})',stripped) if len(line)-len(stripped)<=3 else None
        if token:
            marker=token.group(1)
            if fence is None:fence=marker
            elif marker[0]==fence[0] and len(marker)>=len(fence) and not stripped[len(marker):].strip():fence=None
        elif fence is None:
            match=re.match(r' {0,3}(#{1,6})[ \t]+\S',line)
            if match:
                level=len(match.group(1))
                stack=[row for row in stack if row[0]<level]
                # 只交付有限原文前缀；未交付的长标题部分不冒称已读。
                window=dict(start=position,end=position+min(len(line.rstrip('\r\n')),600))
                stack.append((level,window))
        if position<=start<position+len(line) or start<=position<end:
            for _,window in stack:required[digest(window)]=window
        position+=len(line)
    return list(required.values())


def requirements(evidence, refs):
    """只为已读工具正文定位标题；未读、非法引用仍由原事实合同处理。"""
    bodies={};windows={}
    for ref in refs:
        try:
            proof=evidence.cite(ref);row=evidence._row(ref['event_id'])
        except ValueError:continue
        if row['kind']!='tool_result' or not proof.get('quote'):continue
        sha=row['body_sha256']
        if sha not in bodies:
            raw=zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?',(sha,)).fetchone()[0])
            if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('来源标题上下文的原文摘要不符')
            bodies[sha]=raw.decode()
        for piece in heading_windows(bodies[sha],proof['start'],proof['end']):
            value=dict(event_id=evidence.reverse[row['id']],**piece);windows[digest(value)]=value
    return list(windows.values())
