"""Shared presentation channels for imported content; never rewrite source album_type.

Legacy CSVs flattened stories, dramas and courses into audiobook/program. Only
explicit source categories/titles are promoted; multi-narrator books and arbitrary
programs are not evidence of drama/podcast. Reviewed course titles below come
from the supplied audio_album.csv, not generated content tags.
"""
import re
from .database import fetch_one

CHANNELS = {
    'audiobook': ('有声书', '小说、文学与经典作品'),
    'radio_drama': ('广播剧', '角色配音，听见故事现场'),
    'children_story': ('儿童故事', '童话、名著与睡前故事'),
    'course': ('知识课程', '语言、沟通与职场学习'),
    'podcast': ('播客', '电台陪伴与声音分享'),
    'program': ('其他节目', '音乐、曲艺与更多声音'),
}
ALIASES = {'radio': 'radio_drama', 'radiodrama': 'radio_drama'}

# These source titles/introductions explicitly describe teaching or a course.
# Management books and generic self-improvement books stay in audiobooks.
REVIEWED_COURSES = (
    '吐槽大会|金牌编剧robin的24招超级幽默术',
    '千万粉丝网红教你打造超级ip',
    '人人都懂区块链，36堂未来财富趋势课',
    '跟我这样做时间管理，|你就是下一个百万富翁】 时间管理大师陈怡彣老师',
    '刘薇的英语全能口语课',
    '30天学会短文案变现：轻松打个100字，每月多赚2w',
    '10堂课帮你找回自我',
    '阿里组织能力实战21课',
    '12节黄金心理沟通课',
    '爆款购房讲师12节课教你买高性价好房',
    '零基础读书变现课',
    '世界记忆大师的速效记忆法，让孩子快速记忆、自主学习、高效提分',
)

def _literals(values):
    # Only module-owned constants enter SQL here; request values use parameters.
    return ','.join("'" + value.replace("'", "''") + "'" for value in values)

CONTENT_TYPE_SQL = f"""CASE
    WHEN a.album_type IN ('radio_drama','radio','radiodrama') THEN 'radio_drama'
    WHEN a.album_type IN ('children_story','course','podcast') THEN a.album_type
    WHEN c.category_name IN ('益智故事','儿童文学','少儿名著','绘本早教')
         OR (c.category_name='亲子' AND POSITION('故事' IN a.album_title)>0) THEN 'children_story'
    WHEN POSITION('广播剧' IN a.album_title)>0 THEN 'radio_drama'
    WHEN a.album_title IN ({_literals(REVIEWED_COURSES)}) THEN 'course'
    WHEN a.album_title='雪儿电台' OR POSITION('播客' IN a.album_title)>0 THEN 'podcast'
    WHEN a.album_type='audiobook' THEN 'audiobook'
    ELSE 'program' END"""

def content_audience(summary):
    match = re.search(r'适合(?:人群)?[：:为]?([^。；\n]{2,100})', summary or '')
    return match.group(1) if match else None

def channel_metadata(row):
    kind = row.get('content_type')
    if not kind and row.get('id'):
        found = fetch_one(f"""SELECT {CONTENT_TYPE_SQL} AS content_type FROM audio_album a
            JOIN dim_audio_category c ON c.id=a.category_id WHERE a.id=%s""", (row['id'],))
        kind = (found or {}).get('content_type')
    kind = kind or ALIASES.get(row.get('album_type'), row.get('album_type')) or 'program'
    return {'contentType': kind, 'contentTypeLabel': CHANNELS.get(kind, CHANNELS['program'])[0]}
