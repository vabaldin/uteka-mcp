import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from playwright.async_api import async_playwright
from pydantic import Field, ValidationError

from .catalog import SearchResult, search_catalog
from .storefront import CART_URL, CartResult, Storefront, StorefrontError

PROFILE = Path.home() / ".uteka-mcp" / "browser"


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
                message = (
                    f"Could not verify the Uteka cart. Check {CART_URL} "
                    "in the dedicated browser window before retrying."
                )
            elif name == "search_medication":
                message = "Could not search Uteka’s public catalog."
            else:
                message = "Unknown Uteka tool."
            raise ToolError(message) from None


def create_server(profile: Path = PROFILE) -> FastMCP:
    # HTTPX logs full request URLs at INFO, including medication search terms.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(_server):
        async with async_playwright() as playwright:
            storefront = Storefront(playwright.chromium, profile)
            try:
                yield storefront
            finally:
                if storefront.context is not None:
                    await storefront.context.close()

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
        return await search_catalog(query, limit)

    @server.tool(
        annotations=ToolAnnotations(
            destructiveHint=False, idempotentHint=True, openWorldHint=True
        )
    )
    async def add_to_cart(
        product_url: Annotated[str, Field(strict=True, max_length=240)], ctx: Context
    ) -> CartResult:
        """Ensure one selected package is in the Uteka cart and return its review link."""
        storefront = ctx.request_context.lifespan_context
        return await storefront.add(product_url)

    return server


def main():
    create_server().run(transport="stdio")
