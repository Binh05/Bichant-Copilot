"""Khối nội dung Converse."""

import pytest

from giovang_agent.llm import content as c

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16


def test_text_block():
    assert c.text("xin chào") == {"text": "xin chào"}
    with pytest.raises(ValueError):
        c.text("")


def test_image_block_shape_and_sniffing():
    assert c.image(PNG) == {"image": {"format": "png", "source": {"bytes": PNG}}}
    assert c.image(JPEG, "jpeg")["image"]["format"] == "jpeg"
    assert c.image_from_mime(JPEG, "image/jpeg")["image"]["source"]["bytes"] is JPEG


@pytest.mark.parametrize(
    "data, fmt",
    [(b"", None), (b"GIF89a....", None), (PNG, "jpeg"), (b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024), None)],
)
def test_image_block_rejects_bad_input(data, fmt):
    with pytest.raises(ValueError):
        c.image(data, fmt)


def test_image_from_unknown_mime():
    with pytest.raises(ValueError):
        c.image_from_mime(PNG, "text/plain")


def test_cache_point():
    assert c.cache_point() == {"cachePoint": {"type": "default"}}
    assert c.cache_point("1h") == {"cachePoint": {"type": "default", "ttl": "1h"}}


def test_turn_helpers_convert_strings():
    msg = c.user("Đọc hai ảnh", c.image(PNG), c.cache_point())
    assert msg == {
        "role": "user",
        "content": [{"text": "Đọc hai ảnh"}, c.image(PNG), {"cachePoint": {"type": "default"}}],
    }
    assert c.system("luật", c.cache_point())[0] == {"text": "luật"}
    assert c.strip_cache_points(msg["content"]) == msg["content"][:2]
    with pytest.raises(ValueError):
        c.user()


def test_tool_result_block():
    assert c.tool_result("t-1", "lỗi", status="error") == {
        "toolResult": {"toolUseId": "t-1", "content": [{"text": "lỗi"}], "status": "error"}
    }
    assert c.tool_result("t-2", {"ok": True}) == {"toolResult": {"toolUseId": "t-2", "content": [{"json": {"ok": True}}]}}
