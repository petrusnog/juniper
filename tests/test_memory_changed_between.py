"""``MongoVectorStore.list_changed_between``: o que mudou num intervalo, sem os vetores."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import mongomock
import pytest

from brain.memory.mongo import MongoConnection, MongoVectorStore
from brain.memory.vector import Memory, memory_from_doc, memory_to_doc
from tests.test_extraction import MODEL, FakeEmbedder

T = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
IN = T + timedelta(minutes=1)


@pytest.fixture
def store() -> MongoVectorStore:
    connection = MongoConnection()
    connection._client = mongomock.MongoClient(tz_aware=True)  # type: ignore[assignment]
    return MongoVectorStore(connection, embedding_model=MODEL)


def memory(text: str, **kw: object) -> Memory:
    return Memory(
        text=text,
        type="fact",
        embedding=FakeEmbedder().embed(text),
        embedding_model=MODEL,
        **kw,  # type: ignore[arg-type]
    )


def test_only_what_was_created_or_refined_in_the_interval_comes_back(
    store: MongoVectorStore,
) -> None:
    store.add(old := memory("Fato de ontem.", created_at=T - timedelta(days=1)))
    store.add(fresh := memory("Fato desta noite.", created_at=IN))
    store.add(memory("Fato de amanhã.", created_at=T + timedelta(days=1)))
    raw = memory("Bruta de antes.", created_at=T - timedelta(days=2))
    store.add(raw)
    store.add(
        refined := memory(
            "Bruta de antes, refinada.",
            created_at=T - timedelta(days=2),  # an old memory refined tonight
            status_reflexao="refinada",
            refinada_de=raw.id,
            refinada_em=IN,
            contexto="contexto",
        )
    )
    found = store.list_changed_between(T, T + timedelta(minutes=5))
    ids = {m.id for m in found}
    assert fresh.id in ids and refined.id in ids  # created tonight / refined tonight
    assert raw.id in ids  # the raw one the refined came from, to show "before"
    assert old.id not in ids and len(ids) == 3
    got = next(m for m in found if m.id == refined.id)
    assert got.refinada_de == raw.id and got.contexto == "contexto"


def test_the_vectors_stay_in_the_database(store: MongoVectorStore) -> None:
    store.add(memory("Fato desta noite.", created_at=IN))
    (found,) = store.list_changed_between(T, T + timedelta(minutes=5))
    assert found.embedding == []  # and nothing else is lost
    assert found.text == "Fato desta noite." and found.embedding_model == MODEL


def test_a_damaged_document_does_not_hide_the_good_ones(store: MongoVectorStore) -> None:
    store.add(memory("Fato bom.", created_at=IN))
    bad = memory_to_doc(memory("Fato estragado.", created_at=IN))
    del bad["text"]
    store._memories().insert_one(bad)
    assert [m.text for m in store.list_changed_between(T, T + timedelta(minutes=5))] == [
        "Fato bom."
    ]


def test_a_memory_read_with_its_vector_is_still_validated() -> None:
    doc = memory_to_doc(memory("Fato.", created_at=IN))
    assert memory_from_doc(doc).embedding  # the usual path: vector kept and checked
    doc["embedding"] = []
    with pytest.raises(Exception, match="vetor|embedding|Vetor"):
        memory_from_doc(doc)  # a stored memory with no vector is damaged
    assert memory_from_doc(doc, vector=False).embedding == []  # only a listing may skip it
