from __future__ import annotations

from common.captions import Caption, CaptionProvider, MediaRef

SUBS_API = "https://subs2.wing.st"


# cinejoy's player loads captions from wing.st's subtitle api (not from the hls playlist):
#   /subtitles?type=tv&tmdb=ID&season=S&episode=E -> {"subtitles": [{language, url, type, display, voteRef}]}
#   /votes/tv/ID/S/E                              -> {"votes": {voteRef: {"up", "down"}}}
# each url serves the raw subtitle file; votes are used to rank releases of the same language.
# keyed on tmdb ids only. It's a general-purpose subtitle index, so other sources use it as a
# fallback too.
class WingSubsProvider(CaptionProvider):
    name = "wing.st"

    def list(self, media: MediaRef) -> list[Caption]:
        params = {"type": media.kind, "tmdb": media.id}
        votes_path = f"{SUBS_API}/votes/{media.kind}/{media.id}"
        if media.kind == "tv":
            params.update(season=media.season, episode=media.episode)
            votes_path += f"/{media.season}/{media.episode}"

        subtitles = self.get(f"{SUBS_API}/subtitles", params=params).json().get("subtitles") or []
        try:
            votes = self.get(votes_path).json().get("votes") or {}
        except Exception:
            votes = {}  # ranking only; fall back to the api's own order

        captions = []
        for sub in subtitles:
            if not sub.get("url") or not sub.get("language"):
                continue
            vote = votes.get(sub.get("voteRef"), {})
            captions.append(Caption(
                language=sub["language"].lower(),
                url=sub["url"],
                label=sub.get("display", "").removesuffix(".srt").removesuffix(".vtt"),
                format=(sub.get("type") or "srt").lower(),
                score=vote.get("up", 0) - vote.get("down", 0),
            ))
        return captions
