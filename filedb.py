"""Streaming reader for Anno 1800 FileDB (v3) documents."""
import struct

MAGIC = b'\x08\x00\x00\x00\xfd\xff\xff\xff'


def readDict(buf, offset):
    count = struct.unpack_from('<I', buf, offset)[0]
    ids = struct.unpack_from('<%dH' % count, buf, offset + 4)
    pos = offset + 4 + 2 * count
    names = {}
    for i in ids:
        end = buf.index(b'\0', pos)
        names[i] = buf[pos:end].decode('utf-8', 'replace')
        pos = end + 1
    return names


def isFileDb(buf):
    return len(buf) > 24 and buf[-8:] == MAGIC


def events(buf):
    """Yield ('open', name, None), ('close', None, None) or ('attr', name, bytes)."""
    n = len(buf)
    tagOffset, attrOffset = struct.unpack_from('<II', buf, n - 16)
    tags = readDict(buf, tagOffset)
    attrs = readDict(buf, attrOffset)
    pos = 0
    while pos < tagOffset:
        size, ident = struct.unpack_from('<II', buf, pos)
        pos += 8
        if ident == 0:
            yield 'close', None, None
        elif ident < 0x8000:
            yield 'open', tags.get(ident, '#%d' % ident), None
        else:
            yield 'attr', attrs.get(ident, '#%d' % ident), buf[pos:pos + size]
            pos += (size + 7) & ~7
