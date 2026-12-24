# Testing principles

- Prefer stable user-facing roles, labels and test IDs over brittle XPath selectors.
- Keep UI and API test data independent. Each test should establish its own state.
- Use Playwright auto-waiting and web-first assertions; avoid arbitrary sleeps.
- Treat public demo APIs as volatile dependencies. Retry only known transient infrastructure failures, not assertion failures.
- Classify failures as product, automation, environment, test-data, dependency or infrastructure issues using evidence.
- Keep secrets in environment variables and never commit .env.
- Run generated code in a sandbox and require review before merging.
- Keep each UI test independent: use Playwright's test-scoped `page` fixture and establish the required login/session state inside that test; login-page and unauthenticated-access tests must explicitly remain unauthenticated.
- Build required cart contents inside the test that consumes them; never rely on cart/session state or execution order from another test.
- Keep UI test registrations flat and traceable: `test('UI### - Exact catalog title', async ({ page }) => { ... })`; avoid `test.describe` wrappers and suite-level shared-state hooks for generated proposals.
- Resolve all TODO/placeholder comments and remove `test.skip` placeholders before a proposal can be considered ready for adoption.
