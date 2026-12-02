from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

BOOT_MAGIC = b"ANDROID!"
VENDOR_BOOT_MAGIC = b"VNDRBOOT"

_V0_FMT = "<8s10I16s512s32s1024s"
_V0_SIZE = struct.calcsize(_V0_FMT)  # 1632 bytes
_V1_TAIL_FMT = "<IQI"
_V1_TAIL_SIZE = struct.calcsize(_V1_TAIL_FMT)  # 16 bytes
_V2_TAIL_FMT = "<IQ"
_V2_TAIL_SIZE = struct.calcsize(_V2_TAIL_FMT)  # 12 bytes

_V3_FMT = "<8s4I16sI1536s"
_V3_SIZE = struct.calcsize(_V3_FMT)  # 1580 bytes
_V4_TAIL_FMT = "<I"
_V4_TAIL_SIZE = struct.calcsize(_V4_TAIL_FMT)  # 4 bytes


@dataclass(frozen=True)
class BootImageInfo:
    file_path: Path
    file_size: int
    magic: str
    header_version: int
    header_size: int
    page_size: int
    kernel_size: int
    ramdisk_size: int
    second_size: int = 0
    recovery_dtbo_size: int = 0
    dtb_size: int = 0
    signature_size: int = 0
    os_version: str = "Not set"
    security_patch: str = "Not set"
    board_name: str = ""
    cmdline: str = ""
    id_hex: str = ""
    note: str = ""

    def format_report(self) -> str:
        lines = [
            f"File             : {self.file_path.name} ({self.file_size:,} bytes)",
            f"Magic            : {self.magic}",
            f"Header Version   : v{self.header_version}",
            f"Header Size      : {self.header_size:,} bytes",
            f"Page Size        : {self.page_size:,} bytes",
            f"OS Version       : {self.os_version}",
            f"Security Patch   : {self.security_patch}",
            f"Kernel Size      : {self.kernel_size:,} bytes",
            f"Ramdisk Size     : {self.ramdisk_size:,} bytes",
        ]
        if self.header_version <= 2:
            lines.append(f"Second Size      : {self.second_size:,} bytes")
        if self.header_version in (1, 2):
            lines.append(f"Recovery DTBO    : {self.recovery_dtbo_size:,} bytes")
        if self.header_version == 2:
            lines.append(f"DTB Size         : {self.dtb_size:,} bytes")
        if self.header_version >= 4:
            lines.append(f"Boot Signature   : {self.signature_size:,} bytes")
        if self.board_name:
            lines.append(f"Board / Name     : {self.board_name}")
        if self.id_hex:
            lines.append(f"Image ID (SHA)   : {self.id_hex}")
        lines.append(f"Cmdline          : {self.cmdline or '(empty)'}")
        if self.note:
            lines.append(f"Note             : {self.note}")
        return "\n".join(lines)


def _decode_cstr(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()


def _decode_os_version(raw: int) -> tuple[str, str]:
    os_ver = (raw >> 11) & 0x1FFFFF
    patch = raw & 0x7FF

    if os_ver:
        a = (os_ver >> 14) & 0x7F
        b = (os_ver >> 7) & 0x7F
        c = os_ver & 0x7F
        os_str = f"{a}.{b}.{c}"
    else:
        os_str = "Not set"

    if patch:
        year = 2000 + ((patch >> 4) & 0x7F)
        month = patch & 0x0F
        patch_str = f"{year:04d}-{month:02d}"
    else:
        patch_str = "Not set"

    return os_str, patch_str


def inspect_boot_image(path: str | Path) -> BootImageInfo:
    img_path = Path(path)
    if not img_path.is_file():
        raise FileNotFoundError(f"Image file not found: {img_path}")

    file_size = img_path.stat().st_size
    with img_path.open("rb") as fh:
        data = fh.read(4096)

    if len(data) < 64:
        raise ValueError(f"File too small ({len(data)} bytes) to contain an Android boot header.")

    magic = data[:8]
    if magic == VENDOR_BOOT_MAGIC:
        hdr_ver, page_size = struct.unpack_from("<2I", data, 8)
        return BootImageInfo(
            file_path=img_path,
            file_size=file_size,
            magic="VNDRBOOT",
            header_version=hdr_ver,
            header_size=0,
            page_size=page_size,
            kernel_size=0,
            ramdisk_size=0,
            note="Vendor boot image (VNDRBOOT). Use magiskboot unpack to inspect vendor ramdisk and DTB.",
        )

    if magic != BOOT_MAGIC:
        preview = magic.decode("ascii", errors="replace")
        raise ValueError(
            f"Unsupported image magic {magic!r} ('{preview}'). Expected 'ANDROID!' or 'VNDRBOOT'."
        )

    (header_version,) = struct.unpack_from("<I", data, 40)

    if header_version in (0, 1, 2):
        if len(data) < _V0_SIZE:
            raise ValueError(f"Truncated v{header_version} boot header ({len(data)} < {_V0_SIZE} bytes).")
        (
            _magic,
            kernel_size,
            _kernel_addr,
            ramdisk_size,
            _ramdisk_addr,
            second_size,
            _second_addr,
            _tags_addr,
            page_size,
            hdr_ver,
            os_ver_raw,
            name_raw,
            cmdline_raw,
            id_raw,
            extra_cmdline_raw,
        ) = struct.unpack_from(_V0_FMT, data, 0)

        header_size = _V0_SIZE
        rec_dtbo_size = 0
        dtb_size = 0

        if hdr_ver >= 1 and len(data) >= _V0_SIZE + _V1_TAIL_SIZE:
            rec_dtbo_size, _rec_dtbo_off, v1_hdr_size = struct.unpack_from(_V1_TAIL_FMT, data, _V0_SIZE)
            if v1_hdr_size:
                header_size = v1_hdr_size

        if hdr_ver >= 2 and len(data) >= _V0_SIZE + _V1_TAIL_SIZE + _V2_TAIL_SIZE:
            dtb_size, _dtb_addr = struct.unpack_from(_V2_TAIL_FMT, data, _V0_SIZE + _V1_TAIL_SIZE)

        os_str, patch_str = _decode_os_version(os_ver_raw)
        cmd_parts = [p for p in (_decode_cstr(cmdline_raw), _decode_cstr(extra_cmdline_raw)) if p]
        return BootImageInfo(
            file_path=img_path,
            file_size=file_size,
            magic="ANDROID!",
            header_version=hdr_ver,
            header_size=header_size,
            page_size=page_size,
            kernel_size=kernel_size,
            ramdisk_size=ramdisk_size,
            second_size=second_size,
            recovery_dtbo_size=rec_dtbo_size,
            dtb_size=dtb_size,
            os_version=os_str,
            security_patch=patch_str,
            board_name=_decode_cstr(name_raw),
            cmdline=" ".join(cmd_parts),
            id_hex=id_raw.hex()[:32],
        )

    if header_version in (3, 4):
        if len(data) < _V3_SIZE:
            raise ValueError(f"Truncated v{header_version} boot header ({len(data)} < {_V3_SIZE} bytes).")
        (
            _magic,
            kernel_size,
            ramdisk_size,
            os_ver_raw,
            header_size,
            _reserved,
            hdr_ver,
            cmdline_raw,
        ) = struct.unpack_from(_V3_FMT, data, 0)

        signature_size = 0
        if hdr_ver >= 4 and len(data) >= _V3_SIZE + _V4_TAIL_SIZE:
            (signature_size,) = struct.unpack_from(_V4_TAIL_FMT, data, _V3_SIZE)

        os_str, patch_str = _decode_os_version(os_ver_raw)
        return BootImageInfo(
            file_path=img_path,
            file_size=file_size,
            magic="ANDROID!",
            header_version=hdr_ver,
            header_size=header_size or _V3_SIZE,
            page_size=4096,
            kernel_size=kernel_size,
            ramdisk_size=ramdisk_size,
            signature_size=signature_size,
            os_version=os_str,
            security_patch=patch_str,
            cmdline=_decode_cstr(cmdline_raw),
            note="GKI v3/v4 header (4096-byte fixed page size; vendor params live in vendor_boot).",
        )

    raise ValueError(f"Unsupported ANDROID! header version: {header_version} (expected 0-4).")
