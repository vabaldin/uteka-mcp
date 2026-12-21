import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel

from .storefront import ORIGIN, PRODUCT_PATH, TIMEOUT_MS, StorefrontError

SEARCH_URL = f"{ORIGIN}/search/"


class Product(BaseModel):
    name: str
    product_url: str


class SearchResult(BaseModel):
    products: list[Product]


async def search_catalog(
    query: str, limit: int, *, transport: httpx.AsyncBaseTransport | None = None
) -> SearchResult:
    # Each public request starts without credentials or cookies from the cart browser.
    async with httpx.AsyncClient(
        transport=transport,
        timeout=TIMEOUT_MS / 1000,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        response = await client.get(SEARCH_URL, params={"query": query})
        if not response.is_success:
            raise StorefrontError("Uteka’s public search page is unavailable.")

    page = BeautifulSoup(response.text, "html.parser")
    root = page.select_one(".search-page")
    if root is not None:
        if root.select_one(".search-page__empty") is not None:
            return SearchResult(products=[])

        products = []
        seen = set()
        for link in root.select(".product-list__wrapper a.product-preview-detailed__title"):
            path = link.get("href")
            if not isinstance(path, str) or not PRODUCT_PATH.fullmatch(path) or path in seen:
                continue
            label = link.select_one("[itemprop='name']")
            if label is None:
                continue
            name = " ".join(label.get_text().split())
            if not name or len(name) > 300:
                continue
            products.append(Product(name=name, product_url=f"{ORIGIN}{path}"))
            seen.add(path)
            if len(products) == limit:
                break
        if products:
            return SearchResult(products=products)

    raise StorefrontError("Could not verify Uteka’s search results.")
