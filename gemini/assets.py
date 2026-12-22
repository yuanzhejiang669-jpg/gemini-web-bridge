"""Byte-preserving browser transfers. Absolute file paths stay in the local process/queue."""
import base64
import hashlib
import mimetypes
import os
from pathlib import Path
import re
import stat
import sys
import struct
import time


class Failure(Exception):
    """Only stable error codes can reach MCP, never file contents or credentials."""


class PlanPending(Exception):
    """The website displayed a plan that requires an explicit decision."""


CHUNK = 384 * 1024  # transport block size, not a file size or prompt limit
SECRET_NAMES = {
    "id_rsa", "id_dsa", "id_ed25519", "id_ecdsa", ".npmrc", ".netrc", ".pypirc",
    "credentials", "cookies", "cookies.sqlite", "login data", "local state",
    "bridge-token.local.js", "connection.json", "settings.local.json", "queue.sqlite3", "auth.json", ".mcp.json", "mcp_config.json",
}
PRIVATE_DIRS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".git", ".gemini-web-bridge"}
MIME = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".gif": "image/gif", ".pdf": "application/pdf", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
    ".wav": "audio/wav", ".ogg": "audio/ogg", ".mp4": "video/mp4", ".webm": "video/webm",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


def local_file(value, root=None):
    if not isinstance(value, str) or not value or value.startswith(("//", "\\\\")) or "\x00" in value:
        raise Failure("invalid_file")
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or (os.name == "nt" and ":" in value[2:]):
        raise Failure("absolute_local_file_required")
    # Accept standard Darwin aliases only. Continue checking the canonical
    # tree component-by-component; user-created links are never followed.
    if sys.platform == "darwin" and root is None:
        for alias in (Path("/var"), Path("/tmp")):
            target = Path("/private") / alias.name
            if path.is_relative_to(alias) and alias.is_symlink() and alias.resolve()==target:
                path = target / path.relative_to(alias)
                break
    if root is not None and not path.is_relative_to(root):
        raise Failure("file_outside_authorized_uploads")
    name = path.name.lower()
    if (name in SECRET_NAMES or (name == "config.toml" and path.parent.name.lower()==".codex") or name == ".env" or name.startswith(".env.") or
            name.endswith((".key", ".pem", ".pfx", ".p12", ".kdbx")) or
            any(part.lower() in PRIVATE_DIRS for part in path.parts) or
            re.search(r"[\x00-\x1f\x7f]", name)):
        raise Failure("private_file")
    try:
        for item in (path, *path.parents):
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):
                raise Failure("file_link_not_allowed")
        if not path.is_file():
            raise Failure("not_regular_file")
        if root is not None and (not path.resolve().is_relative_to(root.resolve()) or path.stat().st_nlink != 1):
            raise Failure("file_outside_authorized_uploads")
        return path
    except (OSError, ValueError):
        raise Failure("file_unavailable") from None


def _identity(meta):
    return [meta.st_dev, meta.st_ino, meta.st_size, meta.st_mtime_ns]


def describe(values, allowed, root=None):
    if not isinstance(values, list):
        raise Failure("invalid_files")
    if values and allowed is not True:
        raise Failure("file_authorization_required")
    files = []
    for value in values:
        p = local_file(value, root)
        try:
            with p.open("rb") as stream:
                meta = os.fstat(stream.fileno())
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
                if _identity(meta) != _identity(os.fstat(stream.fileno())):
                    raise Failure("file_changed")
        except OSError:
            raise Failure("file_unavailable") from None
        mime = MIME.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        files.append({"path":str(p), "name":p.name, "size":meta.st_size, "mime":mime,
                      "identity":_identity(meta), "sha256":checksum})
    return files


def public_files(files, state="queued"):
    return [dict(index=i, name=f["name"], size=f["size"], state=state) for i,f in enumerate(files)]


def _checked(browser, tab, op, **payload):
    response = browser.page(tab, op, **payload)
    if response.get("error"):
        raise Failure(response["error"])
    return response


def stage(browser, tab, tag, prompt, files, progress):
    """Supply ordered fragments and check each acknowledgement before making a browser File."""
    names = [{k:f[k] for k in ("name","size","mime")} for f in files]
    encoded = prompt.encode("utf8") if len(prompt) > CHUNK // 8 else b""
    if not encoded and not names:
        return prompt
    begin = _checked(browser, tab, "stage_begin", tag=tag, manifest=names, textSize=len(encoded))
    if not begin.get("ok"):
        raise Failure("stage_unavailable")

    def push(index, stream, expected, original_hash=None):
        offset = 0
        checksum = hashlib.sha256()
        while block := stream.read(CHUNK):
            checksum.update(block)
            if offset + len(block) > expected:
                raise Failure("file_changed")
            ack = _checked(browser, tab, "stage_chunk", tag=tag, index=index, offset=offset,
                           block=base64.b64encode(block).decode("ascii"),
                           sha=hashlib.sha256(block).hexdigest())
            offset += len(block)
            if ack.get("offset") != offset:
                raise Failure("transfer_unverified")
        if offset != expected or (original_hash and checksum.hexdigest() != original_hash):
            raise Failure("file_changed")
        if not _checked(browser, tab, "stage_end", tag=tag, index=index).get("ok"):
            raise Failure("transfer_unverified")

    try:
        if encoded:
            from io import BytesIO
            push(-1, BytesIO(encoded), len(encoded))
        for i,f in enumerate(files):
            path = local_file(f["path"])
            with path.open("rb") as stream:
                if _identity(os.fstat(stream.fileno())) != f["identity"]:
                    raise Failure("file_changed")
                push(i, stream, f["size"], f["sha256"])
            progress(i, "transferred")
    except OSError:
        raise Failure("file_unavailable") from None
    # Long prompts are reconstructed in the page, never repeated in the JSON envelopes.
    return None if encoded else prompt


def image_size(data):
    """Identify the original encoded bytes without transcoding the image."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR" and b"IEND" in data[-16:]:
        return ("png", *struct.unpack(">II", data[16:24]))
    if data[:6] in (b"GIF87a",b"GIF89a") and data.endswith(b";"):
        return ("gif", *struct.unpack("<HH", data[6:10]))
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data)>=30 and int.from_bytes(data[4:8],"little")+8 == len(data):
        mode=data[12:16]
        if mode==b"VP8X":
            return "webp", 1+int.from_bytes(data[24:27],"little"), 1+int.from_bytes(data[27:30],"little")
        if mode==b"VP8L" and data[20]==47:
            dims=int.from_bytes(data[21:25],"little")
            return "webp", 1+(dims & 16383), 1+((dims >> 14) & 16383)
        if mode==b"VP8 " and data[23:26]==b"\x9d\x01\x2a":
            return "webp", int.from_bytes(data[26:28],"little")&16383, int.from_bytes(data[28:30],"little")&16383
    if data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
        pos=2
        while pos+9<len(data) and data[pos]==255:
            marker=data[pos+1]
            if marker in (192,193,194,195,197,198,199,201,202,203,205,206,207):
                h,w=struct.unpack(">HH",data[pos+5:pos+9])
                return "jpg",w,h
            size=int.from_bytes(data[pos+2:pos+4],"big")
            if size<2 or marker==218: break
            pos+=2+size
    raise Failure("invalid_image")


def fetch_images(browser, tab, tag, count):
    """Read only artifacts explicitly identified as full-size by the website."""
    if type(count) is not int or count <= 0:
        raise Failure("image_missing")
    result=[]
    for i in range(count):
        blob=bytearray()
        deadline=time.monotonic()+120
        while True:
            piece = _checked(browser,tab,"image_chunk",tag=tag,index=i,offset=len(blob))
            if piece.get("pending"):
                if time.monotonic()>=deadline: raise Failure("original_download_timeout")
                time.sleep(.4)
                continue
            if piece.get("offset")!=len(blob) or not isinstance(piece.get("block"),str):
                raise Failure("image_transfer_unverified")
            try:
                raw=base64.b64decode(piece["block"],validate=True)
            except ValueError:
                raise Failure("image_transfer_unverified") from None
            if not raw or hashlib.sha256(raw).hexdigest()!=piece.get("sha"):
                raise Failure("image_transfer_unverified")
            blob.extend(raw)
            if piece.get("final"):
                if piece.get("size")!=len(blob): raise Failure("image_transfer_unverified")
                break
        try:
            kind,w,h=image_size(blob)
        except (ValueError,struct.error):
            raise Failure("invalid_image") from None
        if w<1 or h<1: raise Failure("invalid_image")
        result.append((bytes(blob), {"kind":kind,"width":w,"height":h,"size":len(blob),
            "sha256":hashlib.sha256(blob).hexdigest(),"source":"web_full_size"}))
    return result
