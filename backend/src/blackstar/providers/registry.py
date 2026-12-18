"""Provider singletons and the status table shown in the terminal's PROV panel."""

from __future__ import annotations

from ..schemas import ProviderStatus
from .market import CoinbaseProvider, FinnhubProvider, MarketRouter, YahooProvider
from .news import GDELTProvider, SECProvider, SerperProvider
from .physical import EIAProvider, FIRMSProvider, NWSProvider, USGSProvider

usgs = USGSProvider()
nws = NWSProvider()
firms = FIRMSProvider()
eia = EIAProvider()
gdelt = GDELTProvider()
serper = SerperProvider()
sec = SECProvider()
coinbase = CoinbaseProvider()
finnhub = FinnhubProvider()
yahoo = YahooProvider()
market = MarketRouter(coinbase, finnhub, yahoo, eia)

CORE = [usgs, nws, firms, eia, gdelt, serper, sec, coinbase, finnhub, yahoo]


def all_statuses() -> list[ProviderStatus]:
    out = [p.status() for p in CORE]
    try:
        from ..orbital.service import ORBITAL_PROVIDERS  # built by the orbital module
        out += [p.status() for p in ORBITAL_PROVIDERS]
    except Exception as e:  # noqa: BLE001
        out.append(ProviderStatus(id="orbital", name="Orbital service", category="satellite", state="down",
                                  detail=f"orbital module not loaded: {e}"))
    from ..reasoning.llm import get_llm
    out.append(get_llm().status())
    try:
        from ..execution.venues import VENUES
        out += [v.status() for v in VENUES.values()]
    except Exception as e:  # noqa: BLE001
        out.append(ProviderStatus(id="execution", name="Execution venues", category="execution", state="down",
                                  detail=str(e)))
    try:
        from ..marketplace.registry import marketplace_statuses
        out += marketplace_statuses()
    except Exception:  # noqa: BLE001
        pass
    return out
