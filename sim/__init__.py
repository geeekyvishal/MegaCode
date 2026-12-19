"""Optical channel simulation utilities for MegaCode v2."""

from sim.channel import (
    ChannelParams,
    linear_to_srgb,
    simulate_channel,
    srgb_to_linear,
)

__all__ = [
    "ChannelParams",
    "linear_to_srgb",
    "simulate_channel",
    "srgb_to_linear",
]
