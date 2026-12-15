"""A file name made of a template and the values of references (card #448 follow-up): the *File name* of the Workbench node's Add (Remove and Read name a
file that is there and are not changed).

A value a reference gives can hold any character (``${now}`` has colons, a card title has slashes), and the rule of a file path
(``runtime/file_paths.py``) is not loosened for it. So the name is made safe after the references are resolved:

* every character of a **value** outside the allowed set (letters and digits of any language, ``.``, ``_``, ``-`` and space) becomes ``_``, the ``/`` of a
  value too, so that a value never makes a folder or a ``..``; of the **template** the same holds except its own ``/``, which keeps its meaning;
* the last part of the name is at most :data:`MAX_NAME_CHARS` characters; a file ending the template ends with (``.md``) is kept;
* what was changed is said in :attr:`SafeName.notes` (never the value itself), for the note of the step.

Nothing here loosens a rule of ``file_paths.check_path``: the name is checked after it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from openartifact.runtime import file_paths

#: The most characters the last part of a safe file name has (extension included): the segment limit of every file path.
MAX_NAME_CHARS = file_paths.MAX_SEGMENT_CHARS
#: A file ending the template finishes with: a dot and letters or digits, no reference after it.
_ENDING = re.compile(r"\.[A-Za-z0-9]{1,16}$")


def _allowed(char: str) -> bool:
    return char.isalnum() or char in file_paths.PATH_PUNCTUATION


@dataclass
class SafeName:
    """Collects what is changed while a name is made: pass :meth:`value` as ``value_filter`` of ``RunView.render``, then call :meth:`finish`."""

    #: The paths of the files that are there; a value that is one of them keeps its ``/``.
    known: frozenset[str] = frozenset()
    replaced: int = 0
    shortened: bool = False
    notes: list[str] = field(default_factory=list)

    def value(self, text: str) -> str:
        """``text`` of a reference with every character outside the allowed set (``/`` too) replaced by ``_``. The one exception is a value that is
        exactly the path of a file that is in :attr:`known` (the Workbench's files): a loop over them (``${loop.item.path}``, ADR-123) rewrites each
        under its own name, and such a path makes no folder that is not there."""
        if "/" in text and text in self.known:
            return text
        out = []
        for char in unicodedata.normalize("NFC", text):
            if _allowed(char):
                out.append(char)
            else:
                out.append("_")
                self.replaced += 1
        return "".join(out)

    def finish(self, rendered: str, template: str) -> str:
        """The name from the rendered ``template`` (its values already passed :meth:`value`): the template's own characters outside the allowed set,
        except ``/``, are replaced, and the last part is cut to :data:`MAX_NAME_CHARS` keeping the ending of the template."""
        out = []
        for char in rendered:
            if char == "/" or _allowed(char):
                out.append(char)
            else:
                out.append("_")
                self.replaced += 1
        name = "".join(out)
        folder, slash, last = name.rpartition("/")
        if len(last) > MAX_NAME_CHARS:
            ending = _ENDING.search(template)
            keep = ending.group(0) if ending and last.endswith(ending.group(0)) else ""
            if len(keep) >= MAX_NAME_CHARS:
                keep = ""
            stem = last[: len(last) - len(keep)][: MAX_NAME_CHARS - len(keep)]
            if not keep:
                stem = stem.rstrip(" .")  # a name may not end with a space or a dot (file_paths)
            last = stem + keep
            self.shortened = True
        name = f"{folder}{slash}{last}"
        if self.replaced:
            self.notes.append(
                f"{self.replaced} character{'s' if self.replaced != 1 else ''} of the file name replaced by _ (only letters, digits, . _ - and space are allowed)"
            )
        if self.shortened:
            self.notes.append(f"the file name was shortened to {MAX_NAME_CHARS} characters")
        return name
