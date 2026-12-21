---
name: uteka
description: Search the Uteka (Ютека) pharmacy marketplace for named medications, add selected packages to its cart, and hand the cart to the user for checkout.
---

Use the `uteka` MCP server. Call `search_medication` with the medication name
and any strength, formulation, or package size the user specified. Search runs
without a browser window and uses Uteka’s public catalog. Use only
catalog search terms. Keep contact details, account identifiers, passwords,
payment details, and session credentials out of the conversation and tool calls.

When the catalog returns plausible variants and the user's request does not
identify a unique package, present the relevant variants and ask the user to
choose. Keep the product names and package details as listed. Catalog results
are shopping information. Do not select a different dose or medication for
the user.

Call `add_to_cart` for the selected product when the user asks to add it or
prepare a cart. Use its canonical Uteka product URL. The tool leaves an existing
quantity as-is. The user can adjust quantities in the cart. If the result is
uncertain, tell the user to inspect the cart before retrying.

After a confirmed add or existing-item result, tell the user what the tool
confirmed and format the returned `cart_url` as a link. Tell them to open it
in the Chromium window started by the Uteka MCP, where their cart session
lives. The user reviews the cart, enters any required details directly on Uteka,
and confirms the order themselves.
