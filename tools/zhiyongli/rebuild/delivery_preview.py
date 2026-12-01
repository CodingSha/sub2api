"""仅在127.0.0.1展示交付报告；不开放原始文件、模型请求或任意目录。"""
import argparse
from html import escape
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import re
from urllib.parse import parse_qs,urlsplit

from .inventory import save


def handler(root,queue,accounts):
    root=Path(root).resolve();rows=json.loads(Path(queue).read_text())['queue']
    labels={str(key):value['user_email'] for key,value in json.loads(Path(accounts).read_text())['accounts'].items()}
    users=sorted({str(row['user_id']) for row in rows},key=int)
    style='''*{box-sizing:border-box}body{margin:0;color:#1f2937;background:#fff;font:14px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}
main{max-width:1240px;margin:auto;padding:32px 40px}h1{font-size:26px;margin:0 0 24px}form{display:flex;align-items:center;gap:12px;margin:0 0 24px}
select,button{font:inherit;border:1px solid #d1d5db;border-radius:6px;background:white;padding:7px 12px}button{cursor:pointer}table{width:100%;border-collapse:collapse}
th,td{text-align:left;padding:12px 16px;border-bottom:1px solid #e5e7eb}th{font-weight:500;color:#6b7280}td:first-child{padding-left:0}a{color:#047857;text-decoration:none}a:hover{text-decoration:underline}
.muted{color:#6b7280}.attention{color:#92400e}.score{font-size:18px;font-weight:600;font-variant-numeric:tabular-nums}.delivery-nav{max-width:1240px;margin:auto;padding:18px 40px;border-bottom:1px solid #e5e7eb;display:flex;gap:24px;font:14px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}'''
    class Handler(BaseHTTPRequestHandler):
        def send(self,body,status=200):
            data=body.encode();self.send_response(status)
            self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers();self.wfile.write(data)

        def do_GET(self):
            url=urlsplit(self.path)
            if url.path=='/':
                args=parse_qs(url.query);kind=args.get('kind',['month'])[0];user=args.get('user',[''])[0]
                if kind not in {'month','week'} or user and user not in users:return self.send('报告范围无效',400)
                entries=[dict(user_id=value,key='202611',kind='month') for value in users] if kind=='month' else [
                    dict(user_id=str(row['user_id']),key=row['week_start'].replace('-',''),kind='week')
                    for row in sorted(rows,key=lambda row:(int(row['user_id']),row['week_start']))]
                options='<option value="">全部用户</option>'+''.join('<option value="'+value+'"'+(' selected' if value==user else '')+'>'+escape(labels.get(value,'用户 '+value))+'</option>' for value in users)
                body='<main><h1>智用力评审报告</h1><form><label>用户 <select name="user">'+options+'</select></label><label>周期 <select name="kind"><option value="month"'+(' selected' if kind=='month' else '')+'>月报</option><option value="week"'+(' selected' if kind=='week' else '')+'>周报</option></select></label><button>查看</button></form><table><thead><tr><th>用户</th><th>周期</th><th>总分</th><th>评级</th><th>状态</th><th></th></tr></thead><tbody>'
                for entry in entries:
                    if user and entry['user_id']!=user:continue
                    path=root/kind/('user'+entry['user_id'])/entry['key'];state=path/'delivery-state.json'
                    value=json.loads(state.read_text()) if state.exists() else dict(status='not_started')
                    calc=value.get('calculation',{});status=value['status']
                    text={'not_started':'未开始','running':'评审中','needs_attention':'待处理','report_ready':'待验收','facts_ready':'待周期综合'}[status]
                    if status=='report_ready' and calc.get('status')=='data_pending':text='待复核'
                    if status=='report_ready' and calc.get('status')=='observation_only':text='分维评价'
                    period='2026年11月' if kind=='month' else entry['key'][:4]+'-'+entry['key'][4:6]+'-'+entry['key'][6:]+' 起'
                    link='<a href="/'+kind+'/user'+entry['user_id']+'/'+entry['key']+'">阅读报告</a>' if status=='report_ready' and (path/'report.html').exists() else ''
                    if status=='needs_attention':
                        link='<a href="/status/'+kind+'/user'+entry['user_id']+'/'+entry['key']+'">查看原因</a>'
                        if value.get('partial_report'):link+=' · <a href="/'+kind+'/user'+entry['user_id']+'/'+entry['key']+'">已整理过程</a>'
                    body+='<tr><td>'+escape(labels.get(entry['user_id'],'用户 '+entry['user_id']))+'</td><td>'+period+'</td><td class="score">'+escape(calc.get('score') or '—')+'</td><td>'+escape(calc.get('rating') or '—')+'</td><td class="'+('attention' if status=='needs_attention' else 'muted')+'">'+text+'</td><td>'+link+'</td></tr>'
                return self.send('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>智用力评审报告</title><style>'+style+'</style>'+body+'</tbody></table></main></html>')
            match=re.fullmatch(r'/status/(week|month)/user([0-9]+)/([0-9]{6,8})',url.path)
            if match:
                kind,user,key=match.groups();path=root/kind/('user'+user)/key/'delivery-state.json'
                if user not in users or not path.is_file():return self.send('未找到评审记录',404)
                value=json.loads(path.read_text());phase={'selection':'选材','facts':'取证','fact_review':'复查','assessment':'评分','completed':'报告生成'}[value['phase']]
                return self.send('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>评审执行记录</title><style>'+style+'</style><main><a href="/">全部报告</a><h1>评审执行记录</h1><p>用户：'+escape(labels.get(user,'用户 '+user))+'</p><p>阶段：'+phase+'</p><p>'+escape(value.get('failure_summary',value.get('reason','')))+'</p></main></html>')
            match=re.fullmatch(r'/(week|month)/user([0-9]+)/([0-9]{6,8})',url.path)
            if match:
                kind,user,key=match.groups();path=root/kind/('user'+user)/key/'report.html'
                if user not in users or not path.is_file():return self.send('报告尚未生成',404)
                nav='<style>'+style+'</style><nav class="delivery-nav"><a href="/">全部报告</a><a href="/?kind=month&user='+user+'">本用户月报</a><a href="/?kind=week&user='+user+'">本用户周报</a><span>'+escape(labels.get(user,'用户 '+user))+'</span></nav>'
                return self.send(path.read_text().replace('<body>','<body>'+nav,1))
            return self.send('未找到报告',404)

        def log_message(self,*args):pass
    return Handler


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['root','queue','accounts']:parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--port',type=int,default=52329);args=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),handler(args.root,args.queue,args.accounts))
    url='http://127.0.0.1:'+str(server.server_port)+'/'
    save(args.root/'preview-server.json',dict(url=url,scope='local_report_allowlist'))
    print(url,flush=True);server.serve_forever()


if __name__=='__main__':main()
