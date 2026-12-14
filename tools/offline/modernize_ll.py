"""Rewrite Bitwig's typed-pointer LLVM IR (old syntax) into opaque-pointer IR that a
current clang accepts, and drop its debug info. Our own tool, for offline DSP tests."""
import re
import sys

BASE = r'(?:i\d+|float|double|half|void|ptr|%[\w.$]+|<\s*\d+\s*x\s*[^<>]*?>|\[\s*\d+\s*x\s*[^\[\]]*?\]|\{[^{}]*\})'
PTR = re.compile(BASE + r'(?:\s*\([^()]*\))?\s*\*')


def modernize(text: str) -> str:
    out = []
    for line in text.splitlines():
        if line.startswith('!') or 'llvm.dbg.' in line:
            continue
        line = re.sub(r',\s*!dbg\s*!\d+', '', line)
        line = re.sub(r'\s*!dbg\s*!\d+', '', line)
        prev = None
        while prev != line:
            prev = line
            line = PTR.sub('ptr', line)
        out.append(line)
    return '\n'.join(out) + '\n'


if __name__ == '__main__':
    src, dst = sys.argv[1], sys.argv[2]
    open(dst, 'w').write(modernize(open(src).read()))
