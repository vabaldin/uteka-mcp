"""Run the real stdio server with a deterministic public storefront and guest cart."""
import json
import sys
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import httpx
from playwright.async_api import BrowserType, Route

from uteka_mcp import storefront
from uteka_mcp.catalog import TRADES_URL, Catalog
from uteka_mcp.server import create_server
from uteka_mcp.storefront import ORIGIN

PRODUCT = "/product/paracetamol-123/"
OTHER = "/product/paracetamol-456/"
UNCONFIRMED = "/product/unconfirmed-789/"
TITLE = "Парацетамол, 500 мг, таблетки, 20 шт."
SENSITIVE = "fixture-secret-user@example.invalid"
CART_ID = "fixture-private-cart-id"
SHARE_URL = f"{ORIGIN}/cart/share/?p=fixture-public-draft"

TRADE = f"{ORIGIN}/catalog/medications/paracetamol/"
original_fulfill = Route.fulfill


def search_response(request):
    assert request.method == "GET"
    assert not request.url.query
    assert "cookie" not in request.headers
    assert "authorization" not in request.headers
    if str(request.url) == TRADES_URL:
        return httpx.Response(200, text=f"""
          <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>{TRADE}</loc></url>
            <url><loc>{ORIGIN}/catalog/medications/redirect/</loc></url>
            <url><loc>https://example.invalid/catalog/medications/foreign/</loc></url>
          </urlset>""")
    if str(request.url) == f"{ORIGIN}/catalog/medications/redirect/":
        return httpx.Response(302, headers={"Location": f"{ORIGIN}/cart/"})
    assert str(request.url) == TRADE
    links = "".join(
        f'<a class="product-preview-detailed__title" href="{href}">'
        f'<span itemprop="name">{name}</span></a>'
        for href, name in [
            (PRODUCT, TITLE), (PRODUCT, TITLE),
            ("https://example.invalid/product/other-123/", "External"),
            (OTHER, "Парацетамол, 200 мг, таблетки, 10 шт."),
        ]
    )
    return httpx.Response(
        200, text=f'<header>{SENSITIVE}</header><div class="product-list__wrapper">{links}</div>',
    )


async def unexpected_browser_launch(*args, **kwargs):
    raise AssertionError("Search must work without launching a browser")


@dataclass
class FixtureResponse:
    status: int
    content_type: str
    body: str


async def fixture_fetch(self, *, max_redirects, timeout):
    assert max_redirects == 0
    request = self.request
    url = urlsplit(request.url)
    if request.method == "POST":
        method = parse_qs(url.query)["method"][0]
        if method == "cart.AddV2":
            params = request.post_data_json["params"]
            assert "Cookie" not in request.headers
            assert params.get("cartId") is None or params["cartId"] == CART_ID
            result = {"result": params["product"]["productId"] != 789, "cartId": CART_ID}
        elif method == "cart.Share":
            assert request.post_data_json["params"] == {"cartId": CART_ID}
            result = {"url": SHARE_URL, "account": SENSITIVE}
        else:
            raise AssertionError(f"Unexpected RPC through cart gate: {method}")
        return FixtureResponse(200, "application/json", json.dumps({"result": result}))

    body = f'<header>{SENSITIVE}<input id="ui-search-input"></header>'
    if url.path in (PRODUCT, UNCONFIRMED):
        product_id = int(url.path.rstrip("/").rsplit("-", 1)[-1])
        body += f"""
        <div id="__nuxt"></div>
        <div class="product-page-card-offer-actions__add-to-cart" data-test="add-to-cart">
          <button data-test="buy-button">В корзину</button>
        </div>
        <script>
          const rpc = (method, params) => fetch('/rpc/?method=' + method, {{
            method: 'POST', body: JSON.stringify({{method, params}}),
          }}).then(r => r.json()).then(r => r.result);
          document.querySelector('#__nuxt').__vue_app__ = {{config: {{globalProperties: {{
            $api: {{cart: {{share: params => rpc('cart.Share', params)}}}},
          }}}}}};
          document.querySelector('[data-test="buy-button"]').onclick = async () => {{
            const checkoutBlocked = await rpc('order.Create', {{}})
              .then(() => false, () => true);
            if (!checkoutBlocked) throw Error('Checkout request escaped');
            const cartId = localStorage.getItem('guest-cart');
            const result = await rpc('cart.AddV2', {{
              cartId, force: false, product: {{count: 1, productId: {product_id}}},
            }});
            if (result.result) localStorage.setItem('guest-cart', result.cartId);
          }};
        </script>
        """
    return FixtureResponse(200, "text/html; charset=utf-8", body)


async def fixture_fulfill(self, *, response):
    await original_fulfill(
        self, status=response.status, content_type=response.content_type, body=response.body,
    )


if __name__ == "__main__":
    storefront.TIMEOUT_MS = 3_000
    if sys.argv[1] == "search":
        BrowserType.launch = unexpected_browser_launch
    else:
        Route.fetch = fixture_fetch
        Route.fulfill = fixture_fulfill
    create_server(catalog=Catalog(transport=httpx.MockTransport(search_response))).run()
