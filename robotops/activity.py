"""Owner-local UI state, independent of immutable releases and catalog write locks."""

import json
import sqlite3
import time
from contextlib import closing, contextmanager

from . import util


@contextmanager
def database():
    root = util.STATE / "workspace"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / "activity.sqlite", timeout=5)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS positions (slot TEXT PRIMARY KEY, updated INTEGER, doc TEXT)"
        )
        yield db


def remember(q):
    if q.project is not None:
        slot = "project"
        doc = dict(project=q.project)
    else:
        v = q.viewer
        slot = f"{v.release}/{v.episode}"
        doc = v.model_dump()
    with database() as db:
        db.execute(
            "INSERT OR REPLACE INTO positions VALUES(?,?,?)",
            (slot, time.time_ns(), json.dumps(doc)),
        )
        db.execute(
            "DELETE FROM positions WHERE slot IN (SELECT slot FROM positions WHERE slot!='project' ORDER BY updated DESC LIMIT -1 OFFSET 96)"
        )
    return dict(saved=True)


def state(q):
    with database() as db:
        project = db.execute(
            "SELECT updated,doc FROM positions WHERE slot='project'"
        ).fetchone()
        if q.release:
            data = db.execute(
                "SELECT updated,doc FROM positions WHERE slot=?",
                (f"{q.release}/{q.episode}",),
            ).fetchone()
        else:
            data = db.execute(
                "SELECT updated,doc FROM positions WHERE slot!='project' ORDER BY updated DESC LIMIT 1"
            ).fetchone()
    return dict(
        last="project"
        if project and (not data or project[0] > data[0])
        else "viewer"
        if data
        else None,
        project=json.loads(project[1])["project"] if project else None,
        viewer=json.loads(data[1]) if data else None,
    )
