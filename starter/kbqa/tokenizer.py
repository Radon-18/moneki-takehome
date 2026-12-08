"""分词。"""

from __future__ import annotations

import re
import unicodedata

#: 分词规则变了，索引缓存必须失效。
TOKENIZER_VERSION = "tokenizer-3"

#: 中文里几乎不携带信息的字。只用在“查询覆盖率”上，索引照常保留全部词。
STOP_CHARS = frozenset("的了吗呢是在有和与及或就都也还把被给对从向于个些这那哪什么怎样如何多少几请帮我你他它可以能要想会一下少吧啊呀们么样过得着为所")
STOP_WORDS = frozenset("the a an of to in is are and or for on at it this that how what".split())

#: 两段式切分：连续的汉字一段、连续的字母数字一段。其余字符（标点、空白、
#: 符号）不参与匹配，自然被丢掉。
_PIECE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+")
_HAN = re.compile(r"^[\u4e00-\u9fff]+$")


def normalise(text: str) -> str:
    """全角转半角、统一大小写，比较与分词都走这一层。"""
    return unicodedata.normalize("NFKC", text or "").lower()


def tokenize(text: str) -> list[str]:
    """切成喂给 BM25 的词：中文取二元组，字母数字取整串。

    - 连续汉字长度 ≥ 2 时切成重叠二元组（``净营业额`` → ``净营/营业/业额``），
      查询词和文档词因此有共同的落点，不需要词典或模型；
    - 单个汉字原样保留，单字查询（``店``）仍可检索；
    - 连续的字母与数字整体保留（``s04``、``618``、``poke``），拆开会让所有
      门店编号、金额互相误命中；
    - 标点、空白、符号不产生词。

    索引端（`BM25Index._tokens_of`）与查询端（`Retriever._weights`）都只调用
    这一个函数，两边的口径不可能分叉。
    """
    tokens: list[str] = []
    for piece in _PIECE.findall(normalise(text)):
        if not _HAN.match(piece):
            tokens.append(piece)
        elif len(piece) == 1:
            tokens.append(piece)
        else:
            tokens.extend(piece[index : index + 2] for index in range(len(piece) - 1))
    return tokens


def content_tokens(text: str) -> list[str]:
    """去掉虚词之后的查询词，用来算“这个问题被文档覆盖了多少”。"""
    kept = []
    for token in tokenize(text):
        if token in STOP_WORDS:
            continue
        if all(char in STOP_CHARS for char in token):
            continue
        kept.append(token)
    return kept
