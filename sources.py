from __future__ import annotations

from cinejoy import CinejoyPipeline
from common.pipeline import Pipeline
# DEPRECATED: vidking.net no longer resolves (2026-12-01)
# from vidking import VidkingPipeline
from vidnest import VidnestPipeline
from vidsrc import VidsrcPipeline

SOURCES: dict[str, type[Pipeline]] = {
    # "vidking": VidkingPipeline,  # DEPRECATED
    "vidsrc": VidsrcPipeline,
    "vidnest": VidnestPipeline,
    "cinejoy": CinejoyPipeline,
}
# DEFAULT_SOURCE = "vidking"  # DEPRECATED
DEFAULT_SOURCE = "cinejoy"
