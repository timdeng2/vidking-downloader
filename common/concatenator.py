from __future__ import annotations

import subprocess
from pathlib import Path

from .captions import ISO_639_2, CaptionFile
from .playlist import Playlist

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_IEND = b"IEND"
PNG_IEND_CRC_BYTES = 4


# some CDNs disguise segments as images by prepending a tiny valid PNG to the real
# mpegts data. ffmpeg's probe sees the PNG magic first and treats the stream as a png
# video, so the output ends up with no streams. Drop everything up to and including
# the PNG's IEND chunk; a no-op for segments without the prefix, so it's safe to re-run.
def strip_png_prefix(path: Path) -> bool:
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        return False

    iend = data.find(PNG_IEND, len(PNG_SIGNATURE))
    if iend == -1:
        return False

    payload_start = iend + len(PNG_IEND) + PNG_IEND_CRC_BYTES
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_bytes(data[payload_start:])
    tmp_path.replace(path)
    return True


# downloads and concatenates video segments into a single file
class VideoConcatenator:
    def __init__(self, segments_dir: Path, output_path: Path):
        self._segments_dir = segments_dir
        self._output_path = output_path

    # audio_playlist/audio_dir: a separate (demuxed) audio rendition to mux in, for streams
    # whose video segments carry no audio track. caption: a subtitle file to embed as a
    # soft (toggleable) mov_text track
    def concat(
        self,
        playlist: Playlist,
        audio_playlist: Playlist | None = None,
        audio_dir: Path | None = None,
        caption: CaptionFile | None = None,
    ) -> Path:
        inputs = [(playlist, self._segments_dir)]
        if audio_playlist is not None:
            inputs.append((audio_playlist, audio_dir))

        # file formats are disguised, so ffmpeg should allow all extensions
        command = ["ffmpeg"]
        stripped = 0
        for input_playlist, segments_dir in inputs:
            local_playlist = input_playlist.write_local(segments_dir, segments_dir / "local.m3u8")
            stripped += sum(strip_png_prefix(segments_dir / segment.filename) for segment in input_playlist.segments)
            command += [
                "-allowed_extensions", "ALL",
                "-allowed_segment_extensions", "ALL",
                "-extension_picky", "0",
                "-i", str(local_playlist),
            ]
        if stripped:
            print(f"[*] Stripped fake PNG header from {stripped} segment(s)")

        # output options, built separately since every -i has to come before them
        output_args = []
        if audio_playlist is not None:
            output_args += ["-map", "0:v", "-map", "1:a"]
        elif caption is not None:
            # an extra input turns off ffmpeg's automatic stream selection, so map explicitly
            output_args += ["-map", "0:v", "-map", "0:a?"]
        output_args += ["-c", "copy"]

        if caption is not None:
            command += ["-i", str(caption.path)]
            output_args += [
                "-map", f"{len(inputs)}:s",
                "-c:s", "mov_text",  # mp4 can't hold srt/vtt as-is
                "-disposition:s:0", "default",
            ]
            if caption.language in ISO_639_2:
                output_args += ["-metadata:s:s:0", f"language={ISO_639_2[caption.language]}"]
            if caption.label:
                output_args += ["-metadata:s:s:0", f"title={caption.label}"]

        command += output_args + ["-y", str(self._output_path)]

        result = subprocess.run(command)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed with exit code {result.returncode}")

        return self._output_path
