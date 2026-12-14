import pytest

from code_review.review.jsonio import extract_json_object


def test_extracts_json_following_prose_with_braces() -> None:
    text = '说明 {这不是 JSON} 如下：\n{"findings": []}\n以上。'
    assert extract_json_object(text) == {"findings": []}


def test_extracts_fenced_json() -> None:
    text = "```json\n{\"findings\": [{\"id\": \"a\"}]}\n```"
    assert extract_json_object(text) == {"findings": [{"id": "a"}]}


def test_raises_when_no_object_exists() -> None:
    with pytest.raises(ValueError):
        extract_json_object("没有 JSON 对象")
