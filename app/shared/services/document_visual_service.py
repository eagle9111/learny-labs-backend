"""Document pages are rendered as images and interpreted exclusively by Qwen Vision."""
import asyncio
import logging
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from app.shared.services.gemini_vision_service import vision_service

logger = logging.getLogger(__name__)
VISION_ERROR_MARKER = "[VISION_UNAVAILABLE]"


def render_pages(data: bytes, filename: str, start: int, end: int) -> tuple[list[tuple[int, bytes, str]], int]:
    """Render the requested physical pages without extracting or reordering text."""
    suffix = PurePosixPath(urlsplit(filename).path).suffix.lower()
    if suffix == '.pdf':
        import pymupdf
        with pymupdf.open(stream=data, filetype='pdf') as pdf:
            total = len(pdf)
            if start < 1 or start > total:
                raise ValueError(f'Requested page {start}; document contains {total} pages.')
            pages = [(p + 1, pdf[p].get_pixmap(dpi=160).tobytes('png'), 'image/png')
                     for p in range(start - 1, min(end, total, start + 7))]
            return pages, total
    if suffix in {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'}:
        if start != 1:
            raise ValueError('Image documents contain one page.')
        # Normalize actual pixels, including SVG, rather than relabeling unsupported MIME types.
        import pymupdf
        if suffix == '.svg':
            source = pymupdf.open(stream=data, filetype='svg')
            try:
                with pymupdf.open('pdf', source.convert_to_pdf()) as pdf:
                    return [(1, pdf[0].get_pixmap(dpi=160).tobytes('png'), 'image/png')], 1
            finally:
                source.close()
        from PIL import Image
        import io
        with Image.open(io.BytesIO(data)) as image:
            output = io.BytesIO()
            image.convert('RGB').save(output, format='PNG')
            return [(1, output.getvalue(), 'image/png')], 1
    raise ValueError('Visual reading supports PDF and image uploads. Export this document as PDF to read it visually.')


async def analyze_pages(data: bytes, filename: str, start: int, end: int) -> tuple[str, int]:
    pages, total = await asyncio.to_thread(render_pages, data, filename, start, end)
    semaphore = asyncio.Semaphore(2)

    async def analyze_page(page: tuple[int, bytes, str]) -> str:
        number, image, mime = page
        async with semaphore:
            description = await vision_service.describe_image(image, filename=f'{filename} — page {number}', mime_type=mime)
        if not description.strip():
            raise RuntimeError(f'{VISION_ERROR_MARKER} Qwen could not analyze page {number}. Do not guess its contents.')
        return f'--- PAGE {number} of {total} ---\n{description.strip()}'

    blocks = await asyncio.gather(*(analyze_page(page) for page in pages))
    return '\n\n'.join(blocks), total
