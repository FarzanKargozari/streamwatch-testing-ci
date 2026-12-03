"""Helpers that call a network connection and handle timeouts."""

from typing import Protocol


class Network(Protocol):
    """Anything with a `send()` method, such as a real socket wrapper or a mock."""

    def send(self) -> object: ...


def check_network(network: Network) -> object:
    """Send once. Return "NETWORK_ERROR" instead of raising on a timeout."""
    try:
        return network.send()
    except TimeoutError:
        return "NETWORK_ERROR"


def send_with_retry(network: Network) -> object:
    """Send, and retry once if the first attempt times out.

    If the retry also times out, the TimeoutError is raised to the caller.
    """
    try:
        return network.send()
    except TimeoutError:
        return network.send()
