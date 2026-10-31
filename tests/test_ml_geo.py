"""The ML travel feature and the generator must agree on where countries are."""

from spendguard_generator.reference import COUNTRIES
from spendguard_ml.geo import COUNTRY_LATLON, country_km


def test_country_points_match_the_generator():
    assert COUNTRY_LATLON == COUNTRIES


def test_country_distance():
    assert country_km("US", "US") == 0
    assert 10_000 < country_km("US", "JP") < 11_500  # New York to Tokyo
    assert country_km("US", None) == 0
