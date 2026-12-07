"""Content discovery regression checks; PostgreSQL cases perform reads only."""
import os
import pytest
from fastapi.testclient import TestClient
from audio_business import database
from audio_business.content_channels import CONTENT_TYPE_SQL
from audio_business.support.business import BusinessGateway, content_keyword
from ecommerce_service.listening import create_app

@pytest.mark.parametrize('text', ['推荐儿童故事', '有哪些睡前故事', '推荐童话故事'])
def test_children_channel_words_are_not_used_as_book_names(text):
    assert content_keyword(text) == ''

@pytest.fixture
def client():
    if os.getenv('AUDIO_CHANNEL_DB_TESTS') != '1':
        pytest.skip('AUDIO_CHANNEL_DB_TESTS=1 enables read-only PostgreSQL checks')
    return TestClient(create_app())

def test_five_channels_are_populated_and_totals_reconcile(client):
    channels = client.get('/api/v1/content-channels').json()['data']
    assert len(channels['channels']) == 6
    assert all(row['total'] > 0 for row in channels['channels'])
    listing = client.get('/api/v1/albums?pageSize=1').json()['data']
    assert channels['total'] == listing['total'] == sum(row['total'] for row in channels['channels'])

@pytest.mark.parametrize('kind', ['audiobook','radio_drama','children_story','course','podcast','program'])
def test_listing_details_and_support_share_the_same_channel(client, kind):
    listing = client.get('/api/v1/albums', params={'contentType':kind,'pageSize':2}).json()['data']
    assert listing['total'] > 0
    for row in listing['list']:
        assert row['contentType'] == kind
        detail = client.get('/api/v1/albums/' + str(row['albumId'])).json()['data']['album']
        assert detail['contentType'] == kind
        assert detail['albumType'] == row['albumType']
    result = BusinessGateway().content({'contentType':kind}, '', 1)
    assert result['data']['albums']
    assert all(row['contentType'] == kind for row in result['data']['albums'])

def test_discovery_first_page_exposes_every_channel(client):
    # The UI submits empty values for its unselected search/filter fields.
    response = client.get('/api/v1/albums?keyword=&contentType=&priceType=&sortBy=discovery&pageSize=12')
    assert response.status_code == 200
    data = response.json()['data']
    assert {row['contentType'] for row in data['list']} == {'audiobook','radio_drama','children_story','course','podcast','program'}
    second = client.get('/api/v1/albums?sortBy=discovery&pageSize=12&pageNo=2').json()['data']
    assert not ({row['albumId'] for row in data['list']} & {row['albumId'] for row in second['list']})

def test_filters_combine_and_invalid_channels_are_rejected(client):
    assert client.get('/api/v1/albums', params={'contentType':"course' OR true--"}).status_code == 422
    assert client.get('/api/v1/albums?contentType=course&keyword=不存在的频道测试词').json()['data']['total'] == 0
    rows = client.get('/api/v1/albums?contentType=course&priceType=album_paid&pageSize=2').json()['data']['list']
    assert rows and all(row['priceType'] == 'album_paid' and row['contentType'] == 'course' for row in rows)

def test_classification_uses_evidence_and_preserves_original_types(client):
    # Actual supplied titles distinguish drama, children, education and talk.
    rows = database.fetch_all(f"""SELECT a.album_title,a.album_type,{CONTENT_TYPE_SQL} AS channel
        FROM audio_album a JOIN dim_audio_category c ON c.id=a.category_id
        WHERE a.album_title IN ('四川方言广播剧：隐秘的证言','快乐可可狮故事篇',
        '刘薇的英语全能口语课','雪儿电台','稻盛和夫|思维方式')""")
    expected = {'四川方言广播剧：隐秘的证言':('radio_drama','audiobook'),
        '快乐可可狮故事篇':('children_story','program'),
        '刘薇的英语全能口语课':('course','audiobook'), '雪儿电台':('podcast','program'),
        '稻盛和夫|思维方式':('audiobook','audiobook')}
    assert len(rows) == len(expected)
    for row in rows:
        assert (row['channel'],row['album_type']) == expected[row['album_title']]
    # Multi-narration, incidental genre tags, music and parenting are not evidence.
    for title,category,original,expected_kind in [
        ('某小说|多人播讲','都市传说','audiobook','audiobook'),
        ('轻音乐','音乐','program','program'), ('育儿指南','家教育儿','audiobook','audiobook'),
        ('儿童广播剧','益智故事','audiobook','children_story'),
        ('新课','教育培训','course','course'), ('新播客','访谈','podcast','podcast')]:
        value = database.fetch_one(f"""SELECT {CONTENT_TYPE_SQL} AS channel
            FROM (VALUES (%s,%s)) AS a(album_title,album_type)
            CROSS JOIN (VALUES (%s)) AS c(category_name)""", (title,original,category))
        assert value['channel'] == expected_kind
