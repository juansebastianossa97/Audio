"""Conservative Spanish preparation; no paraphrasing or removal of content."""
import re
import unicodedata
from dataclasses import dataclass

@dataclass(frozen=True)
class Passage:
    text: str
    pause: float


def normalize(text: str) -> str:
    text = unicodedata.normalize('NFC', text).replace('\r\n', '\n').replace('\r', '\n')
    text = text.replace('\u00ad', '').replace('\u00a0', ' ')
    # PDF line-wrap hyphenation, only within a word; preserve real punctuation.
    text = re.sub(r'(?<=[a-záéíóúüñ])-\n(?=[a-záéíóúüñ])', '', text)
    for short, expanded in [('Sr.', 'señor'), ('Sra.', 'señora'), ('Dr.', 'doctor'), ('Dra.', 'doctora'), ('Ud.', 'usted')]:
        text = re.sub(r'\b' + re.escape(short) + r'(?=\s)', expanded, text)
    return text.strip()


def passages(text: str, limit: int = 240) -> list[Passage]:
    output = []
    for block in re.split(r'\n\s*\n', normalize(text)):
        block = ' '.join(block.split())
        if not block:
            continue
        title = len(block) <= 65 and not re.search(r'[.!?;:]$', block)
        sentences = re.split(r'(?<=[.!?;:])\s+', block)
        parts, current = [], ''
        for sentence in sentences:
            for word in sentence.split():
                if len(word) > limit:
                    raise ValueError('Hay una palabra demasiado larga. Revisa el texto antes de narrarlo.')
                if current and len(current) + len(word) + 1 > limit:
                    parts.append(current)
                    current = ''
                current = (current + ' ' + word).strip()
            # Split at sentences instead of cutting through the next sentence.
            if current:
                parts.append(current)
                current = ''
        for index, part in enumerate(parts):
            last = index == len(parts) - 1
            output.append(Passage(part + ('.' if title and last else ''),
                                  (.42 if title else .25) if last else .06))
    if not output:
        raise ValueError('Escribe un texto para probar las voces.')
    return output
