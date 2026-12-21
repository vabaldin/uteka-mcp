import asyncio
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

from playwright.async_api import BrowserContext, Error, Page
from pydantic import BaseModel

ORIGIN = "https://uteka.ru"
CART_URL = f"{ORIGIN}/cart/"
PRODUCT_PATH = re.compile(r"/product/[a-z0-9][a-z0-9-]{0,180}-[1-9][0-9]*/")
SEARCH_ROOT = ".search-page"
RESULTS = ".product-list__wrapper a.product-preview-detailed__title"
OFFER = ".product-page-card-offer-actions__add-to-cart[data-test='add-to-cart']"
IN_CART = ".add-to-cart-with-counter__group"
TIMEOUT_MS = 10_000


class StorefrontError(Exception):
    """Fixed message suitable for an MCP client."""


class Product(BaseModel):
    name: str
    product_url: str


class SearchResult(BaseModel):
    products: list[Product]


class CartResult(BaseModel):
    status: Literal["added", "already_in_cart"]
    cart_url: Literal["https://uteka.ru/cart/"] = CART_URL


class Storefront:
    def __init__(self, chromium, profile: Path):
        self.chromium = chromium
        self.profile = profile
        self.context: BrowserContext | None = None
        self.lock = asyncio.Lock()

    @asynccontextmanager
    async def page(self):
        async with self.lock:
            if self.context is None:
                self.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
                self.context = await self.chromium.launch_persistent_context(
                    self.profile, headless=False, timeout=TIMEOUT_MS
                )
                context = self.context

                def clear_context(_closed_context):
                    if self.context is context:
                        self.context = None

                context.on("close", clear_context)
            page = await self.context.new_page()
            page.set_default_timeout(TIMEOUT_MS)
            try:
                yield page
            finally:
                await page.close()

    async def search(self, query: str, limit: int) -> SearchResult:
        async with self.page() as page:
            url = f"{ORIGIN}/search/?{urlencode({'query': query})}"
            await navigate(page, url, expected=f"{ORIGIN}/search/")
            root = page.locator(SEARCH_ROOT)
            links = root.locator(RESULTS)
            empty = root.locator(".search-page__empty")
            await links.first.or_(empty).first.wait_for()
            products = []
            seen = set()
            for link in await links.all():
                path = await link.get_attribute("href")
                if not path or not PRODUCT_PATH.fullmatch(path) or path in seen:
                    continue
                name = " ".join((await link.locator("[itemprop='name']").inner_text()).split())
                if name and len(name) <= 300:
                    products.append(Product(name=name, product_url=f"{ORIGIN}{path}"))
                    seen.add(path)
                if len(products) == limit:
                    break
            if not products and not await empty.is_visible():
                raise StorefrontError("Could not verify Uteka’s search results.")
            return SearchResult(products=products)

    async def add(self, product_url: str) -> CartResult:
        if not product_url.startswith(ORIGIN) or not PRODUCT_PATH.fullmatch(
            product_url.removeprefix(ORIGIN)
        ):
            raise StorefrontError("Use a canonical Uteka product URL from the catalog.")
        async with self.page() as page:
            await navigate(page, product_url, expected=product_url)
            # The server-rendered search input is disabled until the storefront hydrates.
            await page.locator("#ui-search-input:enabled").wait_for(state="attached")
            offer = page.locator(OFFER)
            in_cart = offer.locator(IN_CART)
            add = offer.get_by_role("button", name="В корзину", exact=True).and_(
                offer.locator("[data-test='buy-button']")
            )
            try:
                await in_cart.or_(add).wait_for()
            except Error:
                raise StorefrontError("This product has no available Uteka cart control.") from None
            if await in_cart.is_visible():
                return CartResult(status="already_in_cart")
            try:
                await add.click()
                await in_cart.wait_for()
                if page.url != product_url:
                    raise StorefrontError("Unexpected navigation after adding the product.")
            except (Error, StorefrontError):
                raise StorefrontError(
                    "Uteka did not confirm the change. Check the cart in the Uteka browser "
                    "window at https://uteka.ru/cart/ before retrying."
                ) from None
            return CartResult(status="added")


async def navigate(page: Page, url: str, *, expected: str) -> None:
    response = await page.goto(url, wait_until="domcontentloaded")
    destination = page.url.split("?", 1)[0] if expected.endswith("/search/") else page.url
    if response is None or not response.ok or destination != expected:
        raise StorefrontError("Uteka’s storefront page is unavailable.")
