"""A minimal example function, used as the first pytest smoke test."""


def get_weather(temp: float) -> str:
    """Return "hot" above 20 degrees, otherwise "cold"."""
    if temp > 20:
        return "hot"
    else:
        return "cold"
