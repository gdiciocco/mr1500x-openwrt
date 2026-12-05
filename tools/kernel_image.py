"""Validate the bounded Realtek kernel container; never contact a router."""
import hashlib
import json
from pathlib import Path
import struct
import sys

PARTITION_BYTES = 0x3C0000


def inspect(data, padded=False):
    if padded and len(data) != PARTITION_BYTES:
        raise ValueError('Physical kernel backup must be exactly 3932160 bytes')
    if len(data) < 16:
        raise ValueError('Kernel header is missing')
    signature, start, burn, length = struct.unpack_from('>4sIII', data)
    if signature != b'cr6c' or start != 0x80F00000 or burn != 0x40000:
        raise ValueError('Unexpected kernel signature or load/burn addresses')
    end = 16 + length
    if length < 4096 or length % 2 or end > PARTITION_BYTES or end > len(data):
        raise ValueError('Kernel length is invalid or crosses the rootfs boundary')
    if not padded and end != len(data):
        raise ValueError('Container must match its declared length exactly')
    payload = data[16:end]
    checksum = sum(word[0] for word in struct.iter_unpack('>H', payload)) & 0xFFFF
    if checksum:
        raise ValueError('Kernel payload checksum is invalid')
    return {
        'signature': 'cr6c', 'start': hex(start), 'burn': hex(burn),
        'container_bytes': end, 'partition_bytes': PARTITION_BYTES,
        'free_bytes': PARTITION_BYTES - end, 'checksum': 'PASS',
        'backup_sha256': hashlib.sha256(data).hexdigest(),
        'container_sha256': hashlib.sha256(data[:end]).hexdigest(),
    }


if __name__ == '__main__':
    try:
        mode, source = sys.argv[1:3]
        if mode not in ('inspect', 'backup'):
            raise ValueError('Use inspect FILE or backup RAW_KERNEL OUTPUT_CONTAINER')
        data = Path(source).read_bytes()
        result = inspect(data, padded=mode == 'backup')
        if mode == 'backup':
            destination = Path(sys.argv[3])
            with destination.open('xb') as handle:
                handle.write(data[:result['container_bytes']])
            result['recovery_file'] = str(destination)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, IndexError) as error:
        print('STOP: ' + str(error), file=sys.stderr)
        raise SystemExit(1)
