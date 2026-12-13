"""Standardized evidence records with provenance."""

import hashlib, json
from datetime import datetime

class EvidenceRef:
    def __init__(self, source_type, source_id, case_id=None, scope_id=None, ad_id=None,
                 delivery_id=None, reported_on=None, metric=None, value=None, note=None):
        self.source_type = source_type
        self.source_id = source_id
        self.case_id = case_id
        self.scope_id = scope_id
        self.ad_id = ad_id
        self.delivery_id = delivery_id
        self.reported_on = reported_on
        self.metric = metric
        self.value = value
        self.note = note

    def to_dict(self):
        d = {"source_id": self.source_id, "detail": self.note or ""}
        return d

    def to_full(self):
        return {
            "source_type": self.source_type,
            "source_id": self.source_id,
            "case_id": self.case_id,
            "scope_id": self.scope_id,
            "ad_id": self.ad_id,
            "delivery_id": self.delivery_id,
            "reported_on": self.reported_on,
            "metric": self.metric,
            "value": self.value,
            "note": self.note,
        }


def make_evidence(source_type, source_id, note, **kw):
    return EvidenceRef(source_type=source_type, source_id=source_id, note=note, **kw)


def media_hash(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None
