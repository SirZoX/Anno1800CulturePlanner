"""Minimal reader for Anno RDA v2.2 archives (savegames and game data)."""
import struct
import zlib


def readEntries(path):
    """Yield (name, offset, compressedSize, size, blockFlags) for every file entry."""
    with open(path, 'rb') as f:
        data = f.read(800)
        assert data[:18] == b'Resource File V2.2', data[:18]
        blockOffset = struct.unpack_from('<Q', data, 784)[0]
        f.seek(0, 2)
        fileSize = f.tell()
        while blockOffset < fileSize:
            f.seek(blockOffset)
            flags, numFiles, dirComp, dirSize, nextBlock = struct.unpack('<IIQQQ', f.read(32))
            dirOffset = blockOffset - dirComp
            if flags & 4:
                dirOffset -= 16
            f.seek(dirOffset)
            if flags & 4:
                memComp, memSize = struct.unpack('<QQ', f.read(16))
            raw = f.read(dirComp)
            if flags & 2:
                raise NotImplementedError('encrypted block')
            if flags & 1:
                raw = zlib.decompress(raw)
            if not flags & 8:
                for i in range(numFiles):
                    e = raw[i * 560:(i + 1) * 560]
                    name = e[:520].decode('utf-16-le', 'replace').split('\0')[0]
                    offset, comp, size = struct.unpack_from('<QQQ', e, 520)
                    yield name, offset, comp, size, flags
            blockOffset = nextBlock


def readFiles(path, wanted):
    """Return {name: bytes} for the wanted names found in one archive (single directory scan)."""
    found = {}
    with open(path, 'rb') as f:
        for name, offset, comp, size, flags in readEntries(path):
            if name in wanted and name not in found:
                if flags & 4:
                    raise NotImplementedError('memory resident block')
                f.seek(offset)
                raw = f.read(comp)
                found[name] = zlib.decompress(raw) if flags & 1 else raw
    return found


def readFile(path, wanted):
    found = readFiles(path, {wanted})
    if wanted not in found:
        raise KeyError(wanted)
    return found[wanted]
