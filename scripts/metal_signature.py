"""Read the SHA-256 CodeDirectory used by the TB520FU GPU, audio and service binaries."""
import hashlib
import struct


def cdhash(image, bundle=None):
    commands = struct.unpack_from('<I', image, 16)[0]
    pos = 32
    for _ in range(commands):
        cmd, size = struct.unpack_from('<II', image, pos)
        if cmd == 0x1d:  # LC_CODE_SIGNATURE
            offset, length = struct.unpack_from('<II', image, pos + 8)
            break
        pos += size
    else:
        raise ValueError('no embedded Mach-O signature')
    blob = image[offset:offset + length]
    magic, _, count = struct.unpack_from('>III', blob)
    if magic != 0xfade0cc0:
        raise ValueError('invalid signature superblob')
    slots = dict(struct.iter_unpack('>II', blob[12:12 + 8 * count]))
    start = slots[0]
    magic, size = struct.unpack_from('>II', blob, start)
    directory = blob[start:start + size]
    if magic != 0xfade0c02 or directory[36:38] != bytes((32, 2)) or directory[39] != 12:
        raise ValueError('expected SHA-256 CodeDirectory with 4 KiB pages')
    # The listener is an MH_EXECUTE without bundle resources.
    if bundle is not None or struct.unpack_from('<I', image, 12)[0] == 2:
        hashes, _, _, pages, limit = struct.unpack_from('>5I', directory, 16)
        if limit != offset or pages != (limit + 4095) // 4096:
            raise ValueError('incorrect executable coverage')

        def verify(slot, data):
            at = hashes + 32 * slot
            if hashlib.sha256(data).digest() != directory[at:at + 32]:
                raise ValueError(f'bundle signature mismatch at slot {slot}')

        for i in range(pages):
            verify(i, image[i * 4096:min((i + 1) * 4096, limit)])
        if bundle is not None:
            verify(-1, (bundle / 'Contents/Info.plist').read_bytes())
            verify(-3, (bundle / 'Contents/_CodeSignature/CodeResources').read_bytes())
    return hashlib.sha256(directory).digest()[:20]
