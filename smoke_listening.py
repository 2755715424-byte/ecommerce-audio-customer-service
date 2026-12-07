"""在样本数据库上验证原会话服务、AI、听书业务和人工接待的完整链路。"""
from pathlib import Path
import json
import time
import sys
from uuid import uuid4

import httpx
from dotenv import dotenv_values
from websockets.sync.client import connect

ROOT=Path(__file__).resolve().parent
OUTPUT=ROOT/('人工抢占联调结果.json' if '--human-only' in sys.argv else '联调结果.json')
sys.path.insert(0,str(ROOT/'ecommerce-service'))
from audio_business.database import fetch_one
report=[]
client=httpx.Client(trust_env=False,timeout=100)

def record(name,details=''):
    report.append({'check':name,'status':'passed','details':details})
    print('PASS',name,details,flush=True)
    OUTPUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')

def request(method,port,path,token=None,expected=200,**kwargs):
    headers=kwargs.pop('headers',{})
    if token:
        headers['Authorization']='Bearer '+token
    response=client.request(method,f'http://127.0.0.1:{port}{path}',headers=headers,**kwargs)
    assert response.status_code==expected,(path,response.status_code,response.text[:600])
    return response.json() if response.content else None

def login(user,role):
    return request('POST',8001,'/api/v1/auth/demo-token',json={'user_id':user,'role':role})['access_token']

def history(token):
    return request('GET',8000,'/api/v1/chat/history',token)

def send(token,text='',content=None):
    before=history(token)
    count=len(before['messages'])
    payload={'message_id':'smoke_'+uuid4().hex,'type':'object' if content else 'text','content':content or {'text':text}}
    request('POST',8000,'/api/v1/chat/messages',token,expected=204,json=payload)
    deadline=time.monotonic()+75
    while time.monotonic()<deadline:
        current=history(token)
        fresh=current['messages'][count:]
        replies=[m for m in fresh if m['role']=='AI']
        if replies:
            result=replies[-1]['content']
            assert result.get('kind')!='error',result
            return result
        time.sleep(.3)
    raise AssertionError('AI response timeout')

def main():
    for port in (8000,8001,8002):
        assert request('GET',port,'/health')['status']=='ok'
    record('three original backend services healthy')
    sample=fetch_one("""SELECT o.order_no,o.user_id FROM audio.content_order o
        JOIN audio.payment_record p ON p.pay_subject_type='content_order' AND p.pay_subject_id=o.id AND p.payment_status='success'
        WHERE p.payment_amount>0 AND NOT EXISTS (SELECT 1 FROM audio.refund_record r WHERE r.payment_id=p.id
        AND r.refund_status IN ('requested','approved','success')) ORDER BY o.user_id LIMIT 1""")
    assert sample,'No refundable sample order'
    account='audio_user_'+str(sample['user_id']).zfill(3)
    user=login(account,'user');other=login('audio_user_001','user')
    staff=login('agent_001','staff');staff2=login('agent_002','staff');admin=login('admin_001','admin')
    record('original JWT user/staff/admin login')
    request('GET',8001,'/api/v1/orders',headers={'X-User-Id':'2'},expected=401)
    request('GET',8000,'/api/v1/handoffs',user,expected=403)
    record('unsigned user header and user accessing staff API rejected')
    catalog=request('GET',8001,'/api/v1/audio/catalog',user)['data']
    assert catalog
    orders=request('GET',8001,'/api/v1/audio/orders',user)['data']
    assert orders
    order_no=sample['order_no']
    request('GET',8001,'/api/v1/audio/orders/'+order_no,other,expected=404)
    record('listening catalog/orders and cross-user ownership')
    request('POST',8000,'/api/v1/chat/conversations',user)
    reply=send(user,'查询订单',content={'object_type':'order','object_id':order_no})
    assert order_no in reply['text']
    record('business object -> original worker -> original AgentExecute -> real order query')
    reply=send(user,'查询昨天的播放记录')
    assert reply.get('intent')=='playback'
    record('historical playback query')
    reply=send(user,'会员权益规则')
    assert reply['reply_type']=='ANSWER' and reply.get('data',{}).get('sources')
    record('original knowledge storage and cited retrieval')
    reply=send(user,'我要退款')
    if not reply['audio_state']['currentTask']['slots'].get('orderNo'):
        reply=send(user,content={'object_type':'order','object_id':order_no})
    assert reply['audio_state']['currentTask']['name']=='refund'
    reply=send(user,'查询我的会员')
    assert reply['audio_state']['currentTask']['name']=='refund'
    record('switch membership query and resume suspended refund')
    reply=send(user,'实训联调：购买内容选错')
    reply=send(user,'全额退款')
    task=reply['audio_state']['currentTask']
    assert task['status']=='awaiting_confirmation'
    saved=json.loads(json.dumps(task))
    persisted=request('GET',8000,'/api/v1/chat/state',user)['state']['currentTask']
    assert persisted['actionId']==task['actionId']
    record('refund slots, explicit confirmation and durable state')
    reply=send(user,'确认提交')
    assert reply.get('data',{}).get('refund',{}).get('refundNo'),reply
    refund_no=reply['data']['refund']['refundNo']
    internal=dotenv_values(ROOT/'customer-service/.env')['INTERNAL_SERVICE_TOKEN']
    replay=request('POST',8001,'/internal/v1/audio/tools',user,headers={'X-Internal-Service-Token':internal},
        json={'action':'refund','mode':'commit','slots':saved['slots'],'preview':saved['preview'],'action_id':saved['actionId']})
    assert replay['data']['data']['refund']['refundNo']==refund_no
    record('real sample refund submitted; duplicate commit replays same receipt',refund_no)
    reply=send(user,'我要提交播放异常工单')
    reply=send(user,'无订单')
    reply=send(user,'实训联调：播放一分钟后持续卡顿')
    assert reply['audio_state']['currentTask']['status']=='awaiting_confirmation'
    reply=send(user,'确认提交')
    assert reply.get('data',{}).get('ticketNo'),reply
    record('real sample support ticket submitted',reply['data']['ticketNo'])
    ticket_id=reply['data']['ticketId']
    request('GET',8001,'/api/v1/admin/tickets',user,expected=403)
    request('PATCH',8001,'/api/v1/admin/tickets/'+str(ticket_id),staff,json={'status':'processing','result':'实训联调：已接到播放异常，正在核实'})
    request('PATCH',8001,'/api/v1/admin/tickets/'+str(ticket_id),staff,json={'status':'resolved','result':'实训联调：处理记录保存验证完成'})
    events=request('GET',8001,'/api/v1/admin/tickets/'+str(ticket_id)+'/events',staff)
    assert len(events)==2 and events[-1]['status']=='resolved'
    record('staff ticket follow-up and append-only audit trail')
    reply=send(user,'我要退款')
    reply=send(user,'取消任务')
    assert reply['audio_state']['currentTask'] is None
    record('workflow cancellation clears slots')
    verify_human(user,staff,staff2,admin,account)


def verify_human(user,staff,staff2,admin,account):
    for existing in request('GET',8000,'/api/v1/handoffs',staff):
        if existing['user_id']==account and existing['status']=='WAITING':
            request('POST',8000,'/api/v1/handoffs/'+existing['id']+'/accept',staff,expected=204)
            request('POST',8000,'/api/v1/handoffs/'+existing['id']+'/resolve',staff)
    with connect('ws://127.0.0.1:8000/api/v1/realtime',proxy=None,open_timeout=10) as ws:
        ws.send(json.dumps({'type':'authenticate','token':user}))
        assert json.loads(ws.recv(timeout=10))['event_type']=='connected'
        request('POST',8000,'/api/v1/chat/messages',user,expected=204,json={
            'message_id':'smoke_'+uuid4().hex,'type':'text','content':{'text':'查询最近的播放记录'}})
        request('POST',8000,'/api/v1/chat/handoff',user)
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            event=json.loads(ws.recv(timeout=10))
            if event['conversation_mode']=='QUEUED':
                break
        assert event['conversation_mode']=='QUEUED'
        record('visible transfer control -> durable queue -> Redis -> original WebSocket')
        queue=request('GET',8000,'/api/v1/handoffs',staff)
        handoff=next(h for h in queue if h['user_id']==account)
        hid=handoff['id']
        request('POST',8000,'/api/v1/handoffs/'+hid+'/accept',staff,expected=204)
        request('POST',8000,'/api/v1/handoffs/'+hid+'/accept',staff2,expected=409)
        request('POST',8000,'/api/v1/handoffs/'+hid+'/messages',staff2,expected=403,json={'text':'不允许越权回复'})
        request('POST',8000,'/api/v1/handoffs/'+hid+'/resolve',staff2,expected=403)
        record('original human acceptance, duplicate accept and assignee authorization')
        count=sum(m['role']=='AI' for m in history(user)['messages'])
        request('POST',8000,'/api/v1/chat/messages',user,expected=204,json={'message_id':'smoke_'+uuid4().hex,'type':'text','content':{'text':'人工联调：请帮忙核实工单'}})
        request('POST',8000,'/api/v1/handoffs/'+hid+'/messages',staff,json={'text':'人工联调：已看到您的问题，正在核实。'})
        time.sleep(1.3)
        current=history(user)
        assert current['conversation_mode']=='HUMAN'
        assert sum(m['role']=='AI' for m in current['messages'])==count
        assert any(m['role']=='HUMAN' and '正在核实' in m['content'].get('text','') for m in current['messages'])
        record('human chat persists and AI remains paused')
        request('POST',8000,'/api/v1/handoffs/'+hid+'/resolve',staff)
        assert history(user)['conversation_mode']=='AI'
    reply=send(user,'查询最近的播放记录')
    assert reply.get('intent')=='playback'
    record('resolve human service -> AI resumes on original conversation')
    with client.stream('GET','http://127.0.0.1:8000/api/v1/chat/events',headers={'Authorization':'Bearer '+user,'Last-Event-ID':'0'}) as response:
        assert response.status_code==200
        assert 'text/event-stream' in response.headers['content-type']
        assert next(response.iter_lines()).startswith('id:')
    record('SSE replay shares original durable realtime events')
    for port,path in [(8000,'/api/v1/admin/metrics'),(8001,'/api/v1/admin/summary'),(8002,'/api/v1/admin/metrics'),(8002,'/api/v1/runs'),(8002,'/api/v1/knowledge')]:
        assert request('GET',port,path,admin) is not None
    record('original admin metrics, run traces and knowledge management')
    for port in (5173,5174):
        response=client.get(f'http://127.0.0.1:{port}/')
        assert response.status_code==200 and '小二听书' in response.text
    record('both original Vue frontends served')
    OUTPUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('ALL PASSED:',len(report),flush=True)

if __name__=='__main__':
    if '--human-only' in sys.argv:
        verify_human(login('audio_user_002','user'),login('agent_001','staff'),login('agent_002','staff'),login('admin_001','admin'),'audio_user_002')
    else:
        main()
