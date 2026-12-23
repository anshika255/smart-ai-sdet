.PHONY: install test ui api agents report typecheck
install:
	npm install
	npx playwright install chromium

typecheck:
	npm run typecheck

test:
	npm test
ui:
	npm run test:ui
api:
	npm run test:api
agents:
	python ai-platform/pipeline.py
report:
	npm run report
