"""A real MCP client, the real server and a console that speaks the wire protocol.

The client talks to the server over stdio, the way an agent starts it, and the
server talks to the console over TCP. Only the console is fake.
"""

from __future__ import annotations

import io
import os
import re
import sys
from base64 import b64decode
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from PIL import Image

from test_protocol import FakeAgent


def _screen() -> bytes:
    picture = io.BytesIO()
    Image.new("RGB", (1280, 720), (20, 60, 90)).save(picture, "JPEG")
    return picture.getvalue()


class Console(FakeAgent):
    """The fake console, with a real picture on its screen."""

    async def _write_frame(self, writer, msg, payload=b""):
        await super()._write_frame(writer, msg, _screen() if msg.get("jpeg") else payload)


@pytest.fixture
async def console() -> AsyncIterator[Console]:
    fake = Console(commands=["agent.info", "sysinfo", "screenshot", "fs.read", "fs.write", "fs.delete", "reboot"])
    await fake.start()
    yield fake
    await fake.stop()


@asynccontextmanager
async def session_with(console: Console, token: str = "secret") -> AsyncIterator[ClientSession]:
    env = dict(os.environ, SWITCH_HOST="127.0.0.1", SWITCH_PORT=str(console.port), SWITCH_TOKEN=token)
    server = StdioServerParameters(command=sys.executable, args=["-m", "switch_mcp.server"], env=env)
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        yield session


async def test_a_tool_reaches_the_console_and_comes_back(console: Console) -> None:
    async with session_with(console) as session:
        answer = await session.call_tool("system_info", {})
    assert not answer.is_error, answer.content
    assert "sysinfo" in console.applied


async def test_the_screen_arrives_as_a_smaller_picture(console: Console) -> None:
    async with session_with(console) as session:
        answer = await session.call_tool("capture_screen", {})
        resource = await session.read_resource("switch://screen")
    (picture,) = [part for part in answer.content if part.type == "image"]
    assert picture.mime_type == "image/jpeg"
    assert Image.open(io.BytesIO(b64decode(picture.data))).size == (640, 360)
    assert Image.open(io.BytesIO(b64decode(resource.contents[0].blob))).size == (1280, 720)


async def test_a_delete_runs_only_after_the_confirmation(console: Console) -> None:
    async with session_with(console) as session:
        refused = await session.call_tool("fs_delete", {"path": "sdmc:/old.txt"})
        assert refused.is_error
        assert "fs.delete" not in console.applied

        wrong = await session.call_tool("fs_delete", {"path": "sdmc:/old.txt", "confirm": "000000000000"})
        assert wrong.is_error
        assert "fs.delete" not in console.applied

        again = await session.call_tool("fs_delete", {"path": "sdmc:/old.txt"})
        token = re.search(r'confirm="(\w+)"', again.content[0].text)
        assert token, again.content[0].text
        done = await session.call_tool("fs_delete", {"path": "sdmc:/old.txt", "confirm": token[1]})
        assert not done.is_error, done.content
        assert console.applied.count("fs.delete") == 1


async def test_a_wrong_token_is_explained(console: Console) -> None:
    async with session_with(console, token="wrong") as session:
        answer = await session.call_tool("system_info", {})
    assert answer.is_error
    assert "auth" in answer.content[0].text


async def test_a_prompt_and_the_list_of_tools(console: Console) -> None:
    async with session_with(console) as session:
        names = {tool.name for tool in (await session.list_tools()).tools}
        prompt = await session.get_prompt("diagnose")
    assert {"system_info", "capture_screen", "fs_delete"} <= names
    assert "Diagnose the Switch" in prompt.messages[0].content.text
