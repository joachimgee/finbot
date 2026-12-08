"""Univers du daemon = univers de validation (financial_analyzer.daily.universe)."""

from types import SimpleNamespace

from financial_analyzer.daily.universe import filter_assets, is_validated_equity, us_equity_universe


def test_common_stocks_on_major_exchanges_are_kept():
    assert is_validated_equity("AAPL", "Apple Inc. Common Stock", "NASDAQ")
    assert is_validated_equity("JPM", "JPMorgan Chase & Co.", "NYSE")


def test_funds_otc_and_exotic_symbols_are_excluded():
    assert not is_validated_equity("SPY", "SPDR S&P 500 ETF Trust", "ARCA")
    assert not is_validated_equity("QQQ", "Invesco QQQ Trust", "NASDAQ")
    assert not is_validated_equity("TDLAF", "Some Foreign Co", "OTC")
    assert not is_validated_equity("BRK.B", "Berkshire Hathaway", "NYSE")
    assert not is_validated_equity("MTL-P", "Mechel Preferred", "NYSE")


def test_filter_assets_accepts_objects_and_dicts_and_skips_untradable():
    assets = [
        SimpleNamespace(symbol="AAPL", name="Apple Inc.", exchange="NASDAQ", status="active", tradable=True),
        {"symbol": "MSFT", "name": "Microsoft", "exchange": "NASDAQ", "status": "active", "tradable": True},
        {"symbol": "OLD", "name": "Old Co", "exchange": "NYSE", "status": "inactive", "tradable": False},
        {"symbol": "HALT", "name": "Halted Co", "exchange": "NYSE", "status": "active", "tradable": False},
        {"symbol": "IVV", "name": "iShares Core S&P 500 ETF", "exchange": "ARCA", "status": "active", "tradable": True},
    ]
    assert filter_assets(assets) == ["AAPL", "MSFT"]


def test_us_equity_universe_queries_active_us_equities():
    calls = {}

    class Api:
        def list_assets(self, **kw):
            calls.update(kw)
            return [{"symbol": "AAPL", "name": "Apple", "exchange": "NASDAQ", "status": "active", "tradable": True}]

    assert us_equity_universe(Api()) == ["AAPL"]
    assert calls == {"status": "active", "asset_class": "us_equity"}
