# encoding: utf-8
"""Receivers and hooks that run inside another action must neither roll
back nor commit that action's transaction (side_session.py).

``resource_create`` calls ``package_update`` with ``defer_commit``, and the
``action_succeeded`` receivers (access/audit.py) and the IPackageController
hooks (research/minting.py) run before the outer commit. A
``model.Session.rollback()`` in their error paths used to discard the
pending change, and the audit receivers' commit stored it early. They now
read and write in a separate session. Not in a SAVEPOINT either: releasing
one dispatches ``before_commit``, on which CKAN re-indexes, and
``after_dataset_show`` then ran again without end."""
import os

import pytest

pytest.importorskip('ckan.tests.factories')

import sqlalchemy as sa  # noqa: E402

from ckan.tests import factories  # noqa: E402

from .conftest import ckan_markers, dataset_data  # noqa: E402


def _broken_query(package_ref=None, session=None):
    """A failing statement: aborts the Postgres transaction it runs in
    (the session given, else CKAN's)."""
    import ckan.model as model
    (session or model.Session).execute(
        sa.text('SELECT * FROM rewi_no_such_table'))


@pytest.fixture
def pending_title():
    """A package with an uncommitted title change in the session, as in a
    deferred transaction; returns (package id, new title)."""
    import ckan.model as model
    org = factories.Organization()
    dataset = factories.Dataset(**dataset_data(org['id'], 'public'))
    pkg = model.Package.get(dataset['id'])
    title = 'Changed {}'.format(os.urandom(3).hex())
    pkg.title = title
    model.Session.flush()
    return pkg.id, title


def _stored_title(package_id):
    import ckan.model as model
    model.Session.remove()
    return model.Package.get(package_id).title


class TestAuditReceivers(object):
    pytestmark = ckan_markers()

    def test_failed_audit_row_keeps_the_pending_change(self, pending_title):
        import ckan.model as model
        from ckanext.rewi_schemas.access import audit
        package_id, title = pending_title
        # action is NOT NULL: the insert fails, in its own session.
        audit._safe_write(None, None, 'package', package_id, None, {})
        model.Session.commit()
        assert _stored_title(package_id) == title

    def test_audit_row_does_not_commit_the_callers_change(
            self, pending_title):
        import ckan.model as model
        from ckanext.rewi_schemas.access import audit
        from ckanext.rewi_schemas.access.model import Audit
        package_id, title = pending_title
        audit._safe_write(None, 'test.separate', 'package', package_id,
                          None, {})
        model.Session.rollback()
        assert _stored_title(package_id) != title
        assert model.Session.query(Audit).filter_by(
            action='test.separate').count() == 1

    def test_failed_activity_read_keeps_the_pending_change(
            self, pending_title, monkeypatch):
        import contextlib
        import ckan.model as model
        from ckanext.rewi_schemas import side_session
        from ckanext.rewi_schemas.access import audit

        @contextlib.contextmanager
        def broken():
            with side_session.side_session() as session:
                _broken_query(session=session)
                yield session

        monkeypatch.setattr(audit, 'side_session', broken)
        package_id, title = pending_title
        assert audit.previous_from_activity(package_id, None) is None
        model.Session.commit()
        assert _stored_title(package_id) == title


class TestMintingHooks(object):
    pytestmark = ckan_markers()

    @pytest.mark.parametrize('hook', ['show', 'update'])
    def test_failed_doi_lookup_keeps_the_pending_change(
            self, pending_title, monkeypatch, hook):
        import ckan.model as model
        from ckanext.rewi_schemas.research import minting
        monkeypatch.setattr(minting, 'row_for_package', _broken_query)
        package_id, title = pending_title
        if hook == 'show':
            minting.after_dataset_show({}, {'id': package_id})
        else:
            minting.after_dataset_update({'id': package_id})
        model.Session.commit()
        assert _stored_title(package_id) == title

    def test_failed_search_lookup_keeps_the_pending_change(
            self, pending_title, monkeypatch):
        import ckan.model as model
        from ckanext.rewi_schemas.research import minting
        monkeypatch.setattr(minting, 'rows_for_packages', _broken_query)
        package_id, title = pending_title
        minting.after_dataset_search([{'id': package_id}])
        model.Session.commit()
        assert _stored_title(package_id) == title

    def test_show_hook_dispatches_no_commit_events(self, pending_title):
        """A SAVEPOINT here re-indexed the package without end: releasing
        it fires ``before_commit``, CKAN re-indexes, indexing calls
        package_show, which calls this hook again."""
        import ckan.model as model
        from sqlalchemy import event
        from ckanext.rewi_schemas.research import minting
        package_id, _title = pending_title
        seen = []

        def count(session):
            seen.append(session)

        event.listen(model.Session, 'before_commit', count)
        try:
            minting.after_dataset_show({}, {'id': package_id})
            minting.after_dataset_update({'id': package_id})
            minting.after_dataset_search([{'id': package_id}])
        finally:
            event.remove(model.Session, 'before_commit', count)
        assert seen == []
