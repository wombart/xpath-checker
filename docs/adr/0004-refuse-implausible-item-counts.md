# Refuse snapshots that look broken instead of reporting them

Every run compares the new item count with the previous snapshot. A drop of more than 50 %, a growth
of more than 100 % or fewer than `min_items` matches makes the run fail for that site instead of
writing the snapshot and publishing removals.

The alternative — report whatever the page yields — turns a broken selector, a half-rendered bot
check or a captcha page into a burst of "everything was removed" feed entries, and it destroys the
baseline, so the next working run reports everything as added again. A wrong notification is worse
than a missing one: the failure is loud (exit 1, one Pushover message) and the escape hatch is
explicit (`max_drop_ratio`, `max_growth_ratio`, `min_items` per watch, or delete the snapshot).

The cost is genuine silence when a page really does shrink a lot: the run stops until someone
raises the limit. That is deliberate, and the error message says exactly what to change.

Ratios are meaningless for tiny lists — one new entry on a single-item list is +100 % — so the two
ratio guards only apply when the count changed by more than three items. `min_items` still applies
to every snapshot, including the first baseline.
