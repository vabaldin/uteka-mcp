import logging
from contextlib import asynccontextmanager
from typing import Annotated

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from playwright.async_api import async_playwright
from pydantic import Field, ValidationError

from .catalog import Catalog, SearchResult
from .storefront import CartResult, Storefront, StorefrontError


class UtekaMCP(FastMCP):
    async def call_tool(self, name, arguments):
        # FastMCP includes raw input and exception details in its default tool errors.
        try:
            return await super().call_tool(name, arguments)
        except Exception as exc:
            cause = exc.__cause__
            if isinstance(cause, StorefrontError):
                message = str(cause)
            elif isinstance(cause, ValidationError):
                message = "Invalid Uteka tool arguments."
            elif name == "add_to_cart":
                message = "Could not verify the Uteka guest cart."
            elif name == "search_medication":
                message = "Could not search Uteka’s public catalog."
            else:
                message = "Unknown Uteka tool."
            raise ToolError(message) from None


def create_server(*, catalog: Catalog | None = None) -> FastMCP:
    # HTTPX logs full request URLs at INFO, including medication search terms.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    catalog = catalog if catalog is not None else Catalog()

    @asynccontextmanager
    async def lifespan(_server):
        async with async_playwright() as playwright:
            storefront = Storefront(playwright.chromium)
            try:
                yield storefront
            finally:
                if storefront.browser is not None:
                    await storefront.browser.close()

    server = UtekaMCP("uteka", lifespan=lifespan)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    async def search_medication(
        query: Annotated[str, Field(strict=True, min_length=1, max_length=120)],
        limit: Annotated[int, Field(strict=True, ge=1, le=20)] = 8,
    ) -> SearchResult:
        """Search Uteka's public catalog by medication name and optional package details."""
        query = query.strip()
        if not query:
            raise StorefrontError("Enter a medication name.")
        return await catalog.search(query, limit)

    @server.tool(
        annotations=ToolAnnotations(
            destructiveHint=False, idempotentHint=True, openWorldHint=True
        )
    )
    async def add_to_cart(
        product_url: Annotated[str, Field(strict=True, max_length=240)], ctx: Context
    ) -> CartResult:
        """Prepare one package in the anonymous draft cart and return its Uteka import link."""
        storefront = ctx.request_context.lifespan_context
        return await storefront.add(product_url)

    return server


def main():
    create_server().run(transport="stdio")
