"""验证实际业务只读查询及可回滚的 FAQ/文档检索，不创建退款或工单。"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'ecommerce-service'))
sys.path.insert(0, str(ROOT / 'ai-service'))

from audio_business.database import fetch_all, fetch_one
from audio_business.support.business import BusinessGateway
from atguigu.agent.audio.retrieval import search_sources
from atguigu.agent.audio.runner import Gateway, retrieve
from atguigu.app.models.models import FaqEntry, KnowledgeChunk
from atguigu.app.services.admin import AdminService
from atguigu.common.event_loop import run_async
from atguigu.infrastructure.db import async_engine
from sqlalchemy.ext.asyncio import AsyncSession

report = []


def passed(name, **details):
    report.append({'check': name, 'status': 'passed', **details})
    print('PASS', name, flush=True)


def business_counts():
    return fetch_one('SELECT (SELECT count(*) FROM refund_record) AS refunds, (SELECT count(*) FROM support_ticket) AS tickets')


def business_checks():
    before = business_counts()
    gateway = BusinessGateway()
    for kind in ('audiobook', 'radio_drama', 'course', 'podcast', 'program'):
        result = gateway.read('content', {'contentType': kind}, '', 1)
        rows = result['data']['albums']
        assert all(row['contentType'] == kind for row in rows)
        passed('typed_content_' + kind, matched=len(rows))
    for action in ('payment', 'refund_query'):
        result = gateway.read(action, {}, '', 1)
        assert len(result['data']['records']) <= 10
        passed('read_' + action, matched=len(result['data']['records']))
    sample = fetch_one("""SELECT p.payment_no,o.order_no,o.user_id FROM payment_record p
        JOIN content_order o ON p.pay_subject_type='content_order' AND p.pay_subject_id=o.id ORDER BY p.id LIMIT 1""")
    assert sample
    own = gateway.read('payment', {'paymentNo': sample['payment_no']}, '', sample['user_id'])
    other = gateway.read('payment', {'paymentNo': sample['payment_no']}, '', sample['user_id'] + 1)
    assert len(own['data']['records']) == 1 and not other['data']['records']
    passed('payment_ownership')
    sample = fetch_one("""SELECT r.refund_no,o.user_id FROM refund_record r JOIN payment_record p ON p.id=r.payment_id
        JOIN content_order o ON p.pay_subject_type='content_order' AND p.pay_subject_id=o.id ORDER BY r.id LIMIT 1""")
    assert sample, '需要已有的退款样本（此脚本不会创建退款）'
    assert gateway.read('refund_query', {'refundNo': sample['refund_no']}, '', sample['user_id'])['data']['records']
    assert not gateway.read('refund_query', {'refundNo': sample['refund_no']}, '', sample['user_id'] + 1)['data']['records']
    passed('refund_ownership')
    assert not gateway.read('payment', {'paymentNo': "' OR 1=1 --"}, '', 1)['data']['records']
    passed('parameterized_payment_query')
    recent = gateway.read('payment', {'timeRange': 'today'}, '', 1)
    assert all(str(row['created_at'])[:10] == str(__import__('audio_business.utils', fromlist=['local_now']).local_now().date()) for row in recent['data']['records'])
    passed('payment_time_range')
    assert business_counts() == before
    passed('read_queries_did_not_create_refunds_or_tickets')
    passed('existing_catalog_data', counts=fetch_all('SELECT album_type,count(*) AS count FROM audio_album GROUP BY album_type'))


async def retrieval_checks():
    # 与正常启动相同的增量建表；不触碰既有表或数据。
    async with async_engine.begin() as connection:
        await connection.run_sync(lambda conn: FaqEntry.__table__.create(conn, checkfirst=True))
    async with async_engine.connect() as connection:
        transaction = await connection.begin()
        try:
            async with AsyncSession(bind=connection, join_transaction_mode='create_savepoint', expire_on_commit=False) as session:
                service = AdminService(session)
                values = dict(question='星云设备如何启用？', answer='在设备菜单启用星云开关。', keywords=['彗星按钮'], category='设备', source='回滚验证资料', enabled=True, is_demo=True)
                saved = await service.save_faq(values)
                entries = await service.list_faqs()
                assert any(entry['id'] == saved['id'] for entry in entries)
                hits = await search_sources(session, '彗星按钮', 'faq')
                assert hits[0]['id'] == saved['id']
                passed('faq_create_and_keyword_retrieval')
                hits, calls = await retrieve(session, '星云设备如何启用', 'faq', SimpleNamespace(id='verify'))
                assert hits[0]['kind'] == 'faq' and calls[0].tool_name == 'search_faq'
                answer = Gateway('', SimpleNamespace(id='verify'), hits).knowledge('星云设备如何启用', 'faq')
                assert '演示资料' in answer['reply'] and answer['data']['sources'][0]['source'] == values['source']
                passed('faq_priority_citation_and_demo_label')
                await service.save_faq({**values, 'enabled': False}, saved['id'])
                assert not await search_sources(session, '彗星按钮', 'faq')
                passed('disabled_faq_not_retrieved')
                name = '回滚验证文档-' + uuid4().hex + '.md'
                text = '# 设备同步指南\n' + ('一般设备说明。\n' * 160) + '\n琥珀设备同步操作入口位于设置面板。'
                count = await service.upload_knowledge(name, text.encode('utf-8'))
                assert count > 1
                hits, calls = await retrieve(session, '琥珀设备同步操作', 'faq', SimpleNamespace(id='verify'))
                assert hits and hits[0]['kind'] == 'knowledge' and '琥珀' in hits[0]['content']
                assert [call.tool_name for call in calls] == ['search_faq', 'search_knowledge']
                passed('document_upload_split_and_faq_fallback', chunks=count)
                session.add(KnowledgeChunk(file_name='旧版整篇文档', content=('一般说明。' * 300) + '青铜设备导出数据请前往设备设置。'))
                await session.flush()
                hits = await search_sources(session, '青铜设备导出数据', 'knowledge')
                assert hits and '青铜' in hits[0]['content']
                assert len(hits[0]['content']) <= 700
                passed('legacy_document_passage_retrieval')
                hits, _ = await retrieve(session, '火星移民落户规则', 'faq', SimpleNamespace(id='verify'))
                assert not hits
                assert Gateway('', SimpleNamespace(id='verify'), []).knowledge('火星移民落户规则')['handoff_summary']
                passed('no_evidence_handoff')
        finally:
            await transaction.rollback()
    await async_engine.dispose()
    passed('temporary_faq_and_documents_rolled_back')


if __name__ == '__main__':
    business_checks()
    run_async(retrieval_checks())
    (ROOT / '检索验证结果.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'{len(report)} actual database checks passed. No business writes.')
