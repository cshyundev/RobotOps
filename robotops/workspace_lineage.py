"""One hop of recorded dependencies. No live reads, project defaults or share grants."""

# consumer, input field, source, object keys vs list/scalar values.
# A run ID is always relative to its consumer's project.
_EDGES = (
    ("release", "parents", "release", True),
    ("release", "artifacts", "artifact", True),
    ("run", "inputs", "release", False),
    ("run", "artifact_pins", "artifact", True),
    ("artifact", "run", "run", False),
    ("artifact", "datasets", "release", True),
    ("artifact", "inputs", "artifact", True),
    ("report", "runs", "run", False),
)


def _node(store, kind, key):
    row = store.get(kind, key)
    node = dict(kind=kind, id=row[kind])
    if kind == "release":
        node.update(label=row["title"], deleted=bool(store.get("deleted", key, {})))
    elif kind == "artifact":
        node.update(label=f"{row['name']} v{row['version']}", project=row["project"])
    else:
        node.update(
            project=row["project"],
            label=row["experiment" if kind == "run" else "title"],
        )
    return node


def neighborhood(store, q):
    key = f"{q.project}/{q.id}" if q.project else q.id
    center = _node(store, q.kind, key)
    upstream, downstream = {}, {}
    # Read only the relevant fields, never file manifests, report HTML or source data.
    for consumer, field, source, keyed in _EDGES:
        path = "$." + field
        if consumer == q.kind:
            values = store.db.execute(
                """SELECT item.key, item.value FROM records, json_each(records.doc, ?) item
                   WHERE records.kind=? AND records.id=?""",
                (path, consumer, key),
            )
            for name, value in values:
                ident = name if keyed else value
                if ident:
                    if source == "run":
                        ident = center["project"] + "/" + ident
                    upstream[source, ident] = None
        if source == q.kind:
            # json_each also returns one value for a scalar producer run.
            column = "item.key" if keyed else "item.value"
            consumers = store.db.execute(
                f"""SELECT id FROM records WHERE kind=?
                    AND (? IS NULL OR json_extract(doc,'$.project')=?)
                    AND EXISTS (SELECT 1 FROM json_each(records.doc, ?) item WHERE {column}=?)
                    ORDER BY rowid DESC""",
                (consumer, q.project, q.project, path, q.id),
            )
            for (ident,) in consumers:
                downstream[consumer, ident] = None

    def page(keys, offset):
        return dict(
            total=len(keys),
            items=[
                _node(store, *node) for node in list(keys)[offset : offset + q.limit]
            ],
        )

    return dict(
        center=center,
        upstream=page(upstream, q.before),
        downstream=page(downstream, q.after),
    )
