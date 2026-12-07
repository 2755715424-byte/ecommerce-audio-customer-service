"""中文关键词、同义词和 BM25 相关性检索；FAQ 与文档共用评分及来源格式。"""
from __future__ import annotations

import math
import re
from collections import Counter

from sqlalchemy import Text, cast, or_, select

from atguigu.app.models.models import FaqEntry, KnowledgeChunk

ALIASES = {
    '会员': ('会员', 'vip'),
    '退款': ('退款', '退钱', '退费'),
    '下载': ('下载', '缓存', '离线'),
    '版权': ('版权', '授权', '转载', '侵权'),
    '播放': ('播放', '收听', '卡顿', '听不了'),
    '账号': ('账号', '账户', '登录'),
    '工单': ('工单', '投诉'),
    '支付': ('支付', '付款', '扣款'),
}
STOP = set('请问 帮我 一下 我的 你们 平台 规则 政策 指南 问题 什么 怎么 如何 可以 是否 有没有 告诉 一般 通常'.split())


def normalize(text):
    text = text.lower()
    for canonical, aliases in ALIASES.items():
        for alias in aliases:
            text = text.replace(alias, canonical)
    return text


def terms(text):
    text = normalize(text)
    result = re.findall(r'[a-z0-9]{2,}', text)
    for run in re.findall(r'[一-鿿]+', text):
        result.extend(run[i:i + 2] for i in range(len(run) - 1) if run[i:i + 2] not in STOP)
    return result


def split_text(content, size=700, overlap=80):
    content = content.replace('\r\n', '\n').strip()
    if not content:
        return []
    # 优先在段落或句号处截断，旧版整篇文档也在查询时按同样方式分段。
    chunks = []
    start = 0
    while start < len(content):
        end = min(start + size, len(content))
        if end < len(content):
            boundary = max(content.rfind('\n', start + size // 2, end), content.rfind('。', start + size // 2, end))
            if boundary > start:
                end = boundary + 1
        chunks.append(content[start:end].strip())
        if end == len(content):
            break
        start = max(start + 1, end - overlap)
    return [chunk for chunk in chunks if chunk]


def rank_records(query, records, limit=4):
    """拒绝只共享“规则”等泛词的片段；多个主题必须同时有证据。"""
    query_tokens = set(terms(query))
    if not query_tokens:
        return []
    topics = {topic for topic in ALIASES if topic in normalize(query)}
    documents = [Counter(terms(r['file_name'] + '\n' + r['content'] + '\n' + ' '.join(r.get('keywords', [])))) for r in records]
    average = sum(sum(doc.values()) for doc in documents) / max(len(documents), 1) or 1
    ranked = []
    for record, doc in zip(records, documents):
        body = normalize(record['file_name'] + '\n' + record['content'] + '\n' + ' '.join(record.get('keywords', [])))
        if topics and not all(topic in body for topic in topics):
            continue
        matched = query_tokens & doc.keys()
        if not matched:
            continue
        # 短句里只要撞上一个词（如“处理”）就命中政策，等于乱答；短句要求更高覆盖率。
        if not topics:
            needed = 0.5 if len(query_tokens) <= 3 else 0.3
            if len(matched) / len(query_tokens) < needed:
                continue
            if len(query_tokens) >= 3 and len(matched) < 2:
                continue
        length = sum(doc.values())
        score = 0.0
        for term in matched:
            frequency = sum(term in candidate for candidate in documents)
            idf = math.log(1 + (len(documents) - frequency + .5) / (frequency + .5))
            tf = doc[term]
            score += idf * tf * 2.2 / (tf + 1.2 * (.25 + .75 * length / average))
        score += 2 * len(set(terms(record['file_name'])) & query_tokens) / len(query_tokens)
        ranked.append({**record, 'score': round(score, 4)})
    # 有正式来源时优先正式来源；演示内容仍带明确标记，不能伪装成已发布政策。
    ranked.sort(key=lambda item: (not item.get('is_demo', False), item['score']), reverse=True)
    return ranked[:limit]


async def search_sources(session, query, kind):
    words = list(dict.fromkeys(terms(query)))[:60]
    for topic, aliases in ALIASES.items():
        if topic in normalize(query):
            words.extend(aliases)
    if not words:
        return []
    records = []
    if kind == 'faq':
        rows = (await session.scalars(select(FaqEntry).where(
            FaqEntry.enabled.is_(True),
            or_(*(or_(FaqEntry.question.icontains(word), FaqEntry.answer.icontains(word), FaqEntry.category.icontains(word), cast(FaqEntry.keywords, Text).icontains(word)) for word in words)),
        ).order_by(FaqEntry.updated_at.desc()).limit(1000))).all()
        records = [{'id': row.id, 'file_name': row.question, 'content': row.answer,
                    'keywords': row.keywords, 'source': row.source, 'kind': 'faq',
                    'is_demo': row.is_demo, 'updated_at': row.updated_at.isoformat()} for row in rows]
    else:
        rows = (await session.scalars(select(KnowledgeChunk).where(
            or_(*(or_(KnowledgeChunk.content.icontains(word), KnowledgeChunk.file_name.icontains(word)) for word in words)),
        ).order_by(KnowledgeChunk.created_at.desc()).limit(1000))).all()
        for row in rows:
            for index, passage in enumerate(split_text(row.content)):
                records.append({'id': row.id, 'passage': index + 1, 'file_name': row.file_name,
                                'content': passage, 'source': row.file_name, 'kind': 'knowledge',
                                'is_demo': '演示' in row.file_name, 'updated_at': row.created_at.isoformat()})
    return rank_records(query, records)
