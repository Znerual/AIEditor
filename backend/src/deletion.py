"""Deleting users, documents and files together with everything that refers to them.

The foreign keys have no ON DELETE rules, so the dependent rows are removed here,
children first. Nothing is committed: the caller commits, so that each deletion is
one transaction.
"""
import logging

from models import (db, DialogHistory, Document, DocumentEditAccess, DocumentReadAccess, FileContent,
                    FileEmbedding, SequenceEmbedding, Thumbnail, User)

logger = logging.getLogger('eddy_logger')


def _delete(model, *criteria):
    db.session.query(model).filter(*criteria).delete(synchronize_session=False)


def _delete_embeddings(criterion):
    ids = db.session.query(FileEmbedding.id).filter(criterion)
    _delete(SequenceEmbedding, SequenceEmbedding.file_id.in_(ids.scalar_subquery()))
    _delete(FileEmbedding, criterion)


def delete_file_content(content_id):
    _delete_embeddings(FileEmbedding.content_id == content_id)
    _delete(FileContent, FileContent.id == content_id)


def delete_document(document_id):
    for model in (DocumentReadAccess, DocumentEditAccess, DialogHistory, Thumbnail):
        _delete(model, model.document_id == document_id)
    _delete_embeddings(FileEmbedding.document_id == document_id)
    _delete(Document, Document.id == document_id)


def _heir(document_id):
    """The collaborator who takes over a document: the first editor, otherwise the first reader."""
    for model in (DocumentEditAccess, DocumentReadAccess):
        entry = model.query.filter_by(document_id=document_id).order_by(model.id).first()
        if entry:
            return entry.user_id
    return None


def delete_user(user_id):
    """Deletes an account and its data. Documents shared with others are kept for them."""
    for model in (DocumentReadAccess, DocumentEditAccess, DialogHistory):
        _delete(model, model.user_id == user_id)

    for document in Document.query.filter_by(user_id=user_id).all():
        heir = _heir(document.id)
        if heir is None:
            logger.info(f"Deleting document: {document.id} owned by user: {user_id}")
            delete_document(document.id)
        else:
            logger.info(f"Passing document: {document.id} from user: {user_id} to user: {heir}")
            document.user_id = heir
            for model in (DocumentReadAccess, DocumentEditAccess):
                _delete(model, model.document_id == document.id, model.user_id == heir)

    for (content_id,) in db.session.query(FileContent.id).filter_by(user_id=user_id).all():
        delete_file_content(content_id)

    db.session.flush()
    _delete(User, User.id == user_id)
