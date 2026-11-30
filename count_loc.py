import os
import sys
import json
from collections import Counter

ROOTS = sys.argv[1].split(",")
SKIP_TOP = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else set()

CODE_EXT = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".vue",
    ".html", ".htm", ".css", ".scss", ".sass", ".less",
    ".sh", ".bash", ".ps1", ".sql",
    ".go", ".rs", ".java", ".kt", ".rb", ".php", ".lua",
    ".c", ".h", ".cpp", ".hpp", ".cs", ".swift",
}
SKIP_NAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"}
SKIP_SEGMENTS = {
    "node_modules", ".venv", "venv", "__pycache__", ".git", "dist", "build",
    ".next", "coverage", ".cache", "logs", "log", "data", "tmp", "temp",
    "vendor", ".idea", ".vscode", "site-packages", "playwright", "minio_data",
    "mysql_data", "postgres_data", "redis_data", "etcd_data", "milvus_data",
}

stats = {}
langs = Counter()
total_files = 0
total_lines = 0
total_nonempty = 0


def excluded(path):
    parts = path.split(os.sep)
    for part in parts:
        low = part.lower()
        if part in SKIP_SEGMENTS:
            return True
        if ".bak" in low or "backup" in low:
            return True
    return False


for root in ROOTS:
    if not os.path.isdir(root):
        continue
    # 根目录本身就是一个项目（含 app.py / .git）
    if os.path.exists(os.path.join(root, ".git")) or os.path.exists(os.path.join(root, "app.py")):
        projects = [(os.path.basename(root.rstrip("/\\")) or root, root)]
    else:
        projects = []
        for entry in sorted(os.listdir(root)):
            if entry in SKIP_TOP or entry.startswith("."):
                continue
            project = os.path.join(root, entry)
            if os.path.isdir(project):
                projects.append((root.rstrip("/") + "/" + entry, project))

    for key, project in projects:
        files = 0
        lines = 0
        nonempty = 0
        for dirpath, dirnames, filenames in os.walk(project):
            dirnames[:] = [d for d in dirnames if not excluded(os.path.join(dirpath, d))]
            if excluded(dirpath):
                continue
            for name in filenames:
                ext = os.path.splitext(name)[1].lower()
                if ext not in CODE_EXT or name in SKIP_NAMES or name.endswith(".min.js"):
                    continue
                full = os.path.join(dirpath, name)
                try:
                    with open(full, "rb") as fh:
                        content = fh.read()
                except OSError:
                    continue
                try:
                    text = content.decode("utf-8", "ignore")
                except Exception:
                    continue
                file_lines = text.splitlines()
                files += 1
                lines += len(file_lines)
                nonempty += sum(1 for line in file_lines if line.strip())
                langs[ext] += len(file_lines)
        if files:
            stats[key] = {"files": files, "lines": lines, "nonempty": nonempty}
            total_files += files
            total_lines += lines
            total_nonempty += nonempty

print(json.dumps({
    "projects": stats,
    "total_files": total_files,
    "total_lines": total_lines,
    "total_nonempty": total_nonempty,
    "languages": dict(langs.most_common()),
}, ensure_ascii=False, indent=2))
