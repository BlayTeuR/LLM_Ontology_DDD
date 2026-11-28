"""Intended state of the knowledge graph, to check an artifact against what is already validated.

The view is: the validated artifacts (--existing) WITHOUT every node that belongs to a source file replaced
by the new artifact, PLUS the new artifact. This is the intended state of the KG after the load (same node
replacement rule as the Neo4j loader): an element removed or renamed in the new version cannot hide a broken
reference held by another artifact. Neo4j can differ for links between artifacts (DETACH DELETE, see README.md).

Replacement is by source file, never by IRI. An IRI shared with ANOTHER source stays merged here, and the
validators report it (a node must have a single ddd:sourceFile).
"""
import glob
import os

from rdflib import Graph


def is_source_file(predicate):
    return str(predicate).endswith("sourceFile")      # same test as the Neo4j loader


def source_files(graph):
    return {str(o) for _, p, o in graph if is_source_file(p)}


def expand(paths):
    """Existing artifacts given as files, glob patterns or folders (every .ttl inside)."""
    files = []
    for path in paths or []:
        if os.path.isdir(path):
            files += sorted(glob.glob(os.path.join(path, "*.ttl")))
        else:
            files += sorted(glob.glob(path)) or [path]
    return files


def read(path):
    """Parse a Turtle file. A missing file gets a clear message (rdflib reports a misleading path)."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"file not found: {path}")
    return Graph().parse(path, format="turtle")


def build_view(new_path, existing_paths=None):
    """Return (view graph, source files replaced by the new artifact, triples dropped from the existing ones)."""
    new = read(new_path)
    replaced = source_files(new)
    existing = [read(path) for path in expand(existing_paths)]
    # A node is dropped as a whole, whichever existing file describes it: the loader deletes the node, not a part of it.
    gone = {s for old in existing for s, p, o in old if is_source_file(p) and str(o) in replaced}
    view, dropped = Graph(), 0
    for old in existing:
        for triple in old:
            if triple[0] in gone:
                dropped += 1
            else:
                view.add(triple)
    view += new
    return view, replaced, dropped
