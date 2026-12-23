# E-commerce demo application requirement

## User story
As a customer, I want to sign in to a demo storefront, browse and sort products, add/remove items from my cart, and complete a checkout so that I can place an order.

## Acceptance criteria
1. A valid standard demo user can sign in and see the product inventory.
2. Invalid credentials, empty mandatory fields, and a locked demo user are rejected with an error message.
3. Inventory displays product names, images and prices; users can sort by name and price.
4. Users can add and remove products from the cart and see an accurate cart badge.
5. Checkout requires first name, last name and postal code.
6. A valid checkout displays an order confirmation.
7. Users can navigate product details and log out.

## API test scope
Use the DummyJSON public demo API to exercise products, users, posts, comments, todos, carts, recipes and quotes. Validate status codes, response structures, fields, pagination, search, simulated create/update/delete responses, content type and response duration.

## Non-functional and safety notes
- These are demo targets only. Do not point destructive or generated test traffic at production.
- DummyJSON simulates writes; mutations are not durable database transactions.
- Public demo endpoints can be rate-limited, changed or unavailable.
- Do not store real credentials in source control.
