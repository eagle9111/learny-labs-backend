from enum import Enum

class Provider(str, Enum):
    GOOGLE = "google"


class DiagramContentType(str, Enum):
    """Content types that represent visual/diagram board items."""
    JSON_TABLE = "json_table"
    JSON_CHART = "json_chart"
    MERMAID_DIAGRAM = "mermaid_diagram"
    GRAPH = "graph"
    DIAGRAM = "diagram"
    DRAWING = "drawing"

