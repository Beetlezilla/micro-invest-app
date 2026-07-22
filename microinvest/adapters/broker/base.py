"""Broker provider interface. The real implementation (Phase 2) is an embedded
brokerage such as WealthKernel: notional (cash-amount) orders, fractional fills."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


class UnknownInstrument(Exception):
    pass


@dataclass(frozen=True)
class Fill:
    broker_ref: str
    ticker: str
    price_pence: int  # per whole share
    quantity_micro: int  # micro-shares (1e6 = one share)
    executed_at: datetime


class BrokerProvider(ABC):
    @abstractmethod
    def execute_notional_buy(self, ticker: str, amount_pence: int) -> Fill: ...

    @abstractmethod
    def latest_price_pence(self, ticker: str) -> int: ...
