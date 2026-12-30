"""Print the help text at the top of a script without importing it, so no dependency has to be installed.

usage: show_help.py <script.py>
"""
import ast
import sys
from pathlib import Path

print(ast.get_docstring(ast.parse(Path(sys.argv[1]).read_text(encoding="utf-8"))))
