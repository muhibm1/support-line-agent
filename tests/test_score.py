from decimal import Decimal

from supportline.score import digit_runs, said, total_mentioned


def test_numbers_read_in_groups():
    assert digit_runs("forty eight seventeen") == ["4817"]
    assert digit_runs("seventy five six seven eight") == ["75678"]
    assert digit_runs("order four, five, two, five") == ["4525"]
    assert digit_runs("double seven oh two") == ["7702"]


def test_hundreds():
    assert digit_runs("one hundred twenty three dollars and fifty three cents") == ["123", "53"]
    assert digit_runs("one hundred and five") == ["105"]
    assert digit_runs("two hundred dollars") == ["200"]


def test_separate_numbers_are_not_glued():
    # "one chef knife" then "one two eight three" must not read as 11283 or 1709-like joins
    assert not said("1709", "one chef knife. order one two eight three placed on november nineteenth")
    assert said("1283", "one chef knife. order one two eight three placed on november nineteenth")


def test_totals():
    assert total_mentioned(Decimal("123.53"), "The total is one hundred twenty three dollars and fifty three cents")
    assert total_mentioned(Decimal("70.95"), "seventy dollars and ninety five cents")
    assert total_mentioned(Decimal("70.95"), "That comes to $70.95.")
    assert not total_mentioned(Decimal("70.95"), "seventy dollars, then ninety items in all, five cents off")
