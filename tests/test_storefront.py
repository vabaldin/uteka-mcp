import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from uteka_mcp.storefront import ORIGIN, CartRequests, Storefront, StorefrontError, navigate, share_url


@pytest.mark.parametrize("url", [
    "http://uteka.ru/product/foo-12/",
    "https://uteka.ru.example.com/product/foo-12/",
    "https://uteka.ru@other.example/product/foo-12/",
    "https://uteka.ru/cart/",
    "https://uteka.ru/product/foo-12/?token=secret",
    "https://uteka.ru/product/foo-12/#secret",
    "https://uteka.ru/product/../foo-12/",
])
def test_add_rejects_noncanonical_urls_before_browser(url):
    chromium = AsyncMock()
    with pytest.raises(StorefrontError):
        asyncio.run(Storefront(chromium).add(url))
    chromium.launch.assert_not_called()


@pytest.mark.parametrize("destination,ok", [
    (f"{ORIGIN}/cart/", True),
    ("https://other.example/product/foo-12/", True),
    (f"{ORIGIN}/product/foo-12/", False),
])
def test_navigate_rejects_redirects_and_failed_responses(destination, ok):
    page = AsyncMock()
    page.url = destination
    page.goto.return_value.ok = ok
    with pytest.raises(StorefrontError):
        asyncio.run(navigate(page, f"{ORIGIN}/product/foo-12/"))


@pytest.mark.parametrize("value", [
    "https://uteka.ru/cart/share/?p=guest-cart-id",
    "https://uteka.ru/cart/share/?p=guest%2Dcart%2Did",
    "https://uteka.ru/cart/share/?p=public-draft&token=secret",
    "https://uteka.ru/cart/share/?p=public-draft#secret",
    "https://uteka.ru.example.com/cart/share/?p=public-draft",
    "https://uteka.ru/cart/share/?p=",
])
def test_share_link_rejects_private_or_unexpected_urls(value):
    with pytest.raises(StorefrontError):
        share_url(value, "guest-cart-id")


@pytest.mark.parametrize("query", ["p=12%3A1%2C15%3A1", "p=12%3A1&p=15%3A1"])
def test_share_link_accepts_a_multi_item_draft(query):
    url = f"{ORIGIN}/cart/share/?{query}"
    assert share_url(url, "guest-cart-id") == url


def test_canceled_add_marks_sent_request_uncertain():
    store = Storefront(AsyncMock())
    requests = CartRequests(f"{ORIGIN}/product/foo-12/", None)
    page = MagicMock()
    add = page.locator.return_value.get_by_role.return_value.and_.return_value
    add.wait_for = AsyncMock()
    page.expect_response.return_value = AsyncMock()

    async def cancel_after_send():
        requests.add_sent = True
        raise asyncio.CancelledError

    add.click = cancel_after_send
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(store.add_product(page, requests))
    assert store.uncertain
    assert not requests.allow_add


def test_cart_writes_bind_operation_product_and_guest_cart():
    requests = CartRequests(f"{ORIGIN}/product/foo-12/", "guest")
    add = {"method": "cart.AddV2", "params": {
        "cartId": "guest", "product": {"productId": 12, "count": 1}, "force": False,
    }}
    checkout = {"method": "order.Create", "params": {"cartId": "guest"}}
    assert not requests.permits_rpc(add, ["cart.AddV2"])
    requests.allow_add = True
    assert not requests.permits_rpc(checkout, ["cart.AddV2"])
    assert not requests.permits_rpc([add, checkout], ["cart.AddV2", "order.Create"])
    for params in [
        {"cartId": "other"},
        {"product": {"productId": 99, "count": 1}},
        {"product": {"productId": 12, "count": 2}},
        {"force": True},
    ]:
        assert not requests.permits_rpc(add | {"params": add["params"] | params}, ["cart.AddV2"])
    assert requests.permits_rpc(add, ["cart.AddV2"])
    assert not requests.permits_rpc(add, ["cart.AddV2"])
    share = {"method": "cart.Share", "params": {"cartId": "guest"}}
    assert not requests.permits_rpc(share, ["cart.Share"])
    requests.allow_share = True
    assert requests.permits_rpc(share, ["cart.Share"])
    assert not requests.permits_rpc(share, ["cart.Share"])


def test_rpc_read_batch_rejects_unknown_methods_and_foreign_carts():
    requests = CartRequests(f"{ORIGIN}/product/foo-12/", "guest")
    catalog = {"method": "products.Get"}
    cart = {"method": "cart.Get", "params": {"cartId": "guest"}}
    assert requests.permits_rpc([catalog, cart], ["products.Get", "cart.Get"])
    assert not requests.permits_rpc(
        [catalog, cart | {"params": {"cartId": "other"}}], ["products.Get", "cart.Get"],
    )
    assert not requests.permits_rpc(
        [catalog, {"method": "profile.Get"}], ["products.Get", "profile.Get"],
    )
