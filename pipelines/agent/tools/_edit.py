"""Edit helpers — string replacement with uniqueness checks."""


def find_actual_string(content: str, search: str) -> str | None:
    """Find *search* in *content*, returning the matched substring or None."""
    if search in content:
        return search
    return None


def apply_edit(content: str, old: str, new: str, replace_all: bool = False) -> str:
    """Replace *old* with *new* in *content*.

    When deleting (new is empty) and old doesn't end with a newline,
    prefer matching ``old + '\\n'`` to avoid leaving a blank line.
    """
    if not new and not old.endswith("\n"):
        with_nl = old + "\n"
        if with_nl in content:
            return content.replace(with_nl, new) if replace_all else content.replace(with_nl, new, 1)

    return content.replace(old, new) if replace_all else content.replace(old, new, 1)


def count_matches(content: str, search: str) -> int:
    return content.count(search)
