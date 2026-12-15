# encoding: utf-8
"""A short-lived database session of its own, for code that runs inside
another action's transaction (signal receivers, IPackageController hooks).

Such code must never roll back, commit, expire or flush CKAN's scoped
session: ``resource_create`` calls ``package_update`` with
``defer_commit``, and a rollback there discards the pending resource, a
commit stores it early. A SAVEPOINT (``Session.begin_nested``) is no way
out either: releasing one dispatches SQLAlchemy's ``before_commit`` event,
on which CKAN re-indexes every changed package, and indexing calls
``package_show`` and its ``after_dataset_show`` hooks again, so a hook that
opens a savepoint re-indexes the same package without end.

:func:`side_session` gives a separate session on its own connection: a
failure there leaves CKAN's session untouched, and a write is committed on
its own (it does not wait for, or depend on, the caller's commit). It reads
only what is committed.
"""
import contextlib
from typing import Iterator

from sqlalchemy import orm

import ckan.model as model


@contextlib.contextmanager
def side_session() -> Iterator[orm.Session]:
    """A separate session: committed if the block succeeds, rolled back if
    it raises (the exception propagates), closed either way. Objects read
    from it are detached afterwards; their loaded attributes stay
    readable."""
    session = orm.Session(bind=model.meta.engine, expire_on_commit=False)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
