"""Additive source adapters; importing this package never runs a source."""
from .registry import (
    NOT_MODIFIED, AdapterSpec, SourceBudget, SourceContext, SourceError, SourceResponse,
    execute_source_plan, get_adapter, list_adapters, register_adapter,
)

def register_builtin_adapters():
    """Register reviewed production adapters without credentials or HTTP."""
    from . import (github_graphql, openalex, ror, huggingface, nih_reporter,
                   nsf_awards, sbir_sttr, imo, ioi, icpc, official_pages)
    from .legacy import register_legacy_adapters
    for module in (github_graphql, openalex, ror, huggingface, nih_reporter,
                   nsf_awards, sbir_sttr, imo, ioi, icpc, official_pages):
        register_adapter(module.SPEC, module.collect, getattr(module, "plan_jobs", None))
    register_legacy_adapters()


__all__ = ["NOT_MODIFIED", "AdapterSpec", "SourceBudget", "SourceContext", "SourceError",
           "SourceResponse", "execute_source_plan", "get_adapter",
           "list_adapters", "register_adapter", "register_builtin_adapters"]
