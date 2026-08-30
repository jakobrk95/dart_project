"""Abstract base class for all scrapers."""

from abc import ABC, abstractmethod
from typing import Any

import structlog

log = structlog.get_logger()


class BaseScraper(ABC):
    """All scrapers inherit this class."""

    @abstractmethod
    def scrape(self, **kwargs) -> list[dict[str, Any]]:
        """Perform the scrape and return raw records."""
        ...

    def _log(self, msg: str, **kw) -> None:
        log.info(msg, scraper=self.__class__.__name__, **kw)

    def _warn(self, msg: str, **kw) -> None:
        log.warning(msg, scraper=self.__class__.__name__, **kw)

    def _error(self, msg: str, **kw) -> None:
        log.error(msg, scraper=self.__class__.__name__, **kw)
