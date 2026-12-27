"""Print validation digests for comparison without publishing an audit."""

import collections
import hashlib
import json
import sys
from pathlib import Path


def main():
    sys.path.insert(0, str(Path.cwd()))
    from robotops import catalog, load, validate

    summary = collections.Counter()
    records = {}
    total = 0
    for key, source in catalog().items():
        episode = load(source)
        checks = validate(episode)
        total += len(episode)
        summary.update(c["status"] for c in checks)
        encoded = json.dumps(
            [episode.src.family, len(episode), checks],
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
        ).encode()
        records[key] = hashlib.sha256(encoded).hexdigest()
        del episode
    print(
        json.dumps(dict(total=total, summary=summary, records=records), sort_keys=True)
    )


if __name__ == "__main__":
    main()
