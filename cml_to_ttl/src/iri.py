"""Minting of instance IRIs: ONE single function.

Rules (see also the README of the conversation):
  - deterministic: same names + same structure => same IRI, on every run;
  - independent of the file, the line, and the order within the file;
  - built only from what can be written where the element is REFERENCED in CML
    (a BC referenced by its name alone, a subdomain by its name alone)
    => no "domain" segment in a subdomain's IRI;
  - nested under the context for whatever only makes sense within a context
    (aggregate, entity, value object, event) => homonyms in two contexts
    get different IRIs;
  - the relationship TYPE is not part of the IRI (changing [U,S] to [P] must not
    create a new node);
  - symmetric relationship: sorted names (A<->B == B<->A); unnamed relationship:
    "<upstream>--<downstream>".

BASE is THE configuration variable to change (or the KG_BASE environment
variable). example.org is reserved (RFC 2606): placeholder value only.
"""
import os
from urllib.parse import quote

from rdflib import Namespace

BASE = os.environ.get("KG_BASE", "https://example.org/kg/insurance/")
if not BASE.endswith("/"):
    BASE += "/"

DDD_NS = "https://example.org/ddd-metamodel#"   # same: to be replaced, once only
D = Namespace(DDD_NS)

KINDS = ("map", "domain", "subdomain", "bc", "team", "rel")


def seg(name: str) -> str:
    """One IRI segment: every character outside [A-Za-z0-9_.~-] is encoded as %XX."""
    return quote(name, safe="")


def mint(kind: str, *path: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown IRI kind: {kind!r} (expected: {KINDS})")
    if not path or any(not p for p in path):
        raise ValueError(f"empty segment in {path!r}")
    return BASE + kind + "/" + "/".join(seg(p) for p in path)


def rel_key(name=None, upstream=None, downstream=None, participants=None) -> str:
    if name:
        return name
    if participants:
        return "--".join(sorted(participants))
    return f"{upstream}--{downstream}"
