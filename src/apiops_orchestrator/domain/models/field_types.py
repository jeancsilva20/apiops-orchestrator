from typing import Annotated, Any, ClassVar, FrozenSet, Iterator, Optional, Tuple

from pydantic import BaseModel, StringConstraints

NonBlankStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
"""Required text: surrounding spaces are removed and an empty value is refused."""


class MaskedReprModel(BaseModel):
    """Base for models carrying secrets: `repr` shows `***` in place of each secret field set."""

    secret_fields: ClassVar[FrozenSet[str]] = frozenset()

    def __repr_args__(self) -> Iterator[Tuple[Optional[str], Any]]:
        for name, value in super().__repr_args__():
            yield name, ("***" if name in self.secret_fields and value is not None else value)
