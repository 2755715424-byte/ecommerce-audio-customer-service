"""仅补充听书演示指南，不删除或覆盖已维护的知识。"""
from sqlalchemy import select
from atguigu.app.models.models import KnowledgeChunk, FaqEntry
from atguigu.infrastructure.db import async_session_factory
from atguigu.common.event_loop import run_async

GUIDES = {
    "听书·退款申请指南（演示）": "退款申请需要订单号、退款原因、退款类型。提交前会请用户确认。申请提交不代表退款成功或到账，受理结果以退款记录为准。本实训未配置统一退款期限或无条件退款承诺。",
    "听书·会员权益指南（演示）": "会员等级、会员有效期与在售套餐以实时会员数据为准。专辑购买和播放权限可能不同，需查看对应内容权益，不能承诺会员可免费收听全站内容。",
    "听书·下载缓存指南（演示）": "下载和离线缓存取决于内容授权、用户权益及客户端支持。本实训未连接客户端缓存状态，请查看客户端对应内容的下载入口，有异常可提交播放问题工单。",
    "听书·版权说明（演示）": "内容使用需遵守对应版权授权范围。疑似侵权可提交投诉，提供书名、章节和问题描述，由人工客服核实。",
    "听书·播放问题指南（演示）": "播放异常可先检查网络、客户端版本和购买权益；仍无法播放时，可提供关联订单和问题描述提交播放类工单，也可转人工客服。",
}

FAQS = [
    ('demo-membership', '会员有哪些权益？', '会员', ['会员权益', 'vip', '免费收听'], '听书·会员权益指南（演示）'),
    ('demo-refund', '申请退款有哪些规则？', '退款', ['退款规则', '退钱', '退款条件'], '听书·退款申请指南（演示）'),
    ('demo-download', '下载和离线缓存有哪些限制？', '下载', ['下载规则', '离线', '缓存'], '听书·下载缓存指南（演示）'),
    ('demo-copyright', '音频版权和转载授权如何处理？', '版权', ['版权说明', '授权', '转载', '侵权'], '听书·版权说明（演示）'),
]

async def main():
    async with async_session_factory() as session:
        for name,content in GUIDES.items():
            exists=await session.scalar(select(KnowledgeChunk.id).where(KnowledgeChunk.file_name==name))
            if not exists:
                session.add(KnowledgeChunk(file_name=name,content=content))
        for key, question, category, keywords, source in FAQS:
            if await session.get(FaqEntry, key) is None:
                session.add(FaqEntry(id=key, question=question, category=category, keywords=keywords,
                    answer=GUIDES[source], source=source, enabled=True, is_demo=True))
        await session.commit()
    print('Listening demo guides ready; existing knowledge preserved.')

if __name__=='__main__':
    run_async(main())
