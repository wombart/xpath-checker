# xpath-checker

A tool that watches elements of web pages for changes and reports them as feeds and notifications.

## Language

**Site**:
A watched web page, defined by one configuration file and identified by a stable **Slug**.
_Avoid_: Page, source, target, monitor

**Slug**:
The stable identifier of a **Site**, taken from its configuration file name; it names that site's **Snapshot** and **Feed**.
_Avoid_: Name, key, id

**Watch**:
One XPath expression on a **Site** whose matched elements are tracked as **Items**.
_Avoid_: Selector, rule, check

**Item**:
One element matched by a **Watch** at a point in time.
_Avoid_: Node, entry, element

**Item ID**:
The value that identifies an **Item** across runs, given by the watch's identity expression or derived from the item's content.
_Avoid_: Key, hash, primary key

**Snapshot**:
The set of **Items** a **Watch** matched during the most recent successful run.
_Avoid_: State, baseline, cache

**Change**:
A difference between a **Snapshot** and the **Items** of the current run: *added*, *removed* or *modified*.
_Avoid_: Diff, update, delta

**Baseline**:
The first **Snapshot** of a **Watch**, which produces no **Changes**.
_Avoid_: Initial import, seeding

**Feed**:
The RSS document published for a **Site**, listing its recent **Changes**.
_Avoid_: RSS, channel, stream

**Run**:
One execution of the tool across all configured **Sites**.
_Avoid_: Job, cycle, check
