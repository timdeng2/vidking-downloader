from __future__ import annotations

from common.captions import Caption, CaptionProvider, MediaRef

API_URL = "https://data.vidsrc.sh/api.php"


# vidsrc's player (vidsrc.sh) asks its data api about the title, and that response carries
# the caption list alongside the metadata:
#   api.php?type=tv&tmdb=ID&season=S&episode=E -> {"default_subs": [{lang, code, url}], ...}
# urls point at vidapi.cloud and serve the raw .srt; no auth or referer needed.
class VidsrcCaptionProvider(CaptionProvider):
    name = "vidsrc"

    def list(self, media: MediaRef) -> list[Caption]:
        params = {"type": media.kind, "tmdb": media.id}
        if media.kind == "tv":
            params.update(season=media.season, episode=media.episode)

        subs = self.get(API_URL, params=params).json().get("default_subs") or []
        return [
            Caption(
                language=sub["code"].lower(),
                url=sub["url"],
                label=sub.get("lang", ""),
                format=sub["url"].rsplit(".", 1)[-1].lower(),
            )
            for sub in subs
            if sub.get("code") and sub.get("url")
        ]
