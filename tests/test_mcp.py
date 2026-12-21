import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import quote_plus

import pytest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from fixture_server import OTHER, PRODUCT, SENSITIVE, TITLE, UNCONFIRMED
from uteka_mcp.storefront import CART_URL, ORIGIN


@pytest.mark.parametrize("operation", ["search", "cart"])
def test_stdio_storefront(tmp_path, operation):
    async def run(errlog):
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                str(Path(__file__).with_name("fixture_server.py")),
                str(tmp_path / "profile"),
                operation,
            ],
            env={key: os.environ[key] for key in ("PLAYWRIGHT_BROWSERS_PATH",) if key in os.environ},
        )
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                assert {tool.name for tool in (await client.list_tools()).tools} == {
                    "search_medication", "add_to_cart",
                }

                async def call(tool, **arguments):
                    result = await client.call_tool(tool, arguments)
                    emitted = result.model_dump_json()
                    assert SENSITIVE not in emitted
                    assert "session=" not in emitted
                    return result

                if operation == "search":
                    query = "Парацетамол & 500"
                    found = await call("search_medication", query=query)
                    assert found.structuredContent == {"products": [
                        {"name": TITLE, "product_url": ORIGIN + PRODUCT},
                        {"name": "Парацетамол, 200 мг, таблетки, 10 шт.", "product_url": ORIGIN + OTHER},
                    ]}
                    one = await call("search_medication", query=query, limit=1)
                    assert one.structuredContent == {"products": found.structuredContent["products"][:1]}
                    empty = await call("search_medication", query="missing")
                    assert empty.structuredContent == {"products": []}
                    broken = await call("search_medication", query="broken")
                    assert broken.isError
                    redirected = await call("search_medication", query="redirect")
                    assert redirected.isError
                    assert not (tmp_path / "profile").exists()
                    return

                added = await call("add_to_cart", product_url=ORIGIN + PRODUCT)
                assert added.structuredContent == {"status": "added", "cart_url": CART_URL}
                repeated = await call("add_to_cart", product_url=ORIGIN + PRODUCT)
                assert repeated.structuredContent == {
                    "status": "already_in_cart", "cart_url": CART_URL,
                }
                unavailable = await call("add_to_cart", product_url=ORIGIN + OTHER)
                assert unavailable.isError
                uncertain = await call("add_to_cart", product_url=ORIGIN + UNCONFIRMED)
                assert uncertain.isError
                assert CART_URL in uncertain.content[0].text
                assert "before retrying" in uncertain.content[0].text

    log_path = tmp_path / "mcp.stderr"
    with log_path.open("w") as errlog:
        asyncio.run(run(errlog))
    stderr = log_path.read_text()
    assert "HTTP Request:" not in stderr
    assert quote_plus("Парацетамол & 500") not in stderr


def test_stdio_rejects_sensitive_arguments_without_echoing_them():
    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-c", "from uteka_mcp.server import main; main()"],
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                for tool, arguments in [
                    ("add_to_cart", {"product_url": ORIGIN + PRODUCT + "?" + SENSITIVE}),
                    ("search_medication", {"query": {"username": SENSITIVE}}),
                    (SENSITIVE, {}),
                ]:
                    result = await client.call_tool(tool, arguments)
                    assert result.isError
                    assert SENSITIVE not in result.model_dump_json()

    asyncio.run(run())
