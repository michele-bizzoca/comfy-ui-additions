"""Read-only preview of the latest saved output image."""
import asyncio
import os
import time
from pathlib import Path

from aiohttp import web
import folder_paths
from server import PromptServer

_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}


def latest_image(subfolder, since_ms=0):
    root = Path(folder_paths.get_output_directory()).resolve()
    base = (root / subfolder).resolve()
    if not base.is_relative_to(root):
        raise ValueError("Invalid output subfolder")
    cutoff_ns = since_ms * 1_000_000
    newest = None
    now = time.time_ns()
    for directory, _, files in os.walk(base, followlinks=False):
        for name in files:
            path = Path(directory) / name
            if path.suffix.lower() not in _SUFFIXES or path.is_symlink():
                continue
            try:
                stat = path.stat()
                if (not path.is_file() or not stat.st_size
                        or stat.st_mtime_ns < cutoff_ns
                        or now - stat.st_mtime_ns < 350_000_000):
                    continue
                key = (stat.st_mtime_ns, str(path))
                if newest is None or key > newest[0]:
                    newest = (key, path, stat.st_size)
            except OSError:
                continue
    if newest is None:
        return None
    key, path, size = newest
    parent = path.parent.relative_to(root).as_posix()
    return {"filename": path.name, "subfolder": "" if parent == "." else parent,
            "type": "output", "version": f"{key[0]}-{size}"}


@PromptServer.instance.routes.get("/comfy-ui-additions/output-preview/latest")
async def additions_output_preview_latest(request):
    try:
        since_ms = int(request.query.get("since", "0"))
        if since_ms < 0:
            raise ValueError("Invalid timestamp")
        result = await asyncio.to_thread(
            latest_image, request.query.get("subfolder", ""), since_ms)
    except (ValueError, OSError):
        return web.json_response({"error": "Invalid or inaccessible folder"}, status=400)
    return web.json_response({"image": result}, headers={"Cache-Control": "no-store"})


class OutputPreview:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"subfolder": ("STRING", {"default": ""})}}

    RETURN_TYPES = ()
    FUNCTION = "noop"
    CATEGORY = "image/preview"

    def noop(self, subfolder):
        return ()


NODE_CLASS_MAPPINGS = {"LatestOutputPreview": OutputPreview}
NODE_DISPLAY_NAME_MAPPINGS = {"LatestOutputPreview": "Output Preview"}
