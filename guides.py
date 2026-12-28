"""Guides: PDFs and links for the team, shown on the Guides page.

Everything lives in the data folder, never in this public repository:

    guides/index.json     the list: id, title, section, and url for a link
    guides/<id>.pdf       a saved PDF
    guides/<id>.json      its text, page by page, so search can look inside it
    guides/removed/       PDFs taken off the list (nothing is erased)

Guides can also come from folders on this computer: see guides_folder.py. Those
are never copied or changed here; only their text is kept, in
guides/folder-text/, for search.

Anyone on the network can read guides; changing them needs the PIN, if one is set.
"""
import json
import os
import re
import tempfile
import threading
from urllib.parse import urlparse

import guides_folder
import pin

_ROOT = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.join(os.environ.get("AVCONTROL_DATA_DIR") or _ROOT, "guides")
MAX_PDF = 100 * 1024 * 1024
MAX_TEXT = 8 * 1024 * 1024
MAX_ITEMS = 500
_ID = re.compile(r"^[a-z0-9]{8,32}$")
_FILE = re.compile(r"^/(?:api/)?guides/([a-z0-9]{8,32})\.(pdf|json)$")
_lock = threading.Lock()


def _path(name):
    return os.path.join(FOLDER, name)


def _load(name, empty):
    try:
        with open(_path(name), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, type(empty)) else empty
    except (OSError, ValueError):
        return empty


def _write(name, chunks):
    write_file(FOLDER, name, chunks)


def write_file(folder, name, chunks):
    """All of it or none of it, even if the power goes out halfway."""
    os.makedirs(folder, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".guide-", dir=folder)
    try:
        with os.fdopen(fd, "wb") as handle:
            for chunk in chunks:
                handle.write(chunk)
        os.replace(temporary, os.path.join(folder, name))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _clean(items):
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise ValueError("That list of guides can't be saved.")
    result, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("That list of guides can't be saved.")
        identifier, title, section, url = (str(item.get(key) or "").strip() for key in ("id", "title", "section", "url"))
        if not _ID.match(identifier) or identifier.startswith(guides_folder.PREFIX) or identifier in seen:
            raise ValueError("That list of guides can't be saved.")
        if not 0 < len(title) <= 120:
            raise ValueError("Every guide needs a title of up to 120 characters.")
        if not 0 < len(section) <= 60:
            raise ValueError("Every guide needs a section.")
        if url and (len(url) > 2000 or urlparse(url).scheme not in ("http", "https") or not urlparse(url).netloc):
            raise ValueError(f"The link for {title} isn't a web address.")
        seen.add(identifier)
        result.append({"id": identifier, "title": title, "section": section, "url": url})
    return result


def _plain(title):
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def _folder_text(item):
    """The saved text of a guide in the folder, or None if it has changed since."""
    saved = _load(f"folder-text/{item['id']}.json", {})
    return saved.get("pages") if saved.get("version") == item["version"] else None


def _listing():
    """What the page needs: the saved list, then whatever is in the folders. A
    saved link is marked `replaced` while the main folder has a PDF of that name."""
    found, problem = guides_folder.current()
    names = {_plain(item["title"]) for item in found if item["main"]}
    listing = []
    for item in _load("index.json", []):
        pdf = os.path.exists(_path(item["id"] + ".pdf"))
        listing.append(dict(item, pdf=pdf, tab=guides_folder.MAIN, replaced=not pdf and _plain(item["title"]) in names))
    for item in found:
        listing.append({"id": item["id"], "title": item["title"], "section": item["section"], "tab": item["tab"], "url": "", "pdf": True,
                        "folder": True, "online": item["online"], "version": item["version"],
                        "read": _folder_text(item) is not None})
    return {"guides": listing, "tabs": guides_folder.tabs(), "folderProblem": problem}


def _all_text():
    text = {item["id"]: _load(item["id"] + ".json", []) for item in _load("index.json", [])}
    for item in guides_folder.current()[0]:
        text[item["id"]] = _folder_text(item) or []
    return text


def _length(handler, limit):
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        length = 0
    if not 0 < length <= limit:
        handler.close_connection = True
        raise ValueError("That file is too big." if length > limit else "Nothing was sent.")
    return length


def _body(handler, length):
    while length:
        chunk = handler.rfile.read(min(length, 1 << 20))
        if not chunk:
            raise ConnectionError("upload ended early")
        length -= len(chunk)
        yield chunk


def _save_list(handler):
    wanted = _clean(json.loads(b"".join(_body(handler, _length(handler, 1 << 20)))).get("guides"))
    with _lock:
        keep = {item["id"] for item in wanted}
        for item in _load("index.json", []):
            if item.get("id") in keep or not _ID.match(str(item.get("id"))):
                continue
            if os.path.exists(_path(item["id"] + ".pdf")):
                os.makedirs(_path("removed"), exist_ok=True)
                name = re.sub(r"[^\w .-]", "", item.get("title", "")).strip() or "Guide"
                os.replace(_path(item["id"] + ".pdf"), _path(f"removed/{name} {item['id']}.pdf"))
            if os.path.exists(_path(item["id"] + ".json")):
                os.unlink(_path(item["id"] + ".json"))
        _write("index.json", [json.dumps(wanted, ensure_ascii=False, indent=2).encode()])
        handler.send_json(200, _listing())


def _save_folder_text(handler, item):
    """Any browser may fill in the text of a guide that has none yet, without
    the PIN: it can't change a guide, or text that is already there."""
    pages = json.loads(b"".join(_body(handler, _length(handler, MAX_TEXT))))
    if not isinstance(pages, list) or not all(isinstance(page, str) for page in pages):
        raise ValueError("That text can't be saved.")
    if handler.headers.get("X-Guide-Version") == item["version"] and _folder_text(item) is None:
        os.makedirs(_path("folder-text"), exist_ok=True)
        _write(f"folder-text/{item['id']}.json",
               [json.dumps({"version": item["version"], "pages": pages}, ensure_ascii=False).encode()])
    handler.send_json(200, {"saved": True})


def _save_file(handler, identifier, kind):
    length = _length(handler, MAX_PDF if kind == "pdf" else MAX_TEXT)
    if kind == "json":
        pages = json.loads(b"".join(_body(handler, length)))
        if not isinstance(pages, list) or not all(isinstance(page, str) for page in pages):
            raise ValueError("That text can't be saved.")
        _write(identifier + ".json", [json.dumps(pages, ensure_ascii=False).encode()])
    else:
        chunks = _body(handler, length)
        first = next(chunks)
        if not first.startswith(b"%PDF-"):
            handler.close_connection = True
            raise ValueError("That isn't a PDF.")

        def everything():
            yield first
            yield from chunks
        _write(identifier + ".pdf", everything())
    handler.send_json(200, {"saved": True})


def _send_pdf(handler, identifier):
    path = _path(identifier + ".pdf")
    if identifier.startswith(guides_folder.PREFIX):
        item = guides_folder.find(identifier)
        if not item:
            handler.send_error(404)
            return
        path = item["path"]
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        handler.send_error(404)
        return
    handler.send_response(200)
    handler.send_header("Content-Type", "application/pdf")
    handler.send_header("Content-Disposition", "inline")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def get(handler, path):
    """Answers a guides address; returns False if `path` isn't one."""
    if path == "/api/guides":
        handler.send_json(200, _listing())
    elif path == "/api/guides/text":
        handler.send_json(200, _all_text())
    elif path == "/guides" or path.startswith("/guides/"):
        # Nothing but the PDFs themselves is served from that folder.
        match = _FILE.match(path)
        if match and match.group(2) == "pdf":
            _send_pdf(handler, match.group(1))
        else:
            handler.send_error(404)
    else:
        return False
    return True


def put(handler, path):
    if not path.startswith("/api/guides"):
        return False
    match = _FILE.match(path)
    in_folder = match and match.group(1).startswith(guides_folder.PREFIX)
    item = guides_folder.find(match.group(1)) if in_folder and match.group(2) == "json" else None
    if path != "/api/guides" and (not match or in_folder and not item):
        handler.close_connection = True
        handler.send_error(404)
        return True
    if not item and not pin.allow(handler):
        return True
    try:
        if item:
            _save_folder_text(handler, item)
        elif match:
            _save_file(handler, *match.groups())
        else:
            _save_list(handler)
    except (ValueError, AttributeError) as error:
        message = str(error) if type(error) is ValueError else "That can't be saved."
        handler.send_json(400, {"message": message})
    except OSError:
        handler.close_connection = True
        handler.send_json(500, {"message": "The guide couldn't be saved on the server."})
    return True
