from atguigu.agent.audio.retrieval import rank_records, split_text


def record(name, answer, **values):
    return {'id': name, 'file_name': name, 'content': answer, 'source': name, 'kind': 'faq', 'is_demo': False, **values}


def test_specific_topic_wins_over_generic_rule_words():
    documents = [record('退款规则', '退款需要提交申请，不代表到账'), record('会员权益', '会员有效期和专辑收听权益')]
    assert rank_records('会员权益是什么', documents)[0]['file_name'] == '会员权益'
    assert rank_records('火星移民规则', documents) == []


def test_synonyms_find_offline_download():
    assert rank_records('离线缓存规则', [record('下载限制', '下载取决于版权和账户权益')])


def test_multiple_topics_cannot_be_answered_with_one_policy():
    assert rank_records('会员退款条件', [record('会员权益', '会员可收听部分内容'), record('退款规则', '退款需申请')]) == []


def test_maintained_policy_preferred_to_demo():
    documents = [record('退款规则', '退款需要申请', is_demo=True), record('退款政策新版本', '退款时效以订单说明为准')]
    assert rank_records('退款规则', documents)[0]['is_demo'] is False


def test_split_preserves_long_document_tail_and_size():
    content = ('平台说明。\n' * 250) + '特殊条款：星云设备支持关闭自动播放。'
    chunks = split_text(content)
    assert len(chunks) > 1 and max(map(len, chunks)) <= 700
    assert '星云设备' in chunks[-1]
    assert rank_records('星云设备如何关闭自动播放', [record('使用指南', chunk) for chunk in chunks])[0]['content'] == chunks[-1]
