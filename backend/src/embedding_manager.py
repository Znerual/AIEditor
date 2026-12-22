# src/embedding_manager.py
import hashlib
import re
import google.generativeai as genai
import numpy as np
from models import Document, db, FileEmbedding, SequenceEmbedding, FileContent
from concurrent.futures import ThreadPoolExecutor
from typing import Iterable, List, Optional, Tuple, Union
from config import Config
from utils import delta_to_string
import logging

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

EMBEDDING_MODEL = "models/gemini-embedding-001"
EMBEDDING_DIMENSIONS = 768  # size of the vector column in models.SequenceEmbedding


class EmbeddingManager:       

    @staticmethod
    def _split_text(text: str, max_tokens: int = 2048, ideal_tokens: int = 512) -> List[str]:
        """
        Split text into smaller segments suitable for embedding while preserving sentence structure.
        
        Args:
            text (str): Input text to be split
            max_tokens (int): Maximum number of tokens per sequence (hard limit)
            ideal_tokens (int): Target number of tokens per sequence (soft limit)
                The function will try to create sequences close to this length
                while respecting sentence boundaries
        
        Returns:
            List[str]: List of text sequences
        
        Note:
            - Uses character count as a proxy for token count (avg 4 chars per token)
            - ideal_tokens should be less than max_tokens
            - Sequences may be shorter or longer than ideal_tokens, but never exceed max_tokens
        """
        if ideal_tokens > max_tokens:
            raise ValueError("ideal_tokens must be less than or equal to max_tokens")
        
        # Approximate character limits based on token counts
        # Using 4 characters per token as a conservative estimate
        max_chars = max_tokens * 4
        ideal_chars = ideal_tokens * 4
        
        # Split text into paragraphs first
        paragraphs = [p.strip() for p in text.split('\n') if p.strip()]
        
        # Regular expression for splitting into sentences
        # This handles common sentence endings while avoiding common abbreviations
        sentence_pattern = r'(?<!\w\.\w.)(?<![A-Z][a-z]\.)(?<=\.|\?|\!)\s'
        
        sequences = []
        current_sequence = []
        current_length = 0
        
        for paragraph in paragraphs:
            # Split paragraph into sentences
            sentences = [s.strip() for s in re.split(sentence_pattern, paragraph) if s.strip()]
            
            for sentence in sentences:
                sentence_length = len(sentence)
                
                # If a single sentence exceeds max length, split it by punctuation
                if sentence_length > max_chars:
                    if current_sequence:
                        sequences.append(' '.join(current_sequence))
                        current_sequence = []
                        current_length = 0
                    
                    # Split long sentence by other punctuation marks
                    subparts = re.split(r'[,;:](?=\s)', sentence)
                    
                    current_subpart = []
                    current_subpart_length = 0
                    
                    for subpart in subparts:
                        if current_subpart_length + len(subpart) > max_chars:
                            if current_subpart:
                                sequences.append(' '.join(current_subpart))
                                current_subpart = []
                                current_subpart_length = 0
                        
                        current_subpart.append(subpart)
                        current_subpart_length += len(subpart) + 1
                    
                    if current_subpart:
                        sequences.append(' '.join(current_subpart))
                    
                else:
                    # Check if adding this sentence would exceed the ideal length
                    new_length = current_length + sentence_length + 1
                    
                    # Start a new sequence if:
                    # 1. Current sequence is already near ideal length (within 90%)
                    # 2. Adding new sentence would go significantly over ideal length
                    # 3. Adding new sentence would exceed max length
                    if (current_length >= ideal_chars * 0.9 or 
                        new_length > ideal_chars * 1.1 or 
                        new_length > max_chars):
                        
                        if current_sequence:
                            sequences.append(' '.join(current_sequence))
                            current_sequence = []
                            current_length = 0
                    
                    # Add sentence to current sequence
                    current_sequence.append(sentence)
                    current_length = new_length
        
        # Add any remaining text
        if current_sequence:
            sequences.append(' '.join(current_sequence))
        
        return sequences

    @staticmethod
    def _get_single_embedding(sequence: str, task_type: str = "retrieval_document") -> List[float]:
        """Generate the embedding of a single sequence. Use the task type "retrieval_query" for search texts."""
        if Config.DEBUG:
            # Random vectors keep development without a key possible, search results are meaningless then
            return np.random.rand(EMBEDDING_DIMENSIONS).tolist()

        embedding = genai.embed_content(
            model=EMBEDDING_MODEL,
            content=sequence,
            task_type=task_type,
            output_dimensionality=EMBEDDING_DIMENSIONS,
        )
        return embedding["embedding"]

    @staticmethod
    def _calculate_hash(text_content: str) -> str:
        """Generate sha-256 hash"""
        if isinstance(text_content, str):
            return hashlib.sha256(text_content.encode()).hexdigest()
        else:
            return hashlib.sha256(text_content).hexdigest()

    @staticmethod
    def _embed_sequences(text: str) -> List[SequenceEmbedding]:
        """Split a text and return one new, unsaved row per distinct sequence. Known vectors are reused."""
        sequences = {EmbeddingManager._calculate_hash(sequence): sequence
                     for sequence in EmbeddingManager._split_text(text)}
        vectors = {}
        for sequence_hash in sequences:
            existing_sequence = SequenceEmbedding.query.filter_by(sequence_hash=sequence_hash).first()
            if existing_sequence:
                vectors[sequence_hash] = existing_sequence.embedding

        missing = [sequence_hash for sequence_hash in sequences if sequence_hash not in vectors]
        logging.info(f"Generating embeddings for {len(missing)} of {len(sequences)} sequences")
        if missing:
            with ThreadPoolExecutor() as executor:
                vectors.update(zip(missing, executor.map(
                    EmbeddingManager._get_single_embedding, [sequences[sequence_hash] for sequence_hash in missing])))

        return [SequenceEmbedding(sequence_hash=sequence_hash, sequence_text=sequence, embedding=vectors[sequence_hash])
                for sequence_hash, sequence in sequences.items()]

    @staticmethod
    def _get_file_content_embeddings(file_content : FileContent) -> int:
        """Get the id of the embedding for a file, which is created if necessary."""
        file_embedding = file_content.file_embeddings.first()
        if file_embedding:
            return file_embedding.id

        if not file_content.text_content:
            logging.error(f"No text content found for file content: {file_content.id}")
            raise ValueError("No text content to create embeddings")

        sequences = EmbeddingManager._embed_sequences(file_content.text_content)
        file_embedding = FileEmbedding(content=file_content, sequences=sequences)
        db.session.add(file_embedding)
        db.session.commit()
        return file_embedding.id

    @staticmethod
    def _get_document_embeddings(document : Document) -> int:
        """Get the id of the embedding for a document, which is created or updated if necessary."""
        if document.file_embedding and document.embedding_valid:
            return document.file_embedding.id

        document_content_string = delta_to_string(document.get_current_delta())
        if not document_content_string or not document_content_string.strip():
            raise ValueError("No content to create embeddings")

        sequences = EmbeddingManager._embed_sequences(document_content_string)
        # The row is kept when the text changes, because running sessions remember its id
        if not document.file_embedding:
            document.file_embedding = FileEmbedding()
        document.file_embedding.sequences = sequences
        document.embedding_valid = True
        db.session.commit()
        return document.file_embedding.id

    @staticmethod
    def get_embeddings(file: Union[FileContent, Document]) -> int:
        if isinstance(file, FileContent):
            return EmbeddingManager._get_file_content_embeddings(file)
        elif isinstance(file, Document):
            return EmbeddingManager._get_document_embeddings(file) 
        else:
            raise ValueError(f"get_embeddings expects either a Document or a FileContent object")
        

    @staticmethod
    def _find_similar_sequences(text: str, embedding_ids: Iterable[int], limit: int = 5):
        """
        Finds sequences similar to the given text using vector similarity search.
        Only searches within the provided FileEmbedding selection.
        
        Args:
            text: The query text to find similar files for
            embedding_ids: Ids of the FileEmbedding objects to search within
            limit: Maximum number of results to return
        
        Returns:
            List of SequenceEmbedding objects ordered by similarity
        """
        logging.info(f"Finding similar sequences (limit: {limit})")
        try:
            if not embedding_ids:
                logging.warning("No embeddings provided for similarity search")
                return []

            query_embedding = EmbeddingManager._get_single_embedding(text, task_type="retrieval_query")
            
            similar_sequences = (
                SequenceEmbedding.query
                .options(db.joinedload(SequenceEmbedding.file))
                .filter(SequenceEmbedding.file_id.in_(embedding_ids))
                .order_by(SequenceEmbedding.embedding.cosine_distance(query_embedding))
                .limit(limit)
                .all()
            )
            
            logging.info(f"Found {len(similar_sequences)} similar sequences")
            return similar_sequences
            
        except Exception as e:
            logging.error(f"Error finding similar files: {e}")
            return []
        
    @staticmethod
    def find_similar_sequences(text: str, embedding_ids: Iterable[int], limit: int = 5):
        similar_sequences = EmbeddingManager._find_similar_sequences(text, embedding_ids, limit)
        return [sequence.sequence_text for sequence in similar_sequences]
    
    @staticmethod
    def find_similar_files(text: str, embedding_ids: Iterable[int], limit: int = 5):
        """Returns the ids of the FileEmbeddings most similar to the text, best match first."""
        logging.info(f"Finding similar files (limit: {limit})")
        
        similar_sequences = EmbeddingManager._find_similar_sequences(text, embedding_ids, limit)

        results = []
        seen_file_ids = set()
        for sequence in similar_sequences:
            if sequence.file_id not in seen_file_ids:
                results.append(sequence.file_id)
                seen_file_ids.add(sequence.file_id)
                if len(results) >= limit:
                    break
        
        logging.info(f"Found {len(results)} similar files")
        return results
   