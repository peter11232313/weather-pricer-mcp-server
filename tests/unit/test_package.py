import weather_pricer_mcp


def test_package_version_is_semver() -> None:
    parts = weather_pricer_mcp.__version__.split(".")
    assert len(parts) == 3
    assert all(p.isdigit() for p in parts)
