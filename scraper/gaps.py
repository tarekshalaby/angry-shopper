"""
What a scraper couldn't read of a store.

A product that's missing from a reading may simply be on a page that failed. So every scraper hands
its Gaps to save_products(), which marks nothing as gone while there are any. Several failures in a
row mean the site is down: the scraper then stops asking, and the store keeps the prices it had.
magento.py also adds every search that showed fewer different products than it said it has.
"""

import logging

log = logging.getLogger("gaps")

SITE_IS_DOWN = 3        # failures in a row


class Gaps(list[str]):
    """The parts of a store that couldn't be read. Tell it about every page: missed() or read()."""

    def __init__(self) -> None:
        super().__init__()
        self.in_a_row = 0

    def missed(self, page: str, error: Exception) -> None:
        log.error("[%s] failed: %r", page, error)
        self.append(page)
        self.in_a_row += 1
        if self.in_a_row == SITE_IS_DOWN:
            raise RuntimeError(f"{SITE_IS_DOWN} pages in a row failed, so the site must be down: {error!r}") from error

    def read(self) -> None:
        self.in_a_row = 0
