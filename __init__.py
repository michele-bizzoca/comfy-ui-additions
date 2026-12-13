"""Comfy UI Additions: independent browser utilities."""
from . import auto_reload  # Registers the Auto Reload backend endpoint.
from . import restart_button  # Registers the shared backend status endpoint.
from . import update_button  # Registers the extension update endpoint.

from . import output_preview

NODE_CLASS_MAPPINGS = dict(output_preview.NODE_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS = dict(output_preview.NODE_DISPLAY_NAME_MAPPINGS)
WEB_DIRECTORY = "./scripts"
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
