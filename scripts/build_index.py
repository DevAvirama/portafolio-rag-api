"""Indexador offline: extrae metadatos YAML, divide por secciones con tope de tamaño y genera data/index.json."""

import json
import os
import re
from pathlib import Path

from google import genai
from google.genai import types

CORPUS_DIR = Path("corpus")
OUTPUT_PATH = Path("data/index.json")
EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIM = 768
MAX_SECTION_CHARS = 1800


def parse_frontmatter(text: str) -> tuple[dict[str, object], str]:
    """Extrae metadatos clave del frontmatter YAML (title, role, summary, liveUrl, stack) y devuelve el cuerpo limpio."""
    meta: dict[str, object] = {}
    fm_match = re.match(r"^---\n(.*?)\n---\n", text, flags=re.DOTALL)
    if fm_match:
        fm_raw = fm_match.group(1)
        for key in ("title", "role", "summary", "date", "liveUrl"):
            m = re.search(rf'^{key}:\s*"?(.+?)"?\s*$', fm_raw, flags=re.MULTILINE)
            if m:
                meta[key] = m.group(1).strip().strip('"')

        stack_match = re.search(
            r"^stack:\s*\n((?:\s*-\s*.+\n?)+)", fm_raw, flags=re.MULTILINE
        )
        if stack_match:
            items = [
                re.sub(r'^\s*-\s*"?(.+?)"?\s*$', r"\1", line).strip().strip('"')
                for line in stack_match.group(1).splitlines()
                if line.strip().startswith("-")
            ]
            if items:
                meta["stack"] = items

        text = text[fm_match.end() :]

    if "title" not in meta:
        h1_match = re.search(r"^#\s+(.+)$", text, flags=re.MULTILINE)
        meta["title"] = h1_match.group(1).strip() if h1_match else "Documento"

    text = re.sub(r"```mermaid.*?```", "", text, flags=re.DOTALL)
    return meta, text.strip()


def split_large_content(content: str, max_chars: int = MAX_SECTION_CHARS) -> list[str]:
    """Subdivide bloques largos por párrafos o viñetas sin superar max_chars."""
    if len(content) <= max_chars:
        return [content]

    blocks = [b.strip() for b in re.split(r"\n\n+|\n(?=- )", content) if b.strip()]
    parts: list[str] = []
    current: list[str] = []
    current_len = 0

    for block in blocks:
        sep_len = 2 if current else 0
        if current and current_len + sep_len + len(block) > max_chars:
            parts.append("\n\n".join(current))
            current = [block]
            current_len = len(block)
        else:
            current.append(block)
            current_len += sep_len + len(block)

    if current:
        parts.append("\n\n".join(current))
    return parts


def chunk_by_sections(path: Path) -> list[dict]:
    """Genera chunk de ficha técnica (si hay frontmatter rico) y chunks por secciones ## acotadas."""
    raw = path.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(raw)
    doc_title = str(meta["title"])
    chunks: list[dict] = []

    # Chunk 0: ficha técnica a partir del frontmatter (recupera rol, resumen y stack completo)
    meta_lines: list[str] = []
    if meta.get("role"):
        meta_lines.append(f"Rol de Santiago: {meta['role']}")
    if meta.get("summary"):
        meta_lines.append(f"Resumen: {meta['summary']}")
    if meta.get("liveUrl"):
        meta_lines.append(f"URL en producción: {meta['liveUrl']}")
    if meta.get("stack"):
        stack_str = ", ".join(meta["stack"])  # type: ignore[arg-type]
        meta_lines.append(f"Stack tecnológico: {stack_str}")

    if meta_lines:
        meta_body = "\n".join(meta_lines)
        chunks.append(
            {
                "id": f"{path.stem}__meta",
                "source": path.name,
                "doc_title": doc_title,
                "section": "Ficha Técnica y Rol",
                "text": f"[{doc_title} > Ficha Técnica y Rol]\n{meta_body}",
            }
        )

    parts = re.split(r"(?m)^##\s+", body)
    sec_counter = 0

    for i, part in enumerate(parts):
        part = part.strip()
        if not part or (i == 0 and part.startswith("# ") and "\n" not in part):
            continue

        if i == 0:
            section_title = "Introducción"
            content = re.sub(r"^#\s+.+\n?", "", part).strip()
        else:
            lines = part.splitlines()
            section_title = lines[0].strip()
            content = "\n".join(lines[1:]).strip()

        if len(content) < 40:
            continue

        subparts = split_large_content(content)
        for sub_idx, subpart in enumerate(subparts, start=1):
            sec_counter += 1
            sec_label = (
                f"{section_title} (parte {sub_idx})"
                if len(subparts) > 1
                else section_title
            )
            chunks.append(
                {
                    "id": f"{path.stem}__sec_{sec_counter}",
                    "source": path.name,
                    "doc_title": doc_title,
                    "section": sec_label,
                    "text": f"[{doc_title} > {sec_label}]\n{subpart}",
                }
            )
    return chunks


def main() -> None:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("Falta la variable de entorno GEMINI_API_KEY.")

    files = sorted(CORPUS_DIR.glob("*.md"))
    if not files:
        raise SystemExit("No se encontraron archivos .md en corpus/.")

    all_chunks: list[dict] = []
    for file in files:
        file_chunks = chunk_by_sections(file)
        max_len = max((len(c["text"]) for c in file_chunks), default=0)
        print(f"  {file.name}: {len(file_chunks)} chunks (máx {max_len} chars)")
        all_chunks.extend(file_chunks)

    client = genai.Client(api_key=api_key)
    texts = [c["text"] for c in all_chunks]
    print(
        f"Generando embeddings ({EMBEDDING_MODEL}, dim={EMBEDDING_DIM}) para {len(texts)} chunks..."
    )

    response = client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=texts,
        config=types.EmbedContentConfig(
            task_type="RETRIEVAL_DOCUMENT",
            output_dimensionality=EMBEDDING_DIM,
        ),
    )

    for chunk, emb in zip(all_chunks, response.embeddings, strict=True):
        chunk["embedding"] = emb.values

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "embedding_model": EMBEDDING_MODEL,
        "embedding_dim": EMBEDDING_DIM,
        "chunks": all_chunks,
    }
    OUTPUT_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    size_kb = OUTPUT_PATH.stat().st_size / 1024
    print(f"Listo: {OUTPUT_PATH} ({len(all_chunks)} chunks, {size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
