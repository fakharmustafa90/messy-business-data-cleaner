"""Clean messy Pakistani small-business customer/sales CSV or Excel files."""

from .pipeline import clean_file, clean_files

__all__ = ["clean_file", "clean_files"]
__version__ = "0.4.0"
