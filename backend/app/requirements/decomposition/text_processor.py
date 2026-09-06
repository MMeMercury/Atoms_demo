"""Character-only normalization, never NFKC (which changes ², ① etc.)."""
from .schema import OffsetRange, ProcessedText

PUNCTUATION = {'，':',','。':'.','；':';','：':':','？':'?','！':'!','“':'"','”':'"','‘':"'",'’':"'"}

def process_text(raw_text: str) -> ProcessedText:
    if not isinstance(raw_text,str) or not raw_text.strip():
        raise ValueError('Nonblank text required')
    normalized=[]; offsets=[]; reverse=[]
    index=0
    while index<len(raw_text):
        end=index+1
        char=raw_text[index]
        if char=='\r':
            if end<len(raw_text) and raw_text[end]=='\n': end+=1
            char='\n'
        elif char.isspace() and char!='\n':
            while end<len(raw_text) and raw_text[end].isspace() and raw_text[end] not in '\r\n': end+=1
            char=' '
        elif 0xFF01<=ord(char)<=0xFF5E:
            char=chr(ord(char)-0xFEE0)
        else:
            char=PUNCTUATION.get(char,char)
        reverse.extend([len(normalized)]*(end-index))
        normalized.append(char);offsets.append(OffsetRange(start=index,end=end))
        index=end
    return ProcessedText(raw_text=raw_text,normalized_text=''.join(normalized),offset_mapping=offsets,raw_to_normalized=reverse)
