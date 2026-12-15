import re
from collections import Counter
from pathlib import Path

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

CHUNK = 1200
OVERLAP = 150


def words(text: str) -> Counter:
    return Counter(re.findall(r"[a-z0-9-]{3,}", text.lower()))


def chunks(text: str):
    step = CHUNK - OVERLAP
    for start in range(0, max(len(text), 1), step):
        piece = text[start : start + CHUNK].strip()
        if piece:
            yield piece


class PartnerDocs(BaseRetriever):
    """Plain word search over what partners uploaded in the portal: <partner>/<file>.txt"""

    docs: list[Document]
    k: int = 5

    @classmethod
    def from_folder(cls, folder: Path) -> "PartnerDocs":
        docs = []
        for path in sorted(folder.glob("*/*.txt")):
            for piece in chunks(path.read_text(encoding="utf-8", errors="replace")):
                docs.append(Document(page_content=piece, metadata={"partner": path.parent.name, "file": path.name}))
        return cls(docs=docs)

    def _get_relevant_documents(self, query: str, *, run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        wanted = words(query)

        def score(doc: Document) -> int:
            return (words(f"{doc.metadata['partner']} {doc.page_content}") & wanted).total()

        return [d for d in sorted(self.docs, key=score, reverse=True)[: self.k] if score(d)]
