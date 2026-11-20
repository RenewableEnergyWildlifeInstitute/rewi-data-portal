# encoding: utf-8
"""Dataset comments (ckanext-comments) under the access tiers
(architecture.md 6.4 E14; client review 2026-11).

ckanext-comments brings the threads, comments, approval states, widget
and API, but its auth functions are open: ``comments_thread_show`` and
``comments_comment_show`` allow anonymous callers and never look at the
commented record, so a PRIVATE dataset's discussion would be readable by
anyone who knows its id. Every one of its auth functions is chained here
(:data:`CHAINED_AUTH`); the tests fail if upstream adds one we do not wrap.

The rules, decided on the record's *current* tier on every call, so a
dataset made PRIVATE hides its discussion at once:

- Only threads on a package of a type in ``rewi.comments.package_types``
  (default: ``dataset``) exist. Resource, user and group threads, and
  threads on projects and papers, are refused.
- Reading and writing need a signed-in, active user who can see the
  dataset (``package_show``). A PRIVATE dataset's thread is hidden from
  non-members as NotFound, like the dataset itself (E1). PUBLIC and
  META-ONLY threads are open to every signed-in user (client decision:
  signed-out visitors do not read comments).
- Moderators are sysadmins and Administrators of the dataset's
  organization (:func:`is_moderator`, wired through
  ``ckanext.comments.moderator_checker``). They approve, and delete any
  comment in any state; an author may delete their own comment.
- New comments are drafts (``ckanext.comments.require_approval``). A
  comment by a trusted author (a sysadmin, a member of any organization,
  or someone with ``rewi.comments.auto_approve_after`` approved comments)
  is approved as soon as it is created; any other comment waits and the
  organization's Administrators are emailed.
- At most ``rewi.comments.max_per_hour`` comments per user per hour, each
  at most ``rewi.comments.max_length`` characters.
- Comments are not activities. Deletions and moderator approvals are
  written to ``rewi_audit`` (no comment text) and show on the dataset's
  Governance tab.
"""
import datetime
import logging
from typing import Any, Dict, Optional

import ckan.authz as authz
import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit, mail, policy
from ckanext.rewi_schemas.access import config as cfg

log = logging.getLogger(__name__)

#: Every auth function ckanext-comments registers, all chained here.
CHAINED_AUTH = (
    'comments_thread_create', 'comments_thread_show',
    'comments_thread_delete', 'comments_comment_create',
    'comments_reply_create', 'comments_comment_show',
    'comments_comment_approve', 'comments_comment_delete',
    'comments_comment_update',
)

SUBJECT_TYPE = 'package'


# -- configuration ------------------------------------------------------------

package_types = cfg.comment_package_types
auto_approve_after = cfg.comment_auto_approve_after
max_per_hour = cfg.comment_max_per_hour
max_length = cfg.comment_max_length


# -- the commented record -----------------------------------------------------

def _comment_model():
    from ckanext.comments.model import Comment
    return Comment


def _thread_model():
    from ckanext.comments.model import Thread
    return Thread


def _comment(comment_id: Optional[str]):
    if not comment_id:
        return None
    Comment = _comment_model()
    return (model.Session.query(Comment)
            .filter(Comment.id == comment_id).one_or_none())


def _thread(thread_id: Optional[str]):
    if not thread_id:
        return None
    Thread = _thread_model()
    return (model.Session.query(Thread)
            .filter(Thread.id == thread_id).one_or_none())


class Subject(object):
    """What a comments call is about: ``package`` is None when the thread
    is not on a package; ``supported`` says whether comments are on for
    it at all."""

    def __init__(self, subject_type: Optional[str], subject_id: Any):
        self.subject_type = subject_type
        self.package = None
        if subject_type == SUBJECT_TYPE and subject_id:
            self.package = model.Package.get(str(subject_id))

    @property
    def supported(self) -> bool:
        pkg = self.package
        return bool(pkg is not None and pkg.state == 'active'
                    and (pkg.type or 'dataset') in package_types())


def subject_of(data_dict: Dict[str, Any]) -> Subject:
    """The subject of any comments_* call: from ``subject_type`` /
    ``subject_id``, a comment ``id``, a ``reply_to_id`` or a ``thread_id``
    (or a thread's ``id`` for thread_delete)."""
    data_dict = data_dict or {}
    if data_dict.get('subject_type') or data_dict.get('subject_id'):
        return Subject(data_dict.get('subject_type'),
                       data_dict.get('subject_id'))
    comment = _comment(data_dict.get('id') or data_dict.get('reply_to_id'))
    thread = comment.thread if comment is not None else _thread(
        data_dict.get('thread_id') or data_dict.get('id'))
    if thread is None:
        return Subject(None, None)
    return Subject(thread.subject_type, thread.subject_id)


# -- who may do what ----------------------------------------------------------

def _user(context: Dict[str, Any]) -> Optional[model.User]:
    user = context.get('auth_user_obj')
    if isinstance(user, model.User) and user.is_active:
        return user
    return policy.user_object(context.get('user') or None)


def can_read(user: Optional[model.User], pkg: Optional[model.Package]) -> bool:
    """A signed-in user who may see the dataset itself."""
    if user is None or pkg is None:
        return False
    try:
        toolkit.check_access('package_show',
                             {'user': user.name, 'auth_user_obj': user},
                             {'id': pkg.id})
    except (toolkit.NotAuthorized, toolkit.ObjectNotFound):
        return False
    return True


def is_moderator(user: Any, comment: Any = None, thread: Any = None) -> bool:
    """``ckanext.comments.moderator_checker``: a sysadmin, or an
    Administrator of the commented dataset's organization."""
    user = policy.user_object(user)
    if user is None:
        return False
    if user.sysadmin:
        return True
    if thread is None and comment is not None:
        thread = comment.thread
    if thread is None or thread.subject_type != SUBJECT_TYPE:
        return False
    pkg = model.Package.get(thread.subject_id)
    if pkg is None or not pkg.owner_org:
        return False
    return authz.has_user_permission_for_group_or_org(
        pkg.owner_org, user.name, 'membership')


def _guard(context: Dict[str, Any], data_dict: Dict[str, Any]):
    """(user, subject) when the caller may take part in the subject's
    discussion at all; otherwise raises ObjectNotFound for a PRIVATE
    dataset the caller may not know about, or returns (None, subject)."""
    subject = subject_of(data_dict)
    user = _user(context)
    if not subject.supported:
        return None, subject
    if policy.hidden_package(user, subject.package):
        raise toolkit.ObjectNotFound(toolkit._('Dataset not found'))
    if not can_read(user, subject.package):
        return None, subject
    return user, subject


def _ok() -> Dict[str, Any]:
    return {'success': True}


def _no(msg: Optional[str] = None) -> Dict[str, Any]:
    return {'success': False,
            'msg': msg or toolkit._('Not authorized to use these comments')}


def _participate(next_auth, context, data_dict):
    user, _subject = _guard(context, data_dict)
    if user is None:
        return _no()
    return next_auth(context, data_dict)


@toolkit.chained_auth_function
def comments_thread_show(next_auth, context, data_dict):
    return _participate(next_auth, context, data_dict)


@toolkit.chained_auth_function
def comments_thread_create(next_auth, context, data_dict):
    return _participate(next_auth, context, data_dict)


@toolkit.chained_auth_function
def comments_comment_create(next_auth, context, data_dict):
    return _participate(next_auth, context, data_dict)


@toolkit.chained_auth_function
def comments_reply_create(next_auth, context, data_dict):
    return _participate(next_auth, context, data_dict)


@toolkit.chained_auth_function
def comments_comment_show(next_auth, context, data_dict):
    """Approved comments to participants; a draft to its author and the
    moderators."""
    user, _subject = _guard(context, data_dict)
    if user is None:
        return _no()
    comment = _comment(data_dict.get('id'))
    if comment is not None and not comment.is_approved() and \
            is_moderator(user, comment):
        return _ok()
    return next_auth(context, data_dict)


@toolkit.chained_auth_function
def comments_comment_approve(next_auth, context, data_dict):
    user, _subject = _guard(context, data_dict)
    if user is None:
        return _no()
    return next_auth(context, data_dict)


@toolkit.chained_auth_function
def comments_comment_update(next_auth, context, data_dict):
    user, _subject = _guard(context, data_dict)
    if user is None:
        return _no()
    return next_auth(context, data_dict)


@toolkit.chained_auth_function
def comments_comment_delete(next_auth, context, data_dict):
    """The author, or a moderator, may delete a comment in any state.
    (Upstream reuses comment_update, so with approved edits off nobody
    could remove an approved comment.)"""
    user, _subject = _guard(context, data_dict)
    if user is None:
        return _no()
    comment = _comment(data_dict.get('id'))
    if comment is None:
        return _no()
    if comment.is_authored_by(user.name) or is_moderator(user, comment):
        return _ok()
    return _no()


@toolkit.chained_auth_function
def comments_thread_delete(next_auth, context, data_dict):
    """Whole threads go only with their dataset (sysadmins bypass auth)."""
    return _no()


def get_auth_functions() -> Dict[str, Any]:
    return {
        'comments_thread_create': comments_thread_create,
        'comments_thread_show': comments_thread_show,
        'comments_thread_delete': comments_thread_delete,
        'comments_comment_create': comments_comment_create,
        'comments_reply_create': comments_reply_create,
        'comments_comment_show': comments_comment_show,
        'comments_comment_approve': comments_comment_approve,
        'comments_comment_delete': comments_comment_delete,
        'comments_comment_update': comments_comment_update,
    }


# -- limits (chained actions) -------------------------------------------------

def recent_count(user_id: str, since: datetime.datetime) -> int:
    Comment = _comment_model()
    return (model.Session.query(Comment)
            .filter(Comment.author_type == 'user',
                    Comment.author_id == user_id,
                    Comment.created_at >= since)
            .count())


def _check_content(content: Any) -> None:
    if content is not None and len(str(content)) > max_length():
        raise toolkit.ValidationError({'content': [toolkit._(
            'A comment can be at most {n} characters long.').format(
                n=max_length())]})


@toolkit.chained_action
def create_comment(next_action, context, data_dict):
    _check_content(data_dict.get('content'))
    user = _user(context)
    if user is not None and not user.sysadmin and \
            not context.get('ignore_auth'):
        since = datetime.datetime.utcnow() - datetime.timedelta(hours=1)
        if recent_count(user.id, since) >= max_per_hour():
            raise toolkit.ValidationError({'content': [toolkit._(
                'You have posted {n} comments in the last hour. Please '
                'wait before posting again.').format(n=max_per_hour())]})
    return next_action(context, data_dict)


@toolkit.chained_action
def update_comment(next_action, context, data_dict):
    _check_content(data_dict.get('content'))
    return next_action(context, data_dict)


def get_actions() -> Dict[str, Any]:
    return {'comments_comment_create': create_comment,
            'comments_comment_update': update_comment}


# -- signals: auto-approval, notification, audit ------------------------------

def is_trusted(user: Optional[model.User]) -> bool:
    """Authors whose comments need no approval."""
    if user is None:
        return False
    if user.sysadmin or policy.member_org_ids(user):
        return True
    threshold = auto_approve_after()
    if threshold <= 0:
        return True
    Comment = _comment_model()
    approved = (model.Session.query(Comment)
                .filter(Comment.author_type == 'user',
                        Comment.author_id == user.id,
                        Comment.state == Comment.State.approved)
                .count())
    return approved >= threshold


def _package_of_thread(thread_id: Optional[str]) -> Optional[model.Package]:
    thread = _thread(thread_id)
    if thread is None or thread.subject_type != SUBJECT_TYPE:
        return None
    return model.Package.get(thread.subject_id)


def _actor_id() -> Optional[str]:
    try:
        user = policy.user_object(toolkit.current_user)
    except Exception:  # no request (jobs, CLI)
        user = None
    return user.id if user is not None else None


def on_created(sender: str, **kwargs: Any) -> None:
    """Approve a trusted author's comment, or tell the organization's
    Administrators that one is waiting."""
    comment_dict = kwargs.get('comment') or {}
    if comment_dict.get('approved'):
        return
    comment = _comment(comment_dict.get('id'))
    if comment is None:
        return
    author = comment.get_author() if comment.author_type == 'user' else None
    if is_trusted(author):
        comment.approve()
        model.Session.commit()
        return
    pkg = _package_of_thread(sender)
    if pkg is None:
        return
    org = model.Group.get(pkg.owner_org) if pkg.owner_org else None
    mail.send_many(
        mail.administrators(pkg.owner_org),
        toolkit._('A comment on "{title}" is waiting for approval').format(
            title=pkg.title or pkg.name),
        'comment_pending.txt',
        {'package': pkg, 'org': org, 'author': author,
         'comment': comment_dict})


def on_approved(sender: str, **kwargs: Any) -> None:
    pkg = _package_of_thread(sender)
    comment = kwargs.get('comment') or {}
    if pkg is None:
        return
    audit.write_audit(_actor_id(), 'comment.approve', 'package', pkg.id,
                      pkg.owner_org, {'comment_id': comment.get('id'),
                                      'author_id': comment.get('author_id')})


def on_deleted(sender: str, **kwargs: Any) -> None:
    pkg = _package_of_thread(sender)
    comment = kwargs.get('comment') or {}
    if pkg is None:
        return
    actor = _actor_id()
    audit.write_audit(actor, 'comment.delete', 'package', pkg.id,
                      pkg.owner_org, {
                          'comment_id': comment.get('id'),
                          'author_id': comment.get('author_id'),
                          'state': comment.get('state'),
                          'by_author': bool(actor and actor ==
                                            comment.get('author_id'))})


def _safely(handler):
    """A notification or audit failure must not fail the comment."""
    def run(sender, **kwargs):
        try:
            handler(sender, **kwargs)
        except Exception:
            log.exception('rewi_access comments: %s failed',
                          handler.__name__)
            model.Session.rollback()
    run.__name__ = handler.__name__
    return run


#: Module-level, because blinker holds receivers by weak reference.
_ON_CREATED = _safely(on_created)
_ON_APPROVED = _safely(on_approved)
_ON_DELETED = _safely(on_deleted)


def get_subscriptions() -> Dict[Any, Any]:
    from ckanext.comments import signals
    return {
        signals.created: [_ON_CREATED],
        signals.approved: [_ON_APPROVED],
        signals.deleted: [_ON_DELETED],
    }


# -- templates ----------------------------------------------------------------

def rewi_comments_enabled(pkg: Optional[Dict[str, Any]]) -> bool:
    """Whether the page shows a discussion for ``pkg`` at all (signed-out
    visitors get a sign-in prompt instead of the thread)."""
    from ckan.plugins import plugin_loaded
    if not plugin_loaded('comments') or not pkg:
        return False
    return (pkg.get('type') or 'dataset') in package_types() and \
        pkg.get('state', 'active') == 'active'


def rewi_comments_readable(pkg: Optional[Dict[str, Any]]) -> bool:
    """Whether the current user may read ``pkg``'s discussion."""
    if not rewi_comments_enabled(pkg):
        return False
    user = policy.user_object(toolkit.current_user)
    return can_read(user, model.Package.get(pkg.get('id')))


def get_helpers() -> Dict[str, Any]:
    return {'rewi_comments_enabled': rewi_comments_enabled,
            'rewi_comments_readable': rewi_comments_readable}
