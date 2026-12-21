import asyncio
import re
from xml.etree import ElementTree

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel

from .storefront import ORIGIN, PRODUCT_PATH, TIMEOUT_MS, StorefrontError

TRADES_URL = f"{ORIGIN}/sitemaps/sitemap-trades.xml"
TRADE_PATH = re.compile(r"(?:/[a-z0-9][a-z0-9-]{0,180}){3}/")
TRANSLITERATION = str.maketrans(dict(zip(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    ("a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l",
     "m", "n", "o", "p", "r", "s", "t", "u", "f", "h", "c", "ch", "sh",
     "shh", "", "y", "", "e", "yu", "ya"),
    strict=True,
)))


class Product(BaseModel):
    name: str
    product_url: str


class SearchResult(BaseModel):
    products: list[Product]


def words(value: str) -> tuple[str, ...]:
    normalized = value.casefold().translate(TRANSLITERATION).replace("ts", "c").replace("kh", "h")
    return tuple(re.findall(r"[a-z]+|[0-9]+", normalized))


class Catalog:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None):
        self.transport = transport
        self.trades: dict[tuple[str, ...], str] = {}
        self.lock = asyncio.Lock()

    async def get_trades(self, client: httpx.AsyncClient) -> dict[tuple[str, ...], str]:
        async with self.lock:
            if not self.trades:
                xml = ElementTree.fromstring(await fetch(client, TRADES_URL))
                trades = {}
                for loc in xml.findall("./{*}url/{*}loc"):
                    url = loc.text or ""
                    path = url.removeprefix(ORIGIN)
                    if url.startswith(ORIGIN) and TRADE_PATH.fullmatch(path):
                        trades.setdefault(words(path.rstrip("/").rsplit("/", 1)[-1]), url)
                if not trades:
                    raise StorefrontError("Could not verify Uteka’s public catalog.")
                self.trades = trades
            return self.trades

    async def search(self, query: str, limit: int) -> SearchResult:
        tokens = words(query)
        if not tokens:
            return SearchResult(products=[])

        async with httpx.AsyncClient(
            transport=self.transport, timeout=TIMEOUT_MS / 1000, trust_env=False,
        ) as client:
            trades = await self.get_trades(client)
            for length in range(len(tokens), 0, -1):
                url = trades.get(tokens[:length])
                if url is not None:
                    html = await fetch(client, url)
                    return SearchResult(products=parse_products(html, tokens[length:], limit))
        return SearchResult(products=[])


async def fetch(client: httpx.AsyncClient, url: str) -> str:
    response = await client.get(url)
    if not response.is_success:
        raise StorefrontError("Uteka’s public catalog is unavailable.")
    return response.text


def parse_products(html: str, filters: tuple[str, ...], limit: int) -> list[Product]:
    page = BeautifulSoup(html, "html.parser")
    required = set(filters)
    products = []
    seen = set()
    for link in page.select(".product-list__wrapper a.product-preview-detailed__title"):
        path = link.get("href")
        if not isinstance(path, str) or not PRODUCT_PATH.fullmatch(path) or path in seen:
            continue
        label = link.select_one("[itemprop='name']")
        if label is None:
            continue
        name = " ".join(label.get_text().split())
        if not name or len(name) > 300 or not required.issubset(words(name)):
            continue
        products.append(Product(name=name, product_url=f"{ORIGIN}{path}"))
        seen.add(path)
        if len(products) == limit:
            break
    return products
