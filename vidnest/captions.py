from __future__ import annotations

from common.captions import Caption, CaptionProvider, MediaRef

SEARCH_URL = "https://sub.wyzie.io/search"
# the public client key embedded in vidnest's player. As of 2026-12 wyzie rejects it
# ("Invalid API key", 403), so this provider fails and vidnest falls back to the next one.
API_KEY = "wyzie-bdc33980f1590134693cda293930eade"


# vidnest's player searches wyzie's subtitle api:
#   search?id=ID&season=S&episode=E&key=KEY -> [{url, language, display, format, isHearingImpaired}]
class WyzieCaptionProvider(CaptionProvider):
    name = "wyzie (vidnest)"

    def list(self, media: MediaRef) -> list[Caption]:
        params = {"id": media.id, "key": API_KEY}
        if media.kind == "tv":
            params.update(season=media.season, episode=media.episode)

        subs = self.get(SEARCH_URL, params=params).json()
        if not isinstance(subs, list):
            raise RuntimeError(f"unexpected response: {str(subs)[:200]}")
        return [
            Caption(
                language=sub["language"].lower(),
                url=sub["url"],
                label=sub.get("display", ""),
                format=(sub.get("format") or "srt").lower(),
                score=-1 if sub.get("isHearingImpaired") else 0,  # prefer non-SDH
            )
            for sub in subs
            if sub.get("language") and sub.get("url")
        ]
