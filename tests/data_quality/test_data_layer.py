from datetime import date

import pandas as pd
import pytest

from project_edge.data.calendar import SERIES_COLLISION, UNCLASSIFIED, classify_missing, missing_market_sessions
from project_edge.data.corporate_actions import (
    apply_overrides,
    cumulative_factor,
    parse_dividend,
    parse_mcp_actions,
    reconcile_factors,
)
from project_edge.data.manifest import Manifest
from project_edge.data.membership import MembershipError, members_on, validate
from project_edge.data.normalization import (
    assign_instrument_ids,
    build_symbol_map,
    combine_sources,
    mcp_stock_bars,
    ohlc_violations,
    split_equity,
)

D = date


# ---- corporate actions ------------------------------------------------------------------------------
def _actions_payload():
    return [
        {"symbol": "BAJFINANCE", "actions": [
            {"exDate": "2025-06-16", "actionType": "SPLIT", "adjustmentFactor": 0.5,
             "purpose": "Face Value Split (Sub-Division) - From Rs 2/- Per Share To Re 1/- Per Share"},
            {"exDate": "2025-06-16", "actionType": "BONUS", "adjustmentFactor": 0.2, "purpose": "Bonus 4:1"},
            {"exDate": "2025-05-30", "actionType": "DIVIDEND", "purpose": "Dividend - Rs 56 Per Share"},
        ]},
        {"symbol": "TVSMOTOR", "actions": [
            {"exDate": "2024-08-20", "actionType": "BONUS", "adjustmentFactor": 0.5,
             "purpose": "Bonus issue of NCRPS 1:1"}]},
        {"symbol": "RAYMOND", "actions": [
            {"exDate": "2025-05-14", "actionType": "OTHER", "purpose": "Demerger"}]},
        {"symbol": "BAD", "error": "upstream timeout"},
        {"symbol": "PART", "warning": "partial data", "actions": []},
    ]


def test_parse_mcp_actions_classification():
    df, flags = parse_mcp_actions(_actions_payload())
    baj = df[df.symbol == "BAJFINANCE"]
    assert (baj[baj.kind == "split_bonus"].status == "accepted").all()
    div = baj[baj.kind == "dividend"].iloc[0]
    assert div.dividend == 56 and div.status == "info"
    tvs = df[df.symbol == "TVSMOTOR"].iloc[0]
    assert tvs.status == "review" and tvs.reason == "non_equity_bonus"
    ray = df[df.symbol == "RAYMOND"].iloc[0]
    assert ray.kind == "demerger" and ray.status == "review"
    assert {(f["symbol"], f["flag"]) for f in flags} == {("BAD", "actions_unknown"), ("PART", "actions_incomplete")}


@pytest.mark.parametrize("purpose,amount", [
    ("Dividend - Rs 56 Per Share", 56),
    ("Interim Dividend - Rs 2.50 Per Share", 2.5),
    ("Final Dividend - Rs 10 Per Share / Special Dividend - Rs 5 Per Share", 15),
    ("Annual General Meeting", None),
])
def test_parse_dividend(purpose, amount):
    assert parse_dividend(purpose) == amount


def _bars(sym, rows):
    return pd.DataFrame([{"symbol": sym, "trade_date": d, "open": o, "close": c} for d, o, c in rows])


def test_reconcile_combined_split_bonus_matches_price_gap():
    df, _ = parse_mcp_actions(_actions_payload()[:1])
    bars = _bars("BAJFINANCE", [(D(2025, 6, 13), 9300, 9400), (D(2025, 6, 16), 940, 950)])
    out = reconcile_factors(df, bars)
    assert (out[out.kind == "split_bonus"].status == "accepted").all()  # 0.5 * 0.2 = 0.1 ~ 940/9400


def test_reconcile_mismatch_goes_to_review():
    df, _ = parse_mcp_actions([{"symbol": "X", "actions": [
        {"exDate": "2024-08-20", "actionType": "BONUS", "adjustmentFactor": 0.5, "purpose": "Bonus 1:1"}]}])
    bars = _bars("X", [(D(2024, 8, 19), 2500, 2500), (D(2024, 8, 20), 2490, 2500)])  # no price drop
    out = reconcile_factors(df, bars)
    assert out.iloc[0].status == "review" and out.iloc[0].reason.startswith("factor_mismatch")


def test_reconcile_no_bar_on_ex_date():
    df, _ = parse_mcp_actions([{"symbol": "X", "actions": [
        {"exDate": "2024-08-20", "actionType": "SPLIT", "adjustmentFactor": 0.5, "purpose": "Split"}]}])
    out = reconcile_factors(df, _bars("X", [(D(2024, 8, 19), 100, 100), (D(2024, 8, 21), 50, 50)]))
    assert out.iloc[0].reason == "no_price_on_ex_date"


def test_overrides_skip_and_demerger():
    df, _ = parse_mcp_actions(_actions_payload())
    out = apply_overrides(df, [
        {"symbol": "TVSMOTOR", "ex_date": "2024-08-20", "kind": "skip", "source": "NSE circular"},
        {"symbol": "RAYMOND", "ex_date": "2025-05-14", "kind": "demerger", "factor": 0.62, "source": "NSE circular"},
    ])
    assert out[out.symbol == "TVSMOTOR"].status.tolist() == ["skipped"]
    ray = out[out.symbol == "RAYMOND"]
    assert set(ray.status) == {"skipped", "accepted"}
    assert ray[ray.status == "accepted"].factor.iloc[0] == 0.62


@pytest.mark.parametrize("bad", [
    {"symbol": "TVSMOTOR", "ex_date": "2024-08-20", "kind": "skip"},                          # no source
    {"symbol": "NOPE", "ex_date": "2024-08-20", "kind": "skip", "source": "s"},               # no match
    {"symbol": "RAYMOND", "ex_date": "2025-05-14", "kind": "demerger", "factor": 1.2, "source": "s"},
    {"symbol": "RAYMOND", "ex_date": "2025-05-14", "kind": "merger", "factor": 0.5, "source": "s"},
])
def test_invalid_overrides_rejected(bad):
    df, _ = parse_mcp_actions(_actions_payload())
    with pytest.raises(ValueError):
        apply_overrides(df, [bad])


def test_cumulative_factor_applies_only_before_effective_date():
    idx = pd.DatetimeIndex(pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"]))
    k = cumulative_factor(idx, [(D(2024, 1, 3), 0.5), (D(2024, 1, 4), 0.8)])
    assert k.tolist() == [0.4, 0.4, 0.8, 1.0]


# ---- normalization ----------------------------------------------------------------------------------
def _mcp_payload(rows):
    return [{"data": [{"symbol": s, "series": ser, "date": d, "open": 10, "high": 11, "low": 9, "close": 10.5,
                       "volume": 100, "totalTradedValue": 1050} for s, ser, d in rows]}]


def test_series_split_rejects_non_equity():
    bars = mcp_stock_bars(_mcp_payload([("A", "EQ", "2024-01-01"), ("A", "N1", "2024-01-02"),
                                        ("B", "BE", "2024-01-01"), ("A", "EQ", "2024-01-01")]))
    assert len(bars) == 3                      # duplicate dropped
    eq, rej = split_equity(bars)
    assert set(eq.series) == {"EQ", "BE"} and rej.series.tolist() == ["N1"]


def test_symbol_change_maps_to_same_isin():
    eql = pd.DataFrame({"symbol": ["ETERNAL"], "isin": ["INE758T01015"]})
    ch = pd.DataFrame({"old_symbol": ["ZOMATO"], "new_symbol": ["ETERNAL"], "change_date": [D(2025, 3, 20)]})
    mapping = build_symbol_map(eql, ch)
    assert mapping["ZOMATO"] == mapping["ETERNAL"] == "INE758T01015"
    ids = assign_instrument_ids(pd.DataFrame({"symbol": ["ZOMATO", "ETERNAL", "UNKNOWN"]}), mapping)
    assert ids.instrument_id.tolist() == ["INE758T01015", "INE758T01015", "NSE:UNKNOWN"]


def test_bhavcopy_wins_duplicates_and_reports_mismatch():
    cols = ["symbol", "trade_date", "open", "high", "low", "close", "volume"]
    mcp = pd.DataFrame([["A", D(2024, 1, 1), 10, 11, 9, 10, 100], ["A", D(2024, 1, 2), 10, 11, 9, 10, 100]],
                       columns=cols)
    bhav = pd.DataFrame([["A", D(2024, 1, 2), 10, 11, 9, 10.5, 100]], columns=cols)
    bars, mism = combine_sources(mcp, bhav)
    assert len(bars) == 2
    assert bars[bars.trade_date == D(2024, 1, 2)].close.iloc[0] == 10.5
    assert len(mism) == 1


def test_ohlc_violations():
    df = pd.DataFrame({"open": [10, 10, 10], "high": [11, 9, 11], "low": [9, 9, 9], "close": [10, 10, 10],
                       "volume": [1, 1, -1], "traded_value": [1, 1, 1]})
    assert ohlc_violations(df).index.tolist() == [1, 2]


def test_parse_udiff_bhavcopy_keeps_isin(tmp_path):
    from project_edge.data.sources.manual import parse_bhavcopy
    p = tmp_path / "BhavCopy_NSE_CM_0_0_0_20240102_F_0000.csv"
    p.write_text("TradDt,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol,TtlTrfVal,ISIN\n"
                 "2024-01-02,TCS,EQ,3800,3850,3790,3840,1000,3840000, INE467B01029\n"
                 "2024-01-02,TCS,N1,100,100,100,100,1,100,INE467B07XXX\n")
    df = parse_bhavcopy(p)
    assert df["isin"].tolist() == ["INE467B01029", "INE467B07XXX"]
    assert df["trade_date"].iloc[0] == D(2024, 1, 2) and df["close"].iloc[0] == 3840


# ---- membership -------------------------------------------------------------------------------------
def _members(rows):
    return pd.DataFrame([{"index_name": "NIFTY 200", "isin": i, "symbol": i, "effective_from": f,
                          "effective_to": t, "verification_status": "verified"} for i, f, t in rows])


def test_members_on_end_date_exclusive():
    m = validate(_members([("I1", D(2023, 1, 1), D(2024, 3, 29)), ("I2", D(2024, 3, 29), None)]))
    assert members_on(m, "NIFTY 200", D(2024, 3, 28)) == {"I1"}
    assert members_on(m, "NIFTY 200", D(2024, 3, 29)) == {"I2"}


@pytest.mark.parametrize("rows", [
    [("I1", D(2024, 1, 1), D(2023, 1, 1))],                                    # reversed interval
    [("I1", D(2023, 1, 1), D(2024, 6, 1)), ("I1", D(2024, 1, 1), None)],       # overlap
    [("I1", D(2023, 1, 1), None), ("I1", D(2024, 1, 1), None)],                # open interval then another
])
def test_membership_errors(rows):
    with pytest.raises(MembershipError):
        validate(_members(rows))


# ---- calendar / missing sessions --------------------------------------------------------------------
def test_classify_missing_series_collision():
    s = [D(2024, 1, 1), D(2024, 1, 2), D(2024, 1, 3), D(2024, 1, 4)]
    eq = pd.DataFrame({"instrument_id": "I", "symbol": "A", "trade_date": [s[0], s[3]]})
    rej = pd.DataFrame({"symbol": ["A"], "trade_date": [s[1]]})
    miss, expected = classify_missing(eq, rej, s)
    assert expected == 4
    assert dict(zip(miss.trade_date, miss.classification, strict=True)) == {s[1]: SERIES_COLLISION, s[2]: UNCLASSIFIED}


def test_classify_missing_with_eligibility_counts_absent_members():
    s = [D(2024, 1, 1), D(2024, 1, 2)]
    eq = pd.DataFrame({"instrument_id": "I", "symbol": "A", "trade_date": s})
    miss, expected = classify_missing(eq, pd.DataFrame(), s, {"I": set(s), "J": {s[0]}})
    assert expected == 3 and miss.instrument_id.tolist() == ["J"]


def test_missing_market_sessions_needs_holidays():
    s = [D(2024, 1, 1), D(2024, 1, 3)]
    assert missing_market_sessions(s, None) == []
    assert missing_market_sessions(s, {D(2024, 1, 5)}) == [D(2024, 1, 2)]


# ---- manifest ---------------------------------------------------------------------------------------
def test_manifest_detects_tamper_and_missing(tmp_path):
    m = Manifest(tmp_path / "manifest.jsonl", tmp_path)
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text("x")
    b.write_text("y")
    m.record(a, source_id="t")
    m.record(b, source_id="t")
    assert m.verify() == []
    a.write_text("changed")
    b.unlink()
    assert sorted(m.verify()) == ["checksum mismatch: a.json", "missing: b.json"]
