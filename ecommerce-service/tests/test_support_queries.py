import pytest

from audio_business.support import business


@pytest.mark.parametrize(('query', 'expected'), [
    ('推荐评分高的悬疑有声书', '悬疑'),
    ('查询三体的作者', '三体'),
    ('推荐播客', ''),
    ('张三主持人有哪些节目', '张三'),
])
def test_content_query_subject(query, expected):
    assert business.content_keyword(query) == expected


@pytest.mark.parametrize(('kind', 'people', 'expected'), [
    ('audiobook', [{'name': '书主播', 'role': 'main'}], '主播 书主播'),
    ('radio_drama', [{'name': '配音演员', 'role': 'actor'}], '配音演员 配音演员'),
    ('course', [{'name': '课程老师', 'role': 'teacher'}], '讲师 课程老师'),
    ('podcast', [{'name': '播客主持', 'role': 'host'}], '主持人 播客主持'),
])
def test_content_formats_by_type(monkeypatch, kind, people, expected):
    row = dict(id=1, album_title='样本', album_type=kind, summary='适合初学者。介绍内容。',
        rating_score=4.8, track_count=3, total_duration_seconds=300, publish_status='serializing',
        latest_track_published_at=None, authors='作者', narrators=people)
    monkeypatch.setattr(business, 'fetch_all', lambda *args: [row])
    result = business.BusinessGateway().content({'contentType': kind}, '', 1)
    assert expected in result['reply']
    if kind == 'course':
        assert '适合人群：初学者' in result['reply']


def test_missing_course_audience_is_not_invented(monkeypatch):
    row = dict(id=1, album_title='样本', album_type='course', summary='', rating_score=4.8,
        track_count=3, total_duration_seconds=300, latest_track_published_at=None, authors=None, narrators=[])
    monkeypatch.setattr(business, 'fetch_all', lambda *args: [row])
    result = business.BusinessGateway().content({'contentType': 'course'}, '', 1)
    assert '适合人群：资料未提供' in result['reply']
    assert result['data']['albums'][0]['audience'] is None
