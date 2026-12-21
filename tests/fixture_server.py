"""Run the real stdio server with a deterministic storefront in Chromium."""
import sys
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from playwright.async_api import BrowserType

from uteka_mcp import server, storefront
from uteka_mcp.catalog import search_catalog
from uteka_mcp.server import create_server
from uteka_mcp.storefront import ORIGIN

PRODUCT = "/product/paracetamol-123/"
OTHER = "/product/paracetamol-456/"
UNCONFIRMED = "/product/unconfirmed-789/"
TITLE = "Парацетамол, 500 мг, таблетки, 20 шт."
SENSITIVE = "fixture-secret-user@example.invalid"

original_launch = BrowserType.launch_persistent_context


def search_response(request):
    assert request.method == "GET"
    assert request.url.copy_with(query=None) == httpx.URL(f"{ORIGIN}/search/")
    assert "cookie" not in request.headers
    assert "authorization" not in request.headers
    query = request.url.params["query"]
    if query == "redirect":
        return httpx.Response(302, headers={"Location": f"{ORIGIN}/cart/"})
    empty = '<div class="search-page__empty">No results</div>'
    links = "".join(
        f'<a class="product-preview-detailed__title" href="{href}">'
        f'<span itemprop="name">{name}</span></a>'
        for href, name in [
            (PRODUCT, TITLE), (PRODUCT, TITLE),
            ("https://example.invalid/product/other-123/", "External"),
            (OTHER, "Парацетамол, 200 мг, таблетки, 10 шт."),
        ]
    )
    if query == "Парацетамол & 500":
        contents = f'<div class="product-list__wrapper">{links}</div>'
    elif query == "broken":
        contents = "Unexpected page"
    else:
        contents = empty + links
    return httpx.Response(
        200, text=f'<header>{SENSITIVE}</header><main class="search-page">{contents}</main>',
    )


async def unexpected_browser_launch(*args, **kwargs):
    raise AssertionError("Search must work without launching a browser")


async def launch(self, profile, **kwargs):
    context = await original_launch(self, profile, **(kwargs | {"headless": True}))
    await context.add_cookies([{
        "name": "session", "value": SENSITIVE, "url": ORIGIN, "httpOnly": True
    }])

    async def route_request(route):
        url = urlsplit(route.request.url)
        path = url.path
        body = f'<header>{SENSITIVE}<input id="ui-search-input"></header>'
        status = 200
        if path == OTHER:
            body += "<p>Unavailable</p>"
        elif path in (PRODUCT, UNCONFIRMED):
            body += f"""
            <button onclick="throw Error('Checkout control was clicked')">Оформить заказ</button>
            <div class="product-page-card-offer-actions__add-to-cart" data-test="add-to-cart">
              <button data-test="buy-button">В корзину</button>
            </div>
            <script>
              const key = {path!r};
              const offer = document.querySelector('[data-test="add-to-cart"]');
              function showCounter() {{
                offer.innerHTML = '<div class="add-to-cart-with-counter__group">1</div>';
              }}
              if (localStorage.getItem(key)) showCounter();
              else offer.querySelector('button').onclick = () => {{
                localStorage.setItem(key, '1');
                if (key !== {UNCONFIRMED!r}) showCounter();
              }};
            </script>
            """
        else:
            status = 404
        await route.fulfill(status=status, content_type="text/html; charset=utf-8", body=body)

    await context.route("**/*", route_request)
    return context


if __name__ == "__main__":
    storefront.TIMEOUT_MS = 3_000
    if sys.argv[2] == "search":
        server.search_catalog = partial(search_catalog, transport=httpx.MockTransport(search_response))
        BrowserType.launch_persistent_context = unexpected_browser_launch
    else:
        BrowserType.launch_persistent_context = launch
    create_server(Path(sys.argv[1])).run()
