import pytest

from tests.conftest import option, segment
from tracker.parse import STATUS_NO_NONSTOP, STATUS_OK, ParseError, parse, per_person

OK = {"search_metadata": {"status": "Success"}}
NO_RESULTS = {"search_metadata": {"status": "Success"},
              "error": "Google Flights hasn't returned any results for this query."}


def seg(number, dep="2027-05-13 15:20", airline="星宇航空"):
    return segment(airline, number, dep)


def test_per_person_one_adult_is_the_raw_price():
    assert per_person(9100, 1, "total") == 9100


def test_per_person_six_adults_divides_and_rounds_half_up():
    assert per_person(54600, 6, "total") == 9100
    assert per_person(51003, 6, "total") == 8501  # 8500.5 → 8501 (四捨五入, not banker's rounding)
    assert per_person(51002, 6, "total") == 8500  # 8500.33 → 8500
    assert per_person(51004, 6, "total") == 8501  # 8500.67 → 8501


def test_per_person_other_bases():
    assert per_person(9100, 6, "per_person") == 9100
    assert per_person(9100, 6, None) is None  # basis not confirmed: never guess
    assert per_person(None, 6, "total") is None


def test_parse_nonstop_flights_sorted_by_price():
    data = dict(OK,
                best_flights=[option(9100, [seg("JX 703")])],
                other_flights=[option(8800, [seg("IT 563", "2027-05-13 07:10", "台灣虎航")])],
                price_insights={"price_level": "typical", "typical_price_range": [8000, 12000]})
    r = parse(data, "q-1p", 1)
    assert r.status == STATUS_OK
    assert [f.flight_number for f in r.flights] == ["IT 563", "JX 703"]
    assert r.flights[0].price_raw == 8800 and r.flights[0].arrive_at == "2027-05-13 17:15"
    assert r.insights["price_level"] == "typical" and r.insights["price_history"] is None


def test_parse_no_results_is_no_nonstop():
    r = parse(NO_RESULTS, "q-1p", 1)
    assert r.status == STATUS_NO_NONSTOP and r.flights == []


def test_parse_empty_lists_is_no_nonstop():
    r = parse(dict(OK, best_flights=[], other_flights=[]), "q-6p", 6)
    assert r.status == STATUS_NO_NONSTOP


def test_parse_skips_options_with_stops():
    two = [seg("BR 383"), seg("BR 397", "2027-05-13 20:00")]
    r = parse(dict(OK, best_flights=[option(7000, two)]), "q", 1)
    assert r.status == STATUS_NO_NONSTOP
    assert any("非直飛" in n for n in r.notes)


def test_parse_missing_price_insights_is_fine():
    r = parse(dict(OK, best_flights=[option(9100, [seg("JX 703")])]), "q", 1)
    assert r.status == STATUS_OK and r.insights is None


def test_parse_option_without_price_is_skipped_but_all_unpriced_fails():
    data = dict(OK, best_flights=[option(9100, [seg("JX 703")]), option(None, [seg("CI 791")])])
    r = parse(data, "q", 1)
    assert [f.flight_number for f in r.flights] == ["JX 703"]
    with pytest.raises(ParseError):
        parse(dict(OK, best_flights=[option(None, [seg("CI 791")])]), "q", 1)


@pytest.mark.parametrize("bad", [
    {"search_metadata": {"status": "Success"}},  # neither best_flights nor other_flights
    dict(OK, best_flights="nope"),
    dict(OK, best_flights=[{"price": 1}]),
    dict(OK, best_flights=[option("9100", [seg("JX 703")])]),
    dict(OK, best_flights=[option(-5, [seg("JX 703")])]),
    dict(OK, best_flights=[option(9100, [{"airline": "星宇航空"}])]),
    [],
])
def test_parse_unexpected_format_raises(bad):
    with pytest.raises(ParseError):
        parse(bad, "q", 1)


@pytest.mark.parametrize("prices", [(9500, 9100), (9100, 9500)])
def test_duplicate_flight_keeps_the_lowest_price(prices):
    first, second = prices
    data = dict(OK, best_flights=[option(first, [seg("JX 703")])],
                other_flights=[option(second, [seg("JX 703")]), option(8800, [seg("IT 563")])])
    r = parse(data, "q", 1)
    assert [(f.flight_number, f.price_raw) for f in r.flights] == [("IT 563", 8800), ("JX 703", 9100)]
    assert any("JX 703 重複出現" in n and "9100" in n and "9500" in n for n in r.notes)


@pytest.mark.parametrize("field_name,value", [
    ("departure_airport", "TPE 2027-05-13 15:20"),
    ("arrival_airport", ["DAD"]),
    ("departure_airport", None),
])
def test_airport_that_is_not_an_object_raises_parse_error(field_name, value):
    s = seg("JX 703")
    s[field_name] = value
    with pytest.raises(ParseError):
        parse(dict(OK, best_flights=[option(9100, [s])]), "q", 1)


@pytest.mark.parametrize("bad", [
    {"search_metadata": "Success", "best_flights": []},
    dict(OK, best_flights=[option(9100, [seg("JX 703")])], price_insights="typical"),
    dict(OK, best_flights=[option(9100, ["JX 703"])]),
])
def test_other_nested_fields_raise_parse_error(bad):
    with pytest.raises(ParseError):
        parse(bad, "q", 1)
