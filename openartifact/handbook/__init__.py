"""The handbook for the assistant's tools ``search_docs`` and ``read_doc`` (ADR-124). The package holds only code; no page ships in the image.

The pages are Markdown files ``<id>.md`` in the public repository (``docs/handbook/``). The user updates the handbook by hand (Personal >
Assistant, card #283); the sync parses the files with :func:`openartifact.handbook.index.load_pages` and writes the whole set with
:func:`openartifact.handbook.store.replace_all` into the table ``handbook_pages`` (and its FTS5 index). Until then the table is empty and the
tools answer ``loaded: false``.

The front matter every page carries (invalid files are an error that names the file):

* ``id`` (required): kebab-case, equals the file name without ``.md``, unique.
* ``title`` (required) and ``summary`` (required, one sentence).
* ``order`` (required integer): the place in the handbook; the cover page ``index`` has 0.
* ``since`` (required): the application version the page applies from; ``until`` (optional): the version it stops to apply.
* ``tags`` (optional): a list of words.
* The page ``index`` also has ``handbook_version``: the newest application version the handbook describes.
"""
