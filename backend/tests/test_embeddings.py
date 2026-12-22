import pytest

WORDS = ("cat", "car", "tree")


@pytest.fixture
def embeddings(app, monkeypatch):
    """Replaces the embedding service: one dimension per known word."""
    import embedding_manager
    calls = []

    def embed_content(model, content, task_type, output_dimensionality):
        calls.append((task_type, content))
        vector = [0.01] * output_dimensionality
        for i, word in enumerate(WORDS):
            vector[i] += content.lower().count(word)
        return {"embedding": vector}

    monkeypatch.setattr(embedding_manager.genai, "embed_content", embed_content)
    return calls


def search(client, user, term):
    response = client.get("/api/user/search_documents", query_string={"search_term": term}, headers=user.headers)
    assert response.status_code == 200
    return [document["id"] for document in response.get_json()]


def test_search_returns_the_best_match_first(client, make_user, make_document, embeddings):
    user, other = make_user("a@example.org"), make_user("b@example.org")
    car = make_document(user, "The car is red.\n")
    cat = make_document(user, "The cat sleeps.\n")
    make_document(user, "")
    make_document(other, "A secret cat.\n")
    assert search(client, user, "cat") == [cat, car]
    assert search(client, user, "car") == [car, cat]
    assert ("retrieval_query", "cat") in embeddings


def test_changed_document_is_embedded_again_under_the_same_id(app, make_user, make_document, embeddings):
    from embedding_manager import EmbeddingManager
    from models import Document, SequenceEmbedding, db
    document_id = make_document(make_user("a@example.org"), "The cat sleeps.\n")
    with app.app_context():
        document = db.session.get(Document, document_id)
        first = EmbeddingManager.get_embeddings(document)
        assert EmbeddingManager.get_embeddings(document) == first
        assert len(embeddings) == 1
        document.content = {"ops": [{"insert": "The car is red.\n"}]}
        document.embedding_valid = False
        assert EmbeddingManager.get_embeddings(document) == first
        assert [row.sequence_text for row in SequenceEmbedding.query.all()] == ["The car is red."]


def test_equal_documents_keep_their_own_sequences(app, make_user, make_document, embeddings):
    from embedding_manager import EmbeddingManager
    from models import Document, db
    user = make_user("a@example.org")
    ids = [make_document(user, "The cat sleeps.\n") for _ in range(2)]
    with app.app_context():
        documents = [db.session.get(Document, document_id) for document_id in ids]
        assert len({EmbeddingManager.get_embeddings(document) for document in documents}) == 2
        assert [len(document.file_embedding.sequences) for document in documents] == [1, 1]
        assert len(embeddings) == 1
