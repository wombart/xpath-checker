# Fetch pages over plain HTTP only

The tool requests pages with `httpx` and parses the returned HTML. It does not bundle a headless
browser, so pages that render their content with JavaScript will match zero elements and fail loudly.

Playwright in a scheduled Action means a browser download on every run, minutes of extra time and a
new class of flaky failures, for a capability most watched pages do not need. Monitoring also stays
predictable: an empty match is treated as an error rather than as "everything was removed". If a
page truly needs JavaScript, the honest answer is to watch an alternative source (an API or the
site's own feed) instead of silently scraping a rendered DOM.
