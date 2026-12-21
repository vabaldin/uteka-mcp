import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import quote_plus

import pytest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from fixture_server import CART_ID, OTHER, PRODUCT, SENSITIVE, SHARE_URL, TITLE, UNCONFIRMED
from uteka_mcp.storefront import ORIGIN


@pytest.mark.parametrize("operation", ["search", "cart"])
def test_stdio_storefront(tmp_path, operation):
    async def run(errlog):
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                str(Path(__file__).with_name("fixture_server.py")),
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
                    assert CART_ID not in emitted
                    assert "session=" not in emitted
                    return result

                if operation == "search":
                    query = "Парацетамол"
                    found = await call("search_medication", query=query)
                    assert found.structuredContent == {"products": [
                        {"name": TITLE, "product_url": ORIGIN + PRODUCT},
                        {"name": "Парацетамол, 200 мг, таблетки, 10 шт.", "product_url": ORIGIN + OTHER},
                    ]}
                    one = await call("search_medication", query=query, limit=1)
                    assert one.structuredContent == {"products": found.structuredContent["products"][:1]}
                    empty = await call("search_medication", query="missing")
                    assert empty.structuredContent == {"products": []}
                    private = await call("search_medication", query=f"Парацетамол {SENSITIVE}")
                    assert private.structuredContent == {"products": []}
                    filtered = await call("search_medication", query="Парацетамол 500 мг")
                    assert filtered.structuredContent == {"products": found.structuredContent["products"][:1]}
                    external = await call("search_medication", query="foreign")
                    assert external.structuredContent == {"products": []}
                    redirected = await call("search_medication", query="redirect")
                    assert redirected.isError
                    return

                added = await call("add_to_cart", product_url=ORIGIN + PRODUCT)
                assert added.structuredContent == {"cart_url": SHARE_URL}
                repeated = await call("add_to_cart", product_url=f"{ORIGIN}/product/alias-123/")
                assert repeated.structuredContent == added.structuredContent
                unavailable = await call("add_to_cart", product_url=ORIGIN + OTHER)
                assert unavailable.isError
                uncertain = await call("add_to_cart", product_url=ORIGIN + UNCONFIRMED)
                assert uncertain.isError
                retry = await call("add_to_cart", product_url=ORIGIN + UNCONFIRMED)
                assert retry.isError
                assert "new MCP session" in retry.content[0].text

    log_path = tmp_path / "mcp.stderr"
    with log_path.open("w") as errlog:
        asyncio.run(run(errlog))
    stderr = log_path.read_text()
    assert "HTTP Request:" not in stderr
    assert quote_plus("Парацетамол") not in stderr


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
