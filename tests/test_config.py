from core.config import LIVE_PHRASE, TradingConfig


def test_paper_is_default_and_live_requires_the_phrase():
    paper = TradingConfig(api_key="k", secret_key="s", paper=True)
    paper.validate()

    live = TradingConfig(api_key="k", secret_key="s", paper=False, allow_live="")
    try:
        live.validate()
    except RuntimeError:
        pass
    else:
        raise AssertionError("live without the phrase must be refused")

    allowed = TradingConfig(api_key="k", secret_key="s", paper=False, allow_live=LIVE_PHRASE)
    allowed.validate()


def test_missing_keys_are_refused():
    try:
        TradingConfig(api_key="", secret_key="").validate()
    except ValueError:
        pass
    else:
        raise AssertionError("empty credentials must be refused")
