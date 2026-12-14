"""Count ordinary content without interpreting special-token markers."""

from typing import Protocol

import tiktoken

from .config import TokenizerConfig
from .models import InspectionError


class Tokenizer(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def encoding(self) -> str: ...

    def count(self, text: str) -> int: ...


def resolve_encoding(selection: TokenizerConfig) -> str:
    encoding: str = selection.encoding or "o200k_base"
    if selection.model:
        try:
            encoding = tiktoken.encoding_name_for_model(selection.model)
        except KeyError:
            raise InspectionError("config", "Unknown tokenizer model. Set encoding.") from None
    if encoding not in {"o200k_base", "cl100k_base"}:
        raise InspectionError("config", "Model needs an unsupported encoding.")
    return encoding


class Tiktoken:
    name = f"tiktoken/{tiktoken.__version__}"

    def __init__(self, selection: TokenizerConfig) -> None:
        encoding = resolve_encoding(selection)
        self.encoding = encoding
        try:
            self._encoder = tiktoken.get_encoding(encoding)
        except (OSError, ValueError):
            raise InspectionError(
                "tokenizer",
                "Cannot load tiktoken vocabulary. Check TIKTOKEN_CACHE_DIR or prefetch.",
            ) from None

    def count(self, text: str) -> int:
        return len(self._encoder.encode_ordinary(text))
