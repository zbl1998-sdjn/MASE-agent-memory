from typing import Any


def extract_question_scope_filters(query: str) -> dict[str, Any]:
    """Compatibility wrapper over the maintained temporal/scope parser."""
    from mase_tools.legacy import extract_question_scope_filters as _extract

    result = dict(_extract(query))
    result["query"] = query
    temporal_range = result.get("temporal_range")
    if temporal_range:
        result["date_range"] = temporal_range
    elif result.get("relative_terms"):
        result["date_hint"] = result["relative_terms"][0]
    return result
