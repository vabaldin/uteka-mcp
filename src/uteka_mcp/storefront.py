import asyncio
import re
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, unquote, urlsplit

from playwright.async_api import Browser, BrowserContext, BrowserType, Error, Page, Route
from pydantic import BaseModel

ORIGIN = "https://uteka.ru"
PRODUCT_PATH = re.compile(r"/product/[a-z0-9][a-z0-9-]{0,180}-[1-9][0-9]*/")
OFFER = ".product-page-card-offer-actions__add-to-cart[data-test='add-to-cart']"
TIMEOUT_MS = 10_000
READ_RPC = frozenset({
    "app.Settings", "app.Experiments", "cart.Get", "catalogue.CategoriesMenu",
    "catalogue.CityByAlias", "catalogue.CityById", "catalogue.CityByIp",
    "catalogue.KitsMenu", "article.GetByProduct", "article.AuthorForInstruction",
    "promo.BrandingsForProduct", "promo.ImageBanners", "promo.SearchSuggests",
    "products.Get", "products.PartnerPrices",
})
SHARE_SCRIPT = """async cartId => {
    const vue = document.querySelector('#__nuxt').__vue_app__;
    const result = await vue.config.globalProperties.$api.cart.share({cartId});
    return result.url;
}"""


class StorefrontError(Exception):
    """Fixed message suitable for an MCP client."""


class CartResult(BaseModel):
    cart_url: str


def share_url(value: object, cart_id: str) -> str:
    prefix = f"{ORIGIN}/cart/share/?"
    if isinstance(value, str) and value.startswith(prefix) and len(value) <= 4096:
        payloads = value.removeprefix(prefix).split("&")
        if all(
            field.startswith("p=")
            and cart_id not in (payload := unquote(field[2:]))
            and re.fullmatch(r"[A-Za-z0-9._~+/=,:;|-]+", payload)
            for field in payloads
        ):
            return value
    raise StorefrontError("Could not verify Uteka’s cart handoff link.")


class CartRequests:
    """Permit one scoped cart write and one share within an anonymous product page."""

    def __init__(self, product_url: str, cart_id: str | None):
        self.product_url = product_url
        self.product_id = int(product_url.rstrip("/").rsplit("-", 1)[-1])
        self.cart_id = cart_id
        self.allow_add = False
        self.allow_share = False
        self.add_sent = False

    def permits_rpc(self, body: object, advertised: list[str]) -> bool:
        calls = body if isinstance(body, list) else [body]
        if not calls or not all(isinstance(call, dict) for call in calls):
            return False
        methods = [call.get("method") for call in calls]
        if methods != advertised:
            return False
        if all(isinstance(method, str) and method in READ_RPC for method in methods):
            return all(
                call["method"] != "cart.Get"
                or isinstance(call.get("params"), dict)
                and call["params"].get("cartId") == self.cart_id
                for call in calls
            )
        if isinstance(body, list):
            return False
        params = body.get("params")
        if not isinstance(params, dict) or params.get("cartId") != self.cart_id:
            return False
        if methods == ["cart.AddV2"] and self.allow_add:
            product = params.get("product")
            if (
                isinstance(product, dict)
                and type(product.get("productId")) is int
                and product["productId"] == self.product_id
                and type(product.get("count")) is int
                and product["count"] == 1
                and params.get("force") is False
            ):
                self.allow_add = False
                self.add_sent = True
                return True
        if methods == ["cart.Share"] and self.allow_share and self.cart_id:
            if params == {"cartId": self.cart_id}:
                self.allow_share = False
                return True
        return False

    async def route_safely(self, route: Route) -> None:
        try:
            await self.route(route)
        except Error:
            # Unsanitized Playwright routing failures can include request credentials.
            try:
                await route.abort()
            except Error:
                pass

    async def route(self, route: Route) -> None:
        request = route.request
        url = urlsplit(request.url)
        try:
            if request.method == "GET" and (
                request.url == self.product_url
                or (
                    url.scheme == "https"
                    and url.netloc in {"cdn.uteka.ru", "media.uteka.ru"}
                    and request.resource_type in {"script", "stylesheet"}
                )
                or (
                    url.scheme == "https"
                    and url.netloc == "uteka.ru"
                    and url.path.startswith("/static/")
                    and request.resource_type in {"script", "stylesheet"}
                )
            ):
                allowed = True
            elif (
                request.method == "POST"
                and url.scheme == "https"
                and url.netloc == "uteka.ru"
                and url.path == "/rpc/"
            ):
                advertised = parse_qs(url.query).get("method", [""])[0].split(",")
                allowed = self.permits_rpc(request.post_data_json, advertised)
            else:
                allowed = False
        except (ValueError, TypeError):
            allowed = False
        if allowed:
            response = await route.fetch(max_redirects=0, timeout=TIMEOUT_MS)
            if not 300 <= response.status < 400:
                await route.fulfill(response=response)
                return
        await route.abort()


class Storefront:
    def __init__(self, chromium: BrowserType):
        self.chromium = chromium
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.lock = asyncio.Lock()
        self.cart_id: str | None = None
        self.confirmed: set[int] = set()
        self.uncertain = False
        self.link: str | None = None

    @asynccontextmanager
    async def page(self, requests: CartRequests):
        if self.context is None:
            self.browser = await self.chromium.launch(timeout=TIMEOUT_MS)
            self.context = await self.browser.new_context(service_workers="block")
            # Page routes take precedence. All other pages, including popups, are blocked.
            await self.context.route("**/*", lambda route: route.abort())
            await self.context.route_web_socket("**/*", lambda socket: socket.close())
        page = await self.context.new_page()
        page.set_default_timeout(TIMEOUT_MS)
        try:
            await page.route("**/*", requests.route_safely)
            await navigate(page, requests.product_url)
            await page.locator("#ui-search-input:enabled").wait_for(state="attached")
            yield page
        finally:
            await page.close()

    async def add(self, product_url: str) -> CartResult:
        if not product_url.startswith(ORIGIN) or not PRODUCT_PATH.fullmatch(
            product_url.removeprefix(ORIGIN)
        ):
            raise StorefrontError("Use a canonical Uteka product URL from the catalog.")

        async with self.lock:
            if self.uncertain:
                raise StorefrontError(
                    "Uteka did not confirm a change to this guest cart. Start a new MCP "
                    "session to prepare another cart."
                )
            requests = CartRequests(product_url, self.cart_id)
            if requests.product_id in self.confirmed and self.link is not None:
                return CartResult(cart_url=self.link)

            async with self.page(requests) as page:
                if requests.product_id not in self.confirmed:
                    await self.add_product(page, requests)
                    self.link = None
                    self.confirmed.add(requests.product_id)
                requests.cart_id = self.cart_id
                requests.allow_share = True
                self.link = share_url(await page.evaluate(SHARE_SCRIPT, self.cart_id), self.cart_id)
                return CartResult(cart_url=self.link)

    async def add_product(self, page: Page, requests: CartRequests) -> None:
        offer = page.locator(OFFER)
        add = offer.get_by_role("button", name="В корзину", exact=True).and_(
            offer.locator("[data-test='buy-button']")
        )
        await add.wait_for()
        requests.allow_add = True
        try:
            async with page.expect_response(
                lambda response: requests.add_sent
                and response.request.method == "POST"
                and response.url == f"{ORIGIN}/rpc/?method=cart.AddV2"
            ) as waiting:
                await add.click()
            response = await waiting.value
            result = (await response.json()).get("result") if response.ok else None
            if not isinstance(result, dict) or result.get("result") is not True:
                raise StorefrontError("Uteka did not confirm the item in the guest cart.")
            cart_id = result.get("cartId")
            if not isinstance(cart_id, str) or not cart_id or (
                self.cart_id is not None and cart_id != self.cart_id
            ):
                raise StorefrontError("Uteka did not confirm the guest cart session.")
            self.cart_id = cart_id
        except (Exception, asyncio.CancelledError):
            self.uncertain = requests.add_sent
            raise
        finally:
            requests.allow_add = False


async def navigate(page: Page, url: str) -> None:
    response = await page.goto(url, wait_until="domcontentloaded")
    if response is None or not response.ok or page.url != url:
        raise StorefrontError("Uteka’s storefront page is unavailable.")
