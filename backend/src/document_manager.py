# src/document_manager.py
from models import db, Document, DocumentEditAccess, DocumentReadAccess, FileContent, User
from typing import Optional, Union
from utils import delta_to_html, delta_to_string

class DocumentManager:
    @staticmethod
    def get_access_rights(user_id, document_id) -> Optional[str]:
        """Returns 'owner', 'edit', 'read' or None, as currently stored in the database."""
        document = db.session.get(Document, str(document_id)) if document_id else None
        if not document:
            return None
        if int(document.user_id) == int(user_id):
            return 'owner'
        if DocumentEditAccess.query.filter_by(document_id=document.id, user_id=int(user_id)).first():
            return 'edit'
        if DocumentReadAccess.query.filter_by(document_id=document.id, user_id=int(user_id)).first():
            return 'read'
        return None

    @staticmethod
    def filter_accessible_content(user_id, selection) -> list:
        """Keeps only the selected files and documents this user may read."""
        accessible = []
        for item in selection or []:
            if not isinstance(item, dict) or 'file_id' not in item:
                continue
            if item.get('content_type') == 'file_content':
                allowed = isinstance(item['file_id'], int) and FileContent.query.filter_by(
                    id=item['file_id'], user_id=int(user_id)).first() is not None
            elif item.get('content_type') == 'document':
                allowed = DocumentManager.get_access_rights(user_id, item['file_id']) is not None
            else:
                allowed = False
            if allowed:
                accessible.append(item)
        return accessible

    @staticmethod
    def create_document(user_id: str, document_id: str) -> Document:
        
        document = Document.query.filter_by(id=document_id).first()
        if document:
            raise ValueError(f"Document with ID {document_id} already exists")
        
            
        user = User.query.filter_by(id=user_id).first()
                
        document = Document(id=document_id, user=user, content={"ops": [{"insert": "\n"}]})
        db.session.add(document)
        db.session.commit()
        return document
    
    @staticmethod
    def apply_delta(document_id: str, delta: dict) -> dict:
        document = Document.query.get(document_id)
        if not document:
            raise ValueError("Document not found")
            
        updated_content = document.apply_delta(delta)
        db.session.commit()
        return updated_content
    
    @staticmethod
    def get_document_content(document: Union[str, Document], as_string=False) -> dict:
        if isinstance(document, str):
            document_id = document
            document: Document = Document.query.get(document_id)
        
        if not document:
            raise ValueError("Document not found")
        
        return document.get_current_delta()

    @staticmethod
    def get_document_text(document: Union[str, Document]) -> str:
        content = DocumentManager.get_document_content(document)
        return delta_to_string(content)
        
    @staticmethod
    def get_document_html(document: Union[str, Document]) -> str:
        content = DocumentManager.get_document_content(document)
        return delta_to_html(content)
    
    
