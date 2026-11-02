"""PDF extraction and bounded rendering, entirely on the Mac."""
from pathlib import Path
import pymupdf
import threading

_LOCK = threading.Lock()

MAX_BYTES = 50 * 1024 * 1024
MAX_PAGES = 300


def inspect(data: bytes) -> int:
    with _LOCK, pymupdf.open(stream=data, filetype='pdf') as doc:
        if doc.needs_pass:
            raise ValueError('El PDF tiene contraseña. Importa una copia sin contraseña.')
        if not 1 <= len(doc) <= MAX_PAGES:
            raise ValueError(f'Importa un PDF de entre 1 y {MAX_PAGES} páginas.')
        return len(doc)


def extract(source: Path, number: int, destination: Path) -> str:
    with _LOCK, pymupdf.open(source) as doc:
        page = doc[number]
        # Cap the longest dimension to avoid huge images from oversized PDF pages.
        scale = min(200 / 72, 2800 / max(page.rect.width, page.rect.height))
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False, colorspace=pymupdf.csRGB)
        pixmap.save(destination)
        return page.get_text('text', sort=True).strip()
