"""The text of a failure must reach the model.

It tells what to do next, and a destructive tool hands out its confirmation
token in it. mcp 2 hides the text of every exception that is not its own.
"""

from __future__ import annotations

import re

import pytest
from mcp import Client

from switch_mcp import server


@pytest.fixture(autouse=True)
def _nothing_listens(monkeypatch):
    monkeypatch.setenv("SWITCH_HOST", "127.0.0.1")
    monkeypatch.setenv("SWITCH_PORT", "9")


async def text_of(name: str, **arguments) -> str:
    async with Client(server.mcp) as client:
        answer = await client.call_tool(name, arguments)
        assert answer.is_error
        return answer.content[0].text


async def test_an_unreachable_console_says_so():
    assert "Could not reach the console" in await text_of("system_info")


async def test_a_destructive_tool_hands_out_a_token_that_works():
    refused = await text_of("fs_delete", path="sdmc:/x")
    token = re.search(r'confirm="(\w+)"', refused)
    assert token, refused
    confirmed = await text_of("fs_delete", path="sdmc:/x", confirm=token[1])
    assert "Could not reach the console" in confirmed, "the token was refused"


async def test_a_resource_says_what_is_wrong():
    async with Client(server.mcp) as client:
        with pytest.raises(Exception, match="Could not reach the console"):
            await client.read_resource("switch://sysinfo")
