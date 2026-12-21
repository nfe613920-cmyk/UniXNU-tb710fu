import struct

NVRAM_V3_SIGNATURE = 0x4E565633  # 'NVV3' (IONVRAMV3Handler.cpp:31)
NVRAM_V3_VERSION = 1
NVRAM_V3_BANK_SIZE = 0x10000
NVRAM_V3_SYSTEM_SIZE = 0x4000
NVRAM_V3_COMMON_SIZE = 0xC000


def empty_nvram_proxy():
    """Encode an empty Apple Silicon V3 NVRAM bank consumed by IODTNVRAM."""
    image = bytearray(b'\xff' * NVRAM_V3_BANK_SIZE)
    struct.pack_into(
        '<IIIBBBBII',
        image,
        0,
        NVRAM_V3_SIGNATURE,
        NVRAM_V3_BANK_SIZE,
        1,  # generation
        0,  # state
        0,  # flags
        NVRAM_V3_VERSION,
        0,  # reserved1
        NVRAM_V3_SYSTEM_SIZE,
        NVRAM_V3_COMMON_SIZE,
    )
    return [('nvram-bank-size', struct.pack('<I', len(image))),
            ('nvram-bank-count', struct.pack('<I', 1)),
            ('nvram-current-bank', struct.pack('<I', 0)),
            ('nvram-raw', struct.pack('<I', 0)),
            ('nvram-proxy-data', bytes(image))]
