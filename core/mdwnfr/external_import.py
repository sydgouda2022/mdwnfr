"""Bounded, local conversions. No files are extracted to the filesystem."""
from base64 import b64decode, b64encode
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
from .document import image, word, assert_document


def word_xml(data):
    if not isinstance(data, str) or len(data) > 14_000_000:
        raise ValueError("DOCX exceeds 10 MiB")
    with ZipFile(BytesIO(b64decode(data, validate=True))) as archive:
        entries = archive.infolist()
        matches = [f for f in entries if f.filename == "word/document.xml"]
        if len(entries) > 2048 or len(matches) != 1:
            raise ValueError("Expected one Word document")
        entry = matches[0]
        limit = 8 * 1024 * 1024
        if (entry.file_size > limit or entry.flag_bits & 1
                or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
            raise ValueError("Unsupported, protected or oversized Word document")
        with archive.open(entry) as stream:
            text = stream.read(limit + 1)
        if len(text) > limit:
            raise ValueError("Word content exceeds 8 MiB")
        xml = text.decode("utf-8-sig")
        if "<!DOCTYPE" in xml or "<!ENTITY" in xml:
            raise ValueError("XML declarations with entities are not supported")
        return xml


def convert(document, request):
    if request["kind"] == "pdf":
        pages = request["pages"]
        if not 1 <= len(pages) <= 24 or sum(len(p["url"]) for p in pages) > 32_000_000:
            raise ValueError("PDF exceeds the page or image limit")
        mask = b64encode(bytes([255]) * 8192).decode()
        for index, page in enumerate(pages, 1):
            w, h = page["width"], page["height"]
            item = image(page["url"], w, h, min(190, 235*w/h), f"Page {index}", mask)
            item.update(flip="normal", fixed_size=True)
            document["items"].append(item)
    elif request["kind"] == "docx":
        words = request["words"]
        if not 1 <= len(words) <= 10000 or sum(map(len, words)) > 50000:
            raise ValueError("Word import accepts up to 10,000 words and 50,000 signs")
        document["items"] = [word(list(value)) for value in words]
    else:
        raise ValueError("Unknown format")
    assert_document(document)
    return document
