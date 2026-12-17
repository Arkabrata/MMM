"""Ad-platform data connectors: Meta Marketing API and Google Ads API (incl. YouTube).

Use ``mmm-tool pull SOURCES.yaml`` to turn platform data into the weekly CSV the model reads.
"""

from mmm_tool.connectors.base import ConnectorError, load_dotenv
from mmm_tool.connectors.sources import (
    PullResult,
    SourcesConfigError,
    load_sources_config,
    pull,
)

__all__ = [
    "ConnectorError",
    "PullResult",
    "SourcesConfigError",
    "load_dotenv",
    "load_sources_config",
    "pull",
]
