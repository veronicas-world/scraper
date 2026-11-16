"""Keep one compact grant fact without dropping an otherwise valid award."""
from __future__ import annotations

from ._facts import _observation_size, fit


def fit_grant(ctx, source_id, source_url, data, *, optional=(), text_fields=()):
    data = fit(ctx, source_id, source_url, "grant_award", data, optional=optional)
    if hasattr(ctx, "persistence_mode") and ctx.persistence_mode == "research":
        # The shared fitter measures the actual temporary research record and
        # discloses any compaction. Do not reapply the old persistence envelope.
        return data
    # fit() handles ordinary rows. Long UTF-8 organization/investigator names
    # can still overflow after title truncation. Shorten only descriptive text,
    # never source identifiers, award amounts, dates or investigator counts.
    fields = [(data, key) for key in text_fields if isinstance(data.get(key), str)]
    fields.extend((pi, "name") for pi in data.get("pis", [])
                  if isinstance(pi, dict) and isinstance(pi.get("name"), str))
    fields.extend((data["co_pis"], i) for i, name in enumerate(data.get("co_pis", []))
                  if isinstance(name, str))
    while _observation_size(ctx.spec, ctx.job, source_id, source_url,
                            "grant_award", data, None) > ctx.spec.max_fact_bytes:
        choices = [(obj, key) for obj, key in fields if len(obj[key]) > 8]
        if not choices:
            break  # emit() remains the authoritative fail-closed size gate.
        obj, key = max(choices, key=lambda field: len(field[0][field[1]].encode("utf-8")))
        obj[key] = obj[key][:max(8, len(obj[key]) - 4)].rstrip()
    return data
