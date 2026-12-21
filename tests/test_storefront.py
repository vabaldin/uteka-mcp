import asyncio
from unittest.mock import AsyncMock

import pytest

from uteka_mcp.storefront import ORIGIN, Storefront, StorefrontError, navigate


@pytest.mark.parametrize("url", [
    "http://uteka.ru/product/foo-12/",
    "https://uteka.ru.example.com/product/foo-12/",
    "https://uteka.ru@other.example/product/foo-12/",
    "https://uteka.ru/cart/",
    "https://uteka.ru/product/foo-12/?token=secret",
    "https://uteka.ru/product/foo-12/#secret",
    "https://uteka.ru/product/../foo-12/",
])
def test_add_rejects_noncanonical_urls_before_browser(url, tmp_path):
    chromium = AsyncMock()
    with pytest.raises(StorefrontError):
        asyncio.run(Storefront(chromium, tmp_path).add(url))
    chromium.launch_persistent_context.assert_not_called()


@pytest.mark.parametrize("destination,ok", [
    (f"{ORIGIN}/cart/", True),
    ("https://other.example/search/?query=x", True),
    (f"{ORIGIN}/search/?query=x", False),
])
def test_navigate_rejects_redirects_and_failed_responses(destination, ok):
    page = AsyncMock()
    page.url = destination
    page.goto.return_value.ok = ok
    with pytest.raises(StorefrontError):
        asyncio.run(navigate(page, f"{ORIGIN}/search/?query=x", expected=f"{ORIGIN}/search/"))
