"""深度目录：没有原句依据的条目不能留下。"""

from app.kb.mind import (
    _transcriptions_url,
    match_existing,
    name_groups,
    parse_mind_payload,
    passage_stamp,
    plain_name,
    quote_supported,
)


def test_quote_must_appear_in_source():
    source = "甲公司向乙公司供货。甲公司应在十日内付款。"
    assert quote_supported("甲公司向乙公司供货。", source)
    assert not quote_supported("甲公司已经违约。", source)


def test_parse_keeps_only_json_object():
    raw = "说明\n" + '{"entities":[{"name":"甲公司","quote":"甲公司向乙公司供货。"}],"events":[],"relations":[],"aliases":[]}'
    data = parse_mind_payload(raw)
    assert data["entities"][0]["name"] == "甲公司"
    assert parse_mind_payload("没有 json")["entities"] == []


def test_same_passage_keeps_the_same_stamp():
    assert passage_stamp("同一段") == passage_stamp("同一段")
    assert passage_stamp("同一段") != passage_stamp("另一段")


def test_same_object_joins_one_point():
    assert plain_name("甲 公司") == plain_name("甲公司")
    groups = name_groups([{"word": "甲", "means": ["甲公司"]}])
    labeled = [("甲公司", [])]
    assert match_existing("甲", labeled, groups) == 0
    assert match_existing("甲 公司", labeled, []) == 0
    assert match_existing("乙公司", labeled, groups) is None


def test_transcription_url_stays_on_the_same_host():
    assert _transcriptions_url("https://api.openai.com/v1") == "https://api.openai.com/v1/audio/transcriptions"
    assert _transcriptions_url("https://example.com/v1/chat/completions") == "https://example.com/v1/audio/transcriptions"
