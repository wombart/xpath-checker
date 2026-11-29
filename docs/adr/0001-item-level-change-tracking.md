# Track changes per matched element, not per page

A watch selects many elements at once (`//article` matches the whole archive list), so the tool
had to decide what a "change" is. We hash every matched element separately, give each one an
**Item ID**, and report *added*, *removed* and *modified* items rather than a single page digest.

The page-digest alternative is far simpler and would have been enough for "tell me when this page
changes", but it cannot produce a meaningful RSS entry: a digest change has no title, no link and
no way to say which article appeared. Because per-site feeds are a core requirement, item-level
tracking is the cheaper choice in the long run even though it forces identity rules, duplicate
handling and a content-hash fallback.
