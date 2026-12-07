import copy
from types import SimpleNamespace
import pytest
from atguigu.agent.audio.flows import AudioFlowManager
from atguigu.agent.audio.models import MessageRequest
from atguigu.agent.audio.runner import restore_state, parse_message

class Gateway:
    def __init__(self):
        self.writes=[]
    def read(self,action,slots,text,user_id):
        return {"reply":"查询成功", "data":{"action":action,"slots":dict(slots)}}
    def prepare_refund(self,slots,user_id):
        return {"items":[{"refundAmount":"5.00"}]}
    def prepare_ticket(self,slots,user_id):
        return {}
    def write(self,action,slots,preview,user_id,action_id):
        self.writes.append((action,copy.deepcopy(slots),action_id))
        return {"reply":"申请已提交", "data":{"id":"test"}}
    def knowledge(self,text,action='knowledge'):
        return {"reply":"规则证据", "data":{"sources":["test"]}}

def state():
    return {"currentTask":None,"suspendedTasks":[],"context":{}}

def turn(manager,current,text='',**kwargs):
    return manager.advance('conv',1,current,MessageRequest(messageId='test',text=text,**kwargs),[])

def test_refund_needs_confirmation_and_collects_all_slots():
    gateway=Gateway();manager=AudioFlowManager(gateway);current=state()
    assert '订单号' in turn(manager,current,'我要退款')['reply']
    turn(manager,current,'ORD001')
    turn(manager,current,'买错了')
    preview=turn(manager,current,'全额退款')
    assert '确认提交' in preview['reply'] and not gateway.writes
    assert current['currentTask']['status']=='awaiting_confirmation'
    turn(manager,current,'确认提交')
    assert len(gateway.writes)==1 and current['currentTask'] is None

def test_switch_query_restores_refund_slots():
    manager=AudioFlowManager(Gateway());current=state()
    turn(manager,current,'我要退款');turn(manager,current,'ORD001')
    reply=turn(manager,current,'查询我的会员')
    assert '恢复' in reply['reply']
    assert current['currentTask']['name']=='refund'
    assert current['currentTask']['slots']['orderNo']=='ORD001'

def test_change_order_invalidates_old_confirmation():
    gateway=Gateway();manager=AudioFlowManager(gateway);current=state()
    turn(manager,current,'我要退款',slots={'orderNo':'ORD001','refundReason':'买错了','refundType':'full'})
    old=current['currentTask']['actionId']
    turn(manager,current,'ORD002')
    assert current['currentTask']['actionId']!=old
    assert 'refundReason' not in current['currentTask']['slots']
    turn(manager,current,'确认提交')
    assert not gateway.writes

def test_cancel_does_not_leak_slots():
    manager=AudioFlowManager(Gateway());current=state()
    turn(manager,current,'我要退款');turn(manager,current,'ORD001');turn(manager,current,'取消任务')
    assert current['currentTask'] is None and not current['context']
    assert '订单号' in turn(manager,current,'我要退款')['reply']

def test_ticket_no_order_collects_description_and_confirms():
    gateway=Gateway();manager=AudioFlowManager(gateway);current=state()
    turn(manager,current,'我要提交播放异常工单')
    turn(manager,current,'无订单');turn(manager,current,'每次听到一分钟就卡住')
    assert current['currentTask']['status']=='awaiting_confirmation'
    assert not gateway.writes
    turn(manager,current,'确认提交')
    assert gateway.writes[0][0]=='ticket'

def test_playback_book_is_not_second_content_intent():
    manager=AudioFlowManager(Gateway());current=state()
    result=turn(manager,current,'《三体》昨天听到哪一章')
    assert result['data']['action']=='playback'
    assert result['data']['slots']=={'bookName':'三体','timeRange':'yesterday'}

def test_ambiguous_request_keeps_current_task():
    manager=AudioFlowManager(Gateway());current=state()
    turn(manager,current,'我要退款')
    reply=turn(manager,current,'我要退款并查询订单状态')
    assert '先办理' in reply['reply']
    assert current['currentTask']['name']=='refund'

def test_state_restores_across_human_messages_without_aliasing():
    original=state();original['currentTask']={'name':'refund','slots':{'orderNo':'ORD001'}}
    history=[{'role':'AI','content':{'audio_state':original}}, {'role':'HUMAN','content':{'text':'客服已结束'}}]
    restored=restore_state(history);restored['currentTask']['slots']['orderNo']='ORD002'
    assert original['currentTask']['slots']['orderNo']=='ORD001'

def test_object_message_and_merged_confirmation():
    request=SimpleNamespace(turn_id='t',message=[{'content':{'object_type':'book','object_id':'2','book_name':'三体'}}])
    assert parse_message(request).object.albumId==2
    request.message=[{'content':{'text':'确认提交'}},{'content':{'text':'确认提交'}}]
    assert parse_message(request).text=='确认提交'


@pytest.mark.parametrize(('text', 'intent'), [
    ('查询我的退款进度', 'refund_query'),
    ('我的退款什么时候到账', 'refund_query'),
    ('退款记录 ORD001', 'refund_query'),
    ('退款单号 RF12345', 'refund_query'),
    ('RF12345', 'refund_query'),
    ('查支付情况', 'payment'),
    ('PAY12345', 'payment'),
    ('订单 ORD001 支付成功了吗', 'payment'),
    ('查询充值记录', 'payment'),
    ('会员有哪些权益', 'faq'),
    ('退款多久到账', 'faq'),
    ('下载规则是什么', 'faq'),
    ('版权说明', 'faq'),
    ('平台使用指南', 'knowledge'),
    ('常见问题', 'knowledge'),
    ('《规则怪谈》作者是谁', 'content'),
    ('《会员退款指南》有声书', 'content'),
    ('《三体》', 'content'),
    ('能不能退款', 'faq'),
    ('退费政策', 'faq'),
])
def test_read_and_policy_routes(text, intent):
    manager = AudioFlowManager(Gateway())
    assert manager.detect(MessageRequest(messageId='route', text=text), None) == [intent]


def test_refund_lookup_does_not_prepare_or_submit_refund():
    gateway = Gateway()
    manager = AudioFlowManager(gateway)
    current = state()
    result = turn(manager, current, '查询退款进度 ORD001')
    assert result['data']['action'] == 'refund_query'
    assert result['data']['slots'] == {'orderNo': 'ORD001'}
    assert current['currentTask'] is None and not gateway.writes


def test_lookup_during_refund_preserves_pending_confirmation():
    gateway = Gateway()
    manager = AudioFlowManager(gateway)
    current = state()
    turn(manager, current, '我要退款', slots={'orderNo': 'ORD001', 'refundReason': '买错了', 'refundType': 'full'})
    action_id = current['currentTask']['actionId']
    result = turn(manager, current, '查询这个订单的支付记录')
    assert result['data']['action'] == 'payment'
    assert result['data']['slots']['orderNo'] == 'ORD001'
    assert current['currentTask']['actionId'] == action_id
    assert not gateway.writes


def test_recent_payment_query_does_not_inherit_stale_order():
    manager = AudioFlowManager(Gateway())
    current = state()
    turn(manager, current, '查询订单 ORD001')
    result = turn(manager, current, '查询最近七天支付记录')
    assert result['data']['slots'] == {'timeRange': 'last7days'}


def test_short_refund_progress_question_is_not_saved_as_refund_reason():
    manager = AudioFlowManager(Gateway())
    current = state()
    turn(manager, current, '我要退款')
    turn(manager, current, 'ORD001')
    result = turn(manager, current, '退款进度')
    assert result['data']['action'] == 'refund_query'
    assert current['currentTask']['name'] == 'refund'
    assert 'refundReason' not in current['currentTask']['slots']


@pytest.mark.parametrize(('text', 'kind'), [
    ('推荐儿童故事', 'children_story'), ('有哪些睡前故事', 'children_story'),
    ('推荐童话故事', 'children_story'), ('有哪些广播剧', 'radio_drama'),
    ('推荐知识课程', 'course'), ('推荐播客', 'podcast'), ('推荐有声书', 'audiobook'),
])
def test_all_audio_channel_questions_reach_content_gateway(text, kind):
    result = turn(AudioFlowManager(Gateway()), state(), text)
    assert result['data']['action'] == 'content'
    assert result['data']['slots']['contentType'] == kind
