"""深度目录：没有原句依据的条目不能留下。"""

from app.kb.mind import parse_mind_payload, quote_supported


def test_quote_must_appear_in_source():
    source = "甲公司向乙公司供货。甲公司应在十日内付款。"
    assert quote_supported("甲公司向乙公司供货。", source)
    assert not quote_supported("甲公司已经违约。", source)


def test_parse_keeps_only_json_object():
    raw = "说明\n" + '{"entities":[{"name":"甲公司","quote":"甲公司向乙公司供货。"}],"events":[],"relations":[],"aliases":[]}'
    data = parse_mind_payload(raw)
    assert data["entities"][0]["name"] == "甲公司"
    assert parse_mind_payload("没有 json")["entities"] == []
