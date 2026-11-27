"""Match contiguous quotations across formatting whitespace, preserving code tokens."""
import re


def source_quote(evidence, text):
    if not isinstance(evidence,str) or not evidence.strip() or not isinstance(text,str):return None
    tokens=evidence.split()
    pattern=r'\s+'.join(re.escape(token) for token in tokens)
    if tokens[0][0].isalnum() or tokens[0][0]=='_':pattern=r'(?<!\w)'+pattern
    if tokens[-1][-1].isalnum() or tokens[-1][-1]=='_':pattern+=r'(?!\w)'
    match=re.search(pattern,text)
    return match.group(0) if match else None
