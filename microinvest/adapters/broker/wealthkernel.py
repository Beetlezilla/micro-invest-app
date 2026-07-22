"""WealthKernel broker adapter — SKELETON, not yet functional.

WealthKernel sandbox access requires a signed partnership agreement, so this
adapter cannot be implemented or tested yet. It exists to pin down the seam
and configuration; the request/response shapes must be written against the
WealthKernel API docs once sandbox credentials exist. Until then it raises
WealthKernelNotConfigured, and MICROINVEST_BROKER should stay `simulated`.
"""

from .base import BrokerProvider, Fill


class WealthKernelNotConfigured(Exception):
    pass


class WealthKernelBroker(BrokerProvider):
    def __init__(
        self,
        api_key: str | None = None,
        portfolio_id: str | None = None,
        base_url: str = "https://api.sandbox.wealthkernel.com",
    ):
        self._api_key = api_key
        self._portfolio_id = portfolio_id
        self._base_url = base_url

    def _require_config(self):
        if not (self._api_key and self._portfolio_id):
            raise WealthKernelNotConfigured(
                "WealthKernel needs WEALTHKERNEL_API_KEY and WEALTHKERNEL_PORTFOLIO_ID "
                "- sandbox access requires a signed agreement (wealthkernel.com)"
            )
        raise NotImplementedError(
            "WealthKernel adapter is a skeleton: implement against their API docs "
            "once sandbox credentials are granted"
        )

    def execute_notional_buy(self, ticker: str, amount_pence: int) -> Fill:
        self._require_config()

    def latest_price_pence(self, ticker: str) -> int:
        self._require_config()
