"""Small transactional file set. Nothing on disk is used as a credential backup."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile


class Problem(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Problem(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf8")


def strict_object(raw, file):
    def unique(keys):
        result = {}
        for key, value in keys:
            if key in result:
                raise ValueError()
            result[key] = value
        return result

    def invalid(value):
        raise ValueError()

    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique, parse_constant=invalid)
        if not isinstance(data, dict):
            raise ValueError()
        json.dumps(data, allow_nan=False)
        return data
    except (ValueError, UnicodeError):
        raise Problem(f"无法安全合并 {file}。请检查 JSON 格式、重复键或注释。") from None


def check_path(path):
    for item in [path, *path.parents]:
        if item.exists() or item.is_symlink():
            meta = item.lstat()
            require(not stat.S_ISLNK(meta.st_mode) and not (
                getattr(meta, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024)),
                f"请先核实链接或重定向目录 {item}，安装器不会修改它。")
    if path.exists():
        require(path.is_file() and path.stat().st_nlink == 1, f"不是独立的普通文件 {path}")


def read(path):
    check_path(path)
    return path.read_bytes() if path.exists() else None


def replace(path, data):
    check_path(path)
    if data is None:
        # Only called on known files with a matching preimage.
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".gemini-install-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


class Changes:
    def __init__(self):
        self.plan = {}

    def add(self, path, before, after):
        require(path not in self.plan, f"安装路径冲突 {path}")
        if before != after:
            self.plan[path] = before, after

    def commit(self, dry_run=False):
        for path, (before, after) in self.plan.items():
            action = "移除" if after is None else "更新" if before is not None else "创建"
            print(("预览 " if dry_run else "") + action, path)
            require(read(path) == before, f"文件发生了并发修改 {path}")
        if dry_run:
            return
        applied = []
        try:
            for path, (before, after) in self.plan.items():
                require(read(path) == before, f"文件发生了并发修改 {path}")
                replace(path, after)
                applied.append(path)
        except BaseException:
            failures = []
            for path in reversed(applied):
                before, after = self.plan[path]
                try:
                    require(read(path) == after, "concurrent change")
                    replace(path, before)
                except (OSError, Problem):
                    failures.append(str(path))
            if failures:
                raise Problem("回滚未完成，请人工核查 " + "、".join(failures)) from None
            raise


@contextlib.contextmanager
def install_lock(base, preview):
    if preview:
        yield
        return
    path = base / "install.lock"
    check_path(path)
    base.mkdir(mode=0o700, exist_ok=True, parents=True)
    with path.open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Problem("已有安装程序在运行，请稍后再试。") from None
        yield
