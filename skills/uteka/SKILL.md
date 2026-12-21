---
name: uteka
description: Find named medications on Uteka (Ютека), prepare selected packages in an anonymous draft cart, and hand the draft to the user for checkout.
---

Use `search_medication` with the medication’s trade name and any strength or
package details the user specified. Search matches against public product
families locally. Use catalog terms only and keep contact details, account
identifiers, passwords, payment information, and credentials out of the
conversation and tool calls.

When the request does not identify a unique package, show the relevant
catalog variants and ask the user to choose. Keep the listed product and
package details. Do not select a different dose or medication for the user.

Call `add_to_cart` with each selected product’s canonical Uteka URL when the
user asks to prepare a cart. Each package is added at most once to the
anonymous draft. The user can adjust quantities after importing it.

After successful adds, give the user the latest returned `cart_url` as a link.
Tell them to open it in their usual signed-in browser. The link opens Uteka’s
cart import. If Uteka asks to replace an existing cart, the user decides
whether to proceed. The user reviews the imported cart and confirms the
order on Uteka.
