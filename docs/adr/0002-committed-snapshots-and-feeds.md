# Commit snapshots and feeds to the repository

Snapshots (`state/<slug>.json`) and generated feeds (`docs/feeds/<slug>.xml`) are written and
committed by the scheduled workflow instead of living in the Actions cache or in artifacts.

GitHub Pages needs the feeds in the repository anyway, and a cache can be evicted at any time —
which would turn a cache miss into a burst of bogus "everything was added" notifications. Committing
also makes every detection auditable in `git log`. The cost is one bot commit per real change (and
per failure transition, not per run), plus the fact that a public repository exposes both the
snapshot and the list of watched pages.
