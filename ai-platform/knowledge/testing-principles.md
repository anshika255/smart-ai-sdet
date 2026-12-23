# Testing principles

- Prefer stable user-facing roles, labels and test IDs over brittle XPath selectors.
- Keep UI and API test data independent. Each test should establish its own state.
- Use Playwright auto-waiting and web-first assertions; avoid arbitrary sleeps.
- Treat public demo APIs as volatile dependencies. Retry only known transient infrastructure failures, not assertion failures.
- Classify failures as product, automation, environment, test-data, dependency or infrastructure issues using evidence.
- Keep secrets in environment variables and never commit .env.
- Run generated code in a sandbox and require review before merging.
