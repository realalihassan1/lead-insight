from abc import ABC, abstractmethod


class BusinessSearchProvider(ABC):
    @abstractmethod
    def search(self, keyword, country, state="", county="", city="", zip_code="", limit=20):
        raise NotImplementedError


class ProviderNotConfigured(RuntimeError):
    """The provider's required configuration/data is not in place yet.

    Discovery skips such a provider and reports it as "not configured"
    instead of treating it as a failure."""
